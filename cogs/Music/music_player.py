import asyncio
import inspect
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

import discord
import yt_dlp

from utils.config import update_config
from utils.discord_helpers import format_time, generate_progress_bar
from utils.logger import log_debug, log_error


class YTDLPAudio(discord.FFmpegPCMAudio):
    """Streams audio by piping yt-dlp's download into FFmpeg.

    YouTube rejects direct stream-URL requests from FFmpeg (HTTP 403), so
    yt-dlp does the downloading and FFmpeg only decodes from its stdout.
    """

    FRAME_SECONDS = 0.02  # discord.py reads one 20 ms frame per read()

    def __init__(self, url, *, executable, info=None, cookie_file=None, log_file=None,
                 before_options=None, options=None, start=0.0, speed=1.0):
        # Where this stream starts in the song and how fast it plays, so position
        # can be derived from the frames actually handed to the player.
        self.start = start
        self.speed = speed
        self.frames = 0
        cmd = [sys.executable, '-m', 'yt_dlp', '-f', 'bestaudio/best', '--no-playlist',
               '-q', '-o', '-']
        if cookie_file:
            cmd += ['--cookies', str(cookie_file)]
        # Reuse the bot's own lookup (a sanitized info dict) when given: re-extracting
        # in the subprocess, including YouTube's JS challenge, costs several seconds.
        self._info_file = None
        if info is not None:
            with tempfile.NamedTemporaryFile('w', suffix='.info.json', delete=False,
                                             encoding='utf-8') as f:
                json.dump(info, f)
            self._info_file = f.name
            cmd += ['--load-info-json', self._info_file]
        else:
            cmd.append(url)
        # yt-dlp and FFmpeg diagnostics go to a log file instead of being discarded.
        self._log = open(log_file, 'ab') if log_file else subprocess.DEVNULL
        if log_file:
            self._log.write(f'\n=== {time.strftime("%Y-%m-%d %H:%M:%S")} {url}\n'.encode())
            self._log.flush()
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        self._ytdlp = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=self._log, creationflags=flags)
        try:
            super().__init__(self._ytdlp.stdout, pipe=True, executable=executable,
                             stderr=self._log if log_file else None,
                             before_options=before_options, options=options)
        except Exception:
            self._ytdlp.kill()
            self._remove_info_file()
            raise

    def _pipe_writer(self, source):
        # discord.py's thread feeding yt-dlp's output into FFmpeg. When a stream is
        # cleaned up (song end, skip, speed change, seek), FFmpeg may already be gone
        # when the download ends; closing FFmpeg's input then raises BrokenPipeError,
        # which discord.py doesn't catch and the thread would print as a traceback.
        try:
            super()._pipe_writer(source)
        except OSError:
            pass

    def _remove_info_file(self):
        if self._info_file:
            try:
                os.remove(self._info_file)
            except OSError:
                pass
            self._info_file = None

    def prime(self):
        """Blocks until the first audio frame is available (yt-dlp startup takes seconds),
        and returns it (empty when the stream has no audio, e.g. it starts past the end).

        Call this in a worker thread before voice_client.play(). discord.py's player
        starts its 20ms send clock when playback begins; if the first read() blocks,
        the player is behind its clock and bursts the backlog as fast as it can,
        which listeners hear as the speed rubberbanding.
        """
        self._first_frame = super().read()
        return self._first_frame

    def read(self):
        frame = getattr(self, '_first_frame', None)
        if frame is not None:
            self._first_frame = None
        else:
            frame = super().read()
        if frame:
            self.frames += 1
        return frame

    @property
    def position(self):
        """Seconds into the song (song time, not wall time) of the last frame read."""
        return self.start + self.frames * self.FRAME_SECONDS * self.speed

    def cleanup(self):
        super().cleanup()
        if self._ytdlp.poll() is None:
            self._ytdlp.kill()
            try:
                self._ytdlp.wait(timeout=5)  # release the info file before deleting it
            except subprocess.TimeoutExpired:
                pass
        self._remove_info_file()
        if self._log is not subprocess.DEVNULL:
            self._log.close()


@dataclass
class QueueItem:
    """A queued song request: a search term or URL, played at `speed`."""
    query: str
    speed: float
    requester: Any
    channel: Any

    @property
    def is_url(self) -> bool:
        return self.query.startswith('http')


class MusicPlayer:
    """One guild's music player, and the control API that commands, reaction
    buttons and (later) the web UI all go through.

    Controls: play, pause, resume, skip, stop, replay_current, like, set_volume,
    change_speed, clear_queue. State: queue_snapshot, now_playing.
    State changes are announced to listeners (see add_listener).
    """
    # Speeds the turtle/rabbit buttons step through: slow, normal, fast.
    SPEEDS = (0.75, 1.0, 1.25)
    REACTIONS = ('⏮️', '▶️', '⏸️', '⏹️', '⏭️', '🐢', '🐇', '❤️')
    START_OFFSET = 1  # seconds skipped at the start of every song
    SEEK_END_MARGIN = 2  # a seek lands at least this many seconds before the end
    MAX_QUEUE = 100
    DEFAULT_THUMBNAIL = 'https://i.imgur.com/tSuXN8P.png'
    PLAYER_ICON = ':notes: '
    URL_REGEX = re.compile(r'^(https?://)?(www\.)?(youtube\.com|youtu\.?be)/.+$')

    def __init__(self, bot, guild, stats):
        self.bot = bot
        self.guild = guild
        self.stats = stats
        self.queue: list[QueueItem] = []
        self.is_playing = False          # a song is playing, paused or starting up
        self.current_item: Optional[QueueItem] = None
        self.current_video_info: Optional[dict] = None
        self.current_media_url: Optional[str] = None
        self.current_playback_speed = 1.0
        self.current_source: Optional[YTDLPAudio] = None
        self.current_stream_info: Optional[dict] = None  # sanitized yt-dlp info, to restart the stream
        self.player_message = None
        self.disconnect_timer = None
        self.max_media_duration = bot.config['max_media_duration']
        self.inactivity_duration = bot.config['inactivity_duration']
        self.ffmpeg_path = shutil.which('ffmpeg') or 'ffmpeg'
        self.cookie_file = bot.configs_dir / 'cookies.txt'
        self._stream_lock = asyncio.Lock()  # one speed change or seek at a time
        self._seeks = 0  # counts seeks, so the embed's progress bar refreshes even while paused
        # Bumped whenever playback is started or stopped on purpose, so a late
        # after-play callback from an older song can't act on the new state.
        self._generation = 0
        self._listeners: list[Callable] = []

    # ------------------------------------------------------------------ events
    def add_listener(self, callback: Callable) -> None:
        """Registers callback(event, player, data). It may be sync or async.

        Events: track_start, track_end, pause, resume, stop, queue_change,
        volume, speed, seek.
        """
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _emit(self, event: str, **data) -> None:
        for callback in list(self._listeners):
            try:
                result = callback(event, self, data)
                if inspect.isawaitable(result):
                    asyncio.ensure_future(result)
            except Exception as e:
                log_error(self.bot, f"Music listener failed on {event}: {e}")

    # ------------------------------------------------------------------- state
    @property
    def voice_client(self):
        return discord.utils.get(self.bot.voice_clients, guild=self.guild)

    def _audio_active(self) -> bool:
        vc = self.voice_client
        return bool(vc and (vc.is_playing() or vc.is_paused()))

    @property
    def volume(self) -> float:
        """Current volume as a PCMVolumeTransformer multiplier (config stores 0-100)."""
        return self.bot.config.get('media_volume', 10) / 100

    def queue_snapshot(self) -> list[QueueItem]:
        return list(self.queue)

    def now_playing(self) -> Optional[dict]:
        """The current song's details, or None when nothing is playing."""
        info = self.current_video_info
        if info is None:
            return None
        vc = self.voice_client
        return {
            'title': info.get('title'),
            'url': info.get('webpage_url'),
            'duration': info.get('duration'),
            'thumbnail': info.get('thumbnail'),
            'position': self.current_source.position if self.current_source else 0.0,
            'speed': self.current_playback_speed,
            'paused': bool(vc and vc.is_paused()),
            'requester': self.current_item.requester if self.current_item else None,
        }

    # ---------------------------------------------------------------- controls
    async def play(self, item: QueueItem, voice_client) -> str:
        """Plays `item` now, or queues it if something is playing.

        Returns 'started', 'queued' or 'full'.
        """
        if len(self.queue) >= self.MAX_QUEUE:
            return 'full'
        if self.is_playing:
            self.queue.append(item)
            self._emit('queue_change')
            return 'queued'
        await self._start(item, voice_client)
        return 'started'

    def pause(self) -> bool:
        vc = self.voice_client
        if vc and vc.is_playing():
            vc.pause()
            self._emit('pause')
            return True
        return False

    def resume(self) -> bool:
        vc = self.voice_client
        if vc and vc.is_paused():
            vc.resume()
            self._emit('resume')
            return True
        return False

    async def skip(self, user) -> bool:
        """Records a skip and moves on to the next song. False if nothing is playing."""
        vc = self.voice_client
        if not vc or not (vc.is_playing() or vc.is_paused()):
            return False
        await self._record(user, 'skip')
        # stop() fires the after-play callback, which plays the next queued song
        # or finishes up when the queue is empty, so don't finish here as well.
        vc.stop()
        return True

    async def stop(self) -> bool:
        """Stops playback and clears the queue. False if nothing was playing."""
        was_active = self.is_playing or self._audio_active()
        self.queue.clear()
        self._generation += 1  # the stopped song's after-play callback must not start anything
        vc = self.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
        await self._finish()
        return was_active

    def clear_queue(self) -> None:
        self.queue.clear()
        self._emit('queue_change')

    def replay_current(self, user, channel=None) -> bool:
        """Queues the current song again, at the front. False if nothing is playing."""
        if not self.current_media_url:
            return False
        if channel is None:
            channel = self.player_message.channel if self.player_message else self.current_item.channel
        self.queue.insert(0, QueueItem(self.current_media_url, self.current_playback_speed, user, channel))
        self._emit('queue_change')
        return True

    async def like(self, user) -> bool:
        """Records a like of the current song. False if nothing is playing."""
        if not self.current_video_info:
            return False
        await self._record(user, 'like', raise_errors=True)
        return True

    def set_volume(self, percent: int) -> None:
        """Sets the volume (0-100) now and for every later song, and saves it."""
        self.bot.config['media_volume'] = percent
        update_config(self.bot.config_file, {'media_volume': percent})
        vc = self.voice_client
        if vc and isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = percent / 100
        self._emit('volume', percent=percent)

    async def change_speed(self, step: int) -> Optional[float]:
        """Moves the current song one speed step (-1 slower, +1 faster) while it plays.

        A new stream is started at the current position with the new speed, caught
        up to the old one off the event loop, then swapped in, so the song continues
        where it was. Returns the new speed, or None if nothing changed.
        """
        if self._stream_lock.locked():
            return None  # a change is already in progress; ignore button spam
        async with self._stream_lock:
            if self._live_stream() is None:
                return None
            current = min(self.SPEEDS, key=lambda s: abs(s - self.current_playback_speed))
            index = self.SPEEDS.index(current) + step
            if not 0 <= index < len(self.SPEEDS):
                return None
            new_speed = self.SPEEDS[index]
            if not await self._swap_stream(new_speed):
                return None
            self._emit('speed', speed=new_speed)
            return new_speed

    async def seek(self, seconds: float) -> Optional[float]:
        """Jumps to `seconds` into the current song (song time), paused or playing.

        Like a speed change, a new stream is started at that spot off the event loop
        and swapped in once its first frame is ready; the old one plays on until then.
        Returns the new position, or None if nothing changed (nothing playing,
        another change in progress, or nothing to play at that spot).
        """
        if self._stream_lock.locked():
            return None
        async with self._stream_lock:
            if self._live_stream() is None:
                return None
            target = max(0.0, float(seconds))
            duration = self.current_video_info.get('duration')
            if duration:
                target = min(target, max(0.0, duration - self.SEEK_END_MARGIN))
            if not await self._swap_stream(self.current_playback_speed, start=target):
                return None
            self._seeks += 1
            self._emit('seek', position=target)
            return target

    def _live_stream(self):
        """(voice client, its volume wrapper) while a song's stream is playing or paused, else None."""
        voice_client = self.voice_client
        wrapper = voice_client.source if voice_client else None
        if self.current_source is None or self.current_video_info is None \
                or not isinstance(wrapper, discord.PCMVolumeTransformer) \
                or not (voice_client.is_playing() or voice_client.is_paused()):
            return None
        return voice_client, wrapper

    async def _swap_stream(self, speed: float, start: Optional[float] = None) -> bool:
        """Replaces the playing stream with a new one at `speed`, keeping pause and volume.

        With `start`, the new stream begins there; without, it continues where the
        old one is (caught up to it). Call with `_stream_lock` held and a live stream.
        Returns False if the song changed meanwhile or the new stream had no audio.
        """
        voice_client, wrapper = self._live_stream()
        old, info = self.current_source, self.current_video_info
        new = self._make_source(info, self.current_stream_info, speed,
                                start=old.position if start is None else start)
        try:
            if start is None:
                await asyncio.to_thread(self._catch_up, new, old)
                has_audio = True
            else:
                has_audio = bool(await asyncio.to_thread(new.prime))
        except Exception:
            new.cleanup()
            raise

        # The song may have ended, been skipped or stopped meanwhile.
        if not has_audio or self.current_video_info is not info or voice_client.source is not wrapper \
                or not (voice_client.is_playing() or voice_client.is_paused()):
            new.cleanup()
            return False

        was_paused = voice_client.is_paused()
        # Swapping resets discord.py's send clock, so timing stays steady.
        voice_client.source = discord.PCMVolumeTransformer(new, volume=wrapper.volume)
        if was_paused:
            voice_client.pause()
        self.current_source = new
        self.current_playback_speed = speed

        # The player thread may still be finishing a read() on the old stream;
        # killing it now would end that read empty and stop playback.
        async def cleanup_later():
            await asyncio.sleep(1)
            await asyncio.to_thread(wrapper.cleanup)
        asyncio.create_task(cleanup_later())
        return True

    # ---------------------------------------------------------------- playback
    async def _start(self, item: QueueItem, voice_client) -> None:
        """Starts `item`. If it can't be played, moves on to the next queued song."""
        self.is_playing = True
        self._generation += 1
        generation = self._generation
        await self.cancel_disconnect_timer()
        started = await self._start_song(item, voice_client, generation)
        if started is None or generation != self._generation:
            # Stopped while starting. Unless a newer song has taken over the
            # player, remove the player message this start may have sent.
            if not self.is_playing:
                await self.delete_player_embed()
            return
        if not started:
            self._reset_current()
            self.is_playing = False
            if voice_client.is_connected() and not (voice_client.is_playing() or voice_client.is_paused()):
                await self._play_next()

    async def _start_song(self, item: QueueItem, voice_client, generation: int) -> Optional[bool]:
        """Looks up and starts one song.

        Returns True if playback started, False if the song can't be played, and
        None if playback was stopped while the song was starting.
        """
        query = item.query.replace('music.', '')
        search_query = query if self.URL_REGEX.match(query) else f'ytsearch1:{query}'
        channel = item.channel
        ydl_opts = {
            'format': 'bestaudio/best',
            'noplaylist': True,
            'quiet': True,
            'retries': 20,
        }
        if self.cookie_file.is_file():
            ydl_opts['cookiefile'] = str(self.cookie_file)

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                # Run the lookup in a worker thread: it takes seconds and would
                # otherwise freeze the whole bot (commands, heartbeats) meanwhile.
                info = await asyncio.to_thread(ydl.extract_info, search_query, download=False)
                if 'entries' in info:
                    if not info['entries']:
                        await channel.send(f"No results found for: {query}", delete_after=12)
                        return False
                    info = info['entries'][0]
                stream_info = ydl.sanitize_info(info)
            if generation != self._generation:
                return None

            if (info.get('duration') or 0) > self.max_media_duration:
                await channel.send(
                    f"Sorry, I can't play songs longer than {format_time(self.max_media_duration)}.",
                    delete_after=12)
                return False
            if not info.get('url'):
                raise ValueError("Failed to extract media URL")

            self.current_item = item
            self.current_source = None
            self.current_video_info = info
            self.current_media_url = info['webpage_url']
            self.current_playback_speed = item.speed
            await self._record(item.requester, 'request')
            await self.create_player_embed(channel)

            log_debug(self.bot, f"Streaming {info['webpage_url']} | python: {sys.executable} | "
                                f"ffmpeg: {self.ffmpeg_path} | deno: {shutil.which('deno')}")
            source = self._make_source(info, stream_info, item.speed, start=self.START_OFFSET)
            try:
                # Wait for the first frame off the event loop so playback starts
                # in real time instead of bursting to catch up.
                await asyncio.to_thread(source.prime)
                if generation != self._generation:
                    source.cleanup()
                    return None
                if not voice_client.is_connected():
                    source.cleanup()
                    return False
                # Read the volume now, not when the song was requested, so /volume
                # also applies to songs that were already queued.
                voice_client.play(discord.PCMVolumeTransformer(source, volume=self.volume),
                                  after=self._make_after(generation))
            except Exception:
                source.cleanup()
                raise

            self.current_source = source
            self.current_stream_info = stream_info
            self._emit('track_start', info=info)
            asyncio.create_task(self.update_progress_bar(voice_client, info))
            return True

        except Exception as e:
            log_error(self.bot, f"Error playing ({query}): {e}")
            try:
                await channel.send(f"Couldn't play: {query}", delete_after=12)
            except discord.HTTPException:
                pass
            return False

    def _make_after(self, generation: int) -> Callable:
        """The after-play callback for one song; runs in discord.py's audio thread."""
        def after(error):
            if error:
                log_error(self.bot, f"Error in after_play: {error}")
            future = asyncio.run_coroutine_threadsafe(self._on_track_end(generation), self.bot.loop)
            try:
                future.result()
            except Exception as e:
                log_error(self.bot, f"Error playing the next song: {e}")
        return after

    async def _on_track_end(self, generation: int) -> None:
        if generation != self._generation:
            return  # stopped or replaced meanwhile; that path already cleaned up
        self._emit('track_end')
        await self._play_next()

    async def _play_next(self) -> None:
        """Plays the next queued song, or finishes up when the queue is empty."""
        if not self.queue:
            await self._finish()
            return
        item = self.queue.pop(0)
        self._emit('queue_change')
        voice_client = self.voice_client
        if not voice_client:
            await self._finish()
            return
        await self._start(item, voice_client)

    async def _finish(self) -> None:
        """Clears the current song and player message, and starts the idle timer.

        Safe to call more than once (stop and the after-play callback both can).
        """
        await self.delete_player_embed()
        was_playing = self.is_playing
        self.is_playing = False
        self._reset_current()
        if self.voice_client:
            await self.start_disconnect_timer()
        if was_playing:
            self._emit('stop')

    def _reset_current(self) -> None:
        self.current_item = None
        self.current_video_info = None
        self.current_media_url = None
        self.current_source = None
        self.current_stream_info = None
        self.current_playback_speed = 1.0

    async def _record(self, user, action: str, raise_errors: bool = False) -> None:
        """Stores a request/like/skip of the current song. A DB error never stops playback."""
        try:
            await self.stats.record(self.guild.id, user, self.current_video_info or {},
                                    self.current_playback_speed, action)
        except sqlite3.Error as e:
            log_error(self.bot, f"Error recording music {action}: {e}")
            if raise_errors:
                raise

    def _make_source(self, info, stream_info, playback_speed, start) -> YTDLPAudio:
        """Builds the yt-dlp -> FFmpeg stream for a song, starting `start` seconds in."""
        cookie_file = self.cookie_file if self.cookie_file.is_file() else None
        return YTDLPAudio(
            info['webpage_url'], executable=self.ffmpeg_path,
            info=stream_info, cookie_file=cookie_file,
            log_file=self.bot.data_dir / 'logs' / 'stream.log',
            start=start, speed=playback_speed,
            **self._get_ffmpeg_options(playback_speed, start))

    def _get_ffmpeg_options(self, playback_speed, start=START_OFFSET) -> dict:
        """Returns the FFmpeg options for a playback speed and start position (seconds)."""
        options = '-vn'
        if playback_speed != 1.0:
            # Resample to 48 kHz first so the speed factor is exact for any source rate.
            options += f' -filter:a "aresample=48000,asetrate=48000*{playback_speed},aresample=48000"'
        return {'before_options': f'-ss {start:.2f}', 'options': options}

    @staticmethod
    def _catch_up(new, old, timeout=15):
        """Blocking: reads ahead in `new` until it reaches `old`'s position, then primes it.

        Run in a worker thread. The old stream keeps playing while the new one
        starts, so the new one has to skip what was played meanwhile.
        """
        new.prime()  # wait out yt-dlp/FFmpeg startup first; the old stream plays on meanwhile
        deadline = time.monotonic() + timeout
        while new.position < old.position and time.monotonic() < deadline:
            if not new.read():
                raise RuntimeError("Stream ended while changing speed")
        new.prime()  # have the next frame ready for the swap

    # ------------------------------------------------------------------- embed
    def _player_title(self, playback_speed: float) -> str:
        if playback_speed > 1.0:
            return f"{self.PLAYER_ICON} Fast Playing"
        if playback_speed < 1.0:
            return f"{self.PLAYER_ICON} Slow Playing"
        return f"{self.PLAYER_ICON} Now Playing"

    def build_embed(self, position: float = 0.0) -> discord.Embed:
        """The player embed for the current song at `position` seconds (song time)."""
        info = self.current_video_info or {}
        duration = info.get('duration') or 0
        requester = self.current_item.requester if self.current_item else None
        embed = discord.Embed(
            title=self._player_title(self.current_playback_speed),
            description=f"[{info.get('title')}]({info.get('webpage_url')})",
            color=discord.Color.blurple()
        )
        embed.set_thumbnail(url=info.get('thumbnail') or self.DEFAULT_THUMBNAIL)
        if self.queue:
            nxt = self.queue[0]
            value = f"[Next Song]({nxt.query})" if nxt.is_url else f"[{nxt.query}]"
            embed.add_field(name="Up Next", value=value, inline=False)
        progress = min(position / duration, 1.0) if duration else 0.0
        embed.add_field(
            name="Progress",
            value=f"[{format_time(position)}] {generate_progress_bar(progress)} {format_time(duration)}",
            inline=False)
        embed.set_footer(
            text=f"Requested by {requester.display_name}" if requester else "Requested by someone")
        return embed

    async def create_player_embed(self, channel) -> None:
        """Shows the player for the current song: edits the existing message or sends one."""
        embed = self.build_embed()
        if self.player_message:
            try:
                await self.player_message.edit(embed=embed)
                return  # the buttons are already on it
            except discord.NotFound:
                pass
        message = self.player_message = await channel.send(embed=embed)
        # Adding the buttons takes a few seconds; the player may stop or move on
        # meanwhile (clearing or replacing player_message). Work on the local
        # message and give up quietly then: missing buttons never fail the song.
        for reaction in self.REACTIONS:
            if self.player_message is not message:
                break
            try:
                await message.add_reaction(reaction)
            except discord.Forbidden:
                log_error(self.bot, f"Missing permissions to add reactions in {channel.name}")
                break
            except discord.HTTPException as e:  # incl. NotFound: deleted meanwhile
                log_debug(self.bot, f"Adding player buttons stopped: {e}")
                break

    async def update_progress_bar(self, voice_client, video_info) -> None:
        """Keeps the player embed's progress bar current while the song plays.

        The position comes from the audio source (frames actually played), so
        pauses and live speed changes are reflected exactly. Times are song time.
        """
        last_state = None
        last_edit = 0.0
        # Stop when playback ends or another song has taken over the player.
        while (voice_client.is_playing() or voice_client.is_paused()) \
                and self.current_video_info is video_info:
            source = self.current_source
            position = source.position if source is not None else 0.0
            state = (voice_client.is_paused(), self.current_playback_speed, self._seeks)
            now = time.monotonic()

            # Poll every second, but edit the message only every ~5 s while playing,
            # or right away on pause/resume, a speed change or a seek (Discord rate limits).
            if state == last_state and (state[0] or now - last_edit < 5):
                await asyncio.sleep(1)
                continue
            last_state, last_edit = state, now

            if self.player_message:
                try:
                    await self.player_message.edit(embed=self.build_embed(position))
                except discord.NotFound:
                    self.player_message = None
                    break
                except discord.HTTPException as e:
                    log_debug(self.bot, f"Progress bar update failed: {e}")

            await asyncio.sleep(1)

    async def delete_player_embed(self) -> None:
        # Stopping playback triggers cleanup both from the caller and from the
        # after-play callback, so claim the message before awaiting to make a
        # second concurrent call a no-op.
        message, self.player_message = self.player_message, None
        if message is None:
            return
        try:
            await message.delete()
        except discord.NotFound:
            pass  # already deleted
        except discord.HTTPException as e:
            log_error(self.bot, f"Failed to delete player message: {e}")

    # -------------------------------------------------------------- idle timer
    async def start_disconnect_timer(self) -> None:
        """Starts a timer to disconnect the bot after inactivity."""
        if self.disconnect_timer:
            return  # already running
        log_debug(self.bot, f"Starting disconnect timer for guild: {self.guild.name} ({self.guild.id})")
        self.disconnect_timer = asyncio.create_task(self._disconnect_after_timeout())

    async def cancel_disconnect_timer(self) -> None:
        """Cancels the disconnect timer if it's running."""
        if self.disconnect_timer:
            self.disconnect_timer.cancel()
            self.disconnect_timer = None
            log_debug(self.bot, f"Canceled disconnect timer for guild: {self.guild.name} ({self.guild.id})")

    async def _disconnect_after_timeout(self) -> None:
        """Waits for the inactivity duration and disconnects the bot."""
        try:
            await asyncio.sleep(self.inactivity_duration)
            self.disconnect_timer = None
            voice_client = self.voice_client
            if voice_client and not self.is_playing \
                    and not (voice_client.is_playing() or voice_client.is_paused()):
                await voice_client.disconnect()
                log_debug(self.bot, f"Disconnected from voice channel in guild '{self.guild.name}' due to inactivity.")
                await self._finish()
        except asyncio.CancelledError:
            log_debug(self.bot, f"Disconnect timer was canceled for guild: {self.guild.name} ({self.guild.id})")
        except Exception as e:
            log_error(self.bot, f"Error in disconnect timer for guild '{self.guild.name}': {e}")
