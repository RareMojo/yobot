import discord
import sqlite3
import yt_dlp
import asyncio
import time
import re
import os
import sys
import shutil
import subprocess
import json
import tempfile
from discord.ext import commands, tasks
from utils.tools import format_time, generate_progress_bar
from utils.logger import log_error, log_debug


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

    def _remove_info_file(self):
        if self._info_file:
            try:
                os.remove(self._info_file)
            except OSError:
                pass
            self._info_file = None

    def prime(self):
        """Blocks until the first audio frame is available (yt-dlp startup takes seconds).

        Call this in a worker thread before voice_client.play(). discord.py's player
        starts its 20ms send clock when playback begins; if the first read() blocks,
        the player is behind its clock and bursts the backlog as fast as it can,
        which listeners hear as the speed rubberbanding.
        """
        self._first_frame = super().read()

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


class MusicPlayer:
    # Speeds the turtle/rabbit buttons step through: slow, normal, fast.
    SPEEDS = (0.75, 1.0, 1.25)
    REACTIONS = ('⏮️', '▶️', '⏸️', '⏹️', '⏭️', '🐢', '🐇', '❤️')
    START_OFFSET = 1  # seconds skipped at the start of every song

    def __init__(self, bot, guild, manager):
        self.bot = bot
        self.guild = guild
        self.manager = manager
        self.queue = []
        self.current_video_info = None
        self.player_message = None
        self.is_playing = False
        self.current_media_url = None
        self.max_media_duration = self.bot.config['max_media_duration']
        self.player_icon = ':notes: '
        self.ffmpeg_path = shutil.which('ffmpeg') or 'ffmpeg'
        self.cookie_file = self.bot.configs_dir / 'cookies.txt'
        self.disconnect_timer = None
        self.inactivity_duration = self.bot.config['inactivity_duration']
        self.current_playback_speed = 1.0
        self.current_source = None       # YTDLPAudio of the current song
        self.current_stream_info = None  # sanitized yt-dlp info, to restart the stream
        self._speed_lock = asyncio.Lock()

    def _player_title(self, playback_speed):
        if playback_speed > 1.0:
            return f"{self.player_icon} Fast Playing"
        if playback_speed < 1.0:
            return f"{self.player_icon} Slow Playing"
        return f"{self.player_icon} Now Playing"

    async def create_player_embed(self, channel, url, title, playback_speed=1.0, thumbnail='https://i.imgur.com/tSuXN8P.png', requester=None):
        """Creates or updates the player embed."""
        player_title = self._player_title(playback_speed)
        embed = discord.Embed(
            title=player_title,
            description=f"[{title}]({url})",
            color=discord.Color.blurple()
        )
        if thumbnail:
            embed.set_thumbnail(url=thumbnail)
        else:
            embed.set_thumbnail(url="https://i.imgur.com/tSuXN8P.png")

        if len(self.queue) > 0:
            next_url, _, _, _ = self.queue[0]  # There was an issue here for unpacking values, must have not updated the code properly
            next_song_field = f"[Next Song]({next_url})"
            embed.add_field(
                name="Up Next", value=next_song_field, inline=False)

        embed.add_field(name="Progress",
                        value="[00:00] ▰▰▰▱▱▱▱▱▱▱ 00:00", inline=False)
        embed.set_footer(
            text=f"Requested by {requester.display_name}" if requester else "Requested by someone")

        if self.player_message:
            try:
                await self.player_message.edit(embed=embed)
            except discord.NotFound:
                self.player_message = await channel.send(embed=embed)
        else:
            self.player_message = await channel.send(embed=embed)

        for reaction in self.REACTIONS:
            try:
                await self.player_message.add_reaction(reaction)
            except discord.Forbidden:
                log_error(
                    self.bot, f"Missing permissions to add reactions in {channel.name}")
                break

        await self.cancel_disconnect_timer()

    async def update_progress_bar(self, voice_client, video_info, playback_speed=1.0, requester=None, thumbnail=None):
        """Keeps the player embed's progress bar current while the song plays.

        The position comes from the audio source (frames actually played), so
        pauses and live speed changes are reflected exactly. Times are song time.
        """
        duration = video_info.get('duration') or 0
        title, url = video_info['title'], video_info['webpage_url']
        last_state = None
        last_edit = 0.0
        # Stop when playback ends or another song has taken over the player.
        while (voice_client.is_playing() or voice_client.is_paused()) \
                and self.current_video_info is video_info:
            source = self.current_source
            position = source.position if source is not None else 0.0
            speed = self.current_playback_speed
            state = (voice_client.is_paused(), speed)
            now = time.monotonic()

            # Poll every second, but edit the message only every ~5 s while playing,
            # or right away on pause/resume or a speed change (Discord rate limits).
            if state == last_state and (state[0] or now - last_edit < 5):
                await asyncio.sleep(1)
                continue
            last_state, last_edit = state, now

            progress_percentage = min(position / duration, 1.0) if duration else 0.0
            progress_bar = generate_progress_bar(progress_percentage)

            embed = discord.Embed(
                title=self._player_title(speed),
                description=f"[{title}]({url})",
                color=discord.Color.blurple()
            )
            embed.set_thumbnail(url=thumbnail or "https://i.imgur.com/tSuXN8P.png")
            embed.set_footer(
                text=f"Requested by {requester.display_name}" if requester else "Requested by someone")

            if self.queue:
                next_url = self.queue[0][0]
                next_song_field = f"[Next Song]({next_url})" if next_url.startswith('http') else f"[{next_url}]"
                embed.add_field(name="Up Next", value=next_song_field, inline=False)

            embed.add_field(
                name="Progress",
                value=f"[{format_time(position)}] {progress_bar} {format_time(duration)}",
                inline=False
            )

            if self.player_message:
                try:
                    await self.player_message.edit(embed=embed)
                except discord.NotFound:
                    self.player_message = None
                    break
                except discord.HTTPException as e:
                    log_debug(self.bot, f"Progress bar update failed: {e}")

            await asyncio.sleep(1)

    async def change_speed(self, voice_client, step):
        """Moves the current song one speed step (-1 slower, +1 faster) while it plays.

        A new stream is started at the current position with the new speed, caught
        up to the old one off the event loop, then swapped in, so the song continues
        where it was. Returns the new speed, or None if nothing changed.
        """
        if self._speed_lock.locked():
            return None  # a change is already in progress; ignore button spam
        async with self._speed_lock:
            old = self.current_source
            info = self.current_video_info
            wrapper = voice_client.source
            if old is None or info is None or not isinstance(wrapper, discord.PCMVolumeTransformer) \
                    or not (voice_client.is_playing() or voice_client.is_paused()):
                return None

            current = min(self.SPEEDS, key=lambda s: abs(s - self.current_playback_speed))
            index = self.SPEEDS.index(current) + step
            if not 0 <= index < len(self.SPEEDS):
                return None
            new_speed = self.SPEEDS[index]

            new = self._make_source(info, self.current_stream_info, new_speed, start=old.position)
            try:
                await asyncio.to_thread(self._catch_up, new, old)
            except Exception:
                new.cleanup()
                raise

            # The song may have ended, been skipped or stopped meanwhile.
            if self.current_video_info is not info or voice_client.source is not wrapper \
                    or not (voice_client.is_playing() or voice_client.is_paused()):
                new.cleanup()
                return None

            was_paused = voice_client.is_paused()
            # Swapping resets discord.py's send clock, so timing stays steady.
            voice_client.source = discord.PCMVolumeTransformer(new, volume=wrapper.volume)
            if was_paused:
                voice_client.pause()
            self.current_source = new
            self.current_playback_speed = new_speed

            # The player thread may still be finishing a read() on the old stream;
            # killing it now would end that read empty and stop playback.
            async def cleanup_later():
                await asyncio.sleep(1)
                await asyncio.to_thread(wrapper.cleanup)
            asyncio.create_task(cleanup_later())
            return new_speed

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

    @property
    def volume(self):
        """Current volume as a PCMVolumeTransformer multiplier (config stores 0-100)."""
        return self.bot.config.get('media_volume', 10) / 100

    async def play_youtube_audio(self, channel, voice_client, media_url=None, playback_speed=1.0, volume=None, requester=None):
        """Plays YouTube audio and updates the player UI.

        If the song can't be played, the player state is reset and the next queued
        song (if any) is tried, so a failed request never leaves the player stuck.
        """
        if not await self._start_song(channel, voice_client, media_url, playback_speed, volume, requester):
            self.is_playing = False
            self.current_video_info = None
            self.current_media_url = None
            if voice_client.is_connected() and not (voice_client.is_playing() or voice_client.is_paused()):
                await self._play_next_in_queue()

    async def _start_song(self, channel, voice_client, media_url, playback_speed, volume, requester):
        """Looks up and starts one song. Returns True if playback started."""
        await self.cancel_disconnect_timer()

        url_regex = re.compile(
            r'^(https?://)?(www\.)?(youtube\.com|youtu\.?be)/.+$')
        media_url = media_url.replace('music.', '') if media_url else None
        search_query = media_url if media_url and url_regex.match(
            media_url) else f'ytsearch1:{media_url}'

        self.current_playback_speed = playback_speed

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
                        await channel.send(f"No results found for: {media_url}", delete_after=12)
                        return False
                    info = info['entries'][0]
                stream_info = ydl.sanitize_info(info)

            if (info.get('duration') or 0) > self.max_media_duration:
                await channel.send(
                    f"Sorry, I can't play songs longer than {format_time(self.max_media_duration)}.",
                    delete_after=12)
                return False

            if not info.get('url'):
                raise ValueError("Failed to extract media URL")

            self._record_request(info, playback_speed, requester)

            thumbnail_url = info.get('thumbnail')
            self.current_source = None
            self.current_video_info = info
            self.current_media_url = info['webpage_url']

            await self.create_player_embed(channel, info['webpage_url'], info['title'], playback_speed, thumbnail_url, requester)

            log_debug(self.bot, f"Streaming {info['webpage_url']} | python: {sys.executable} | "
                                f"ffmpeg: {self.ffmpeg_path} | deno: {shutil.which('deno')}")
            source = self._make_source(info, stream_info, playback_speed, start=self.START_OFFSET)

            try:
                # Wait for the first frame off the event loop so playback starts
                # in real time instead of bursting to catch up.
                await asyncio.to_thread(source.prime)
                if not voice_client.is_connected():
                    source.cleanup()
                    return False

                # Read the volume now, not when the song was requested, so /volume
                # also applies to songs that were already queued.
                voice_client.play(discord.PCMVolumeTransformer(
                    source, volume=self.volume if volume is None else volume), after=self._after_play)
            except Exception:
                source.cleanup()
                raise

            self.is_playing = True
            self.current_source = source
            self.current_stream_info = stream_info
            asyncio.create_task(self.update_progress_bar(
                voice_client, info, playback_speed, requester, thumbnail_url))
            return True

        except Exception as e:
            log_error(self.bot, f"Error in play_youtube_audio ({media_url}): {e}")
            try:
                await channel.send(f"Couldn't play: {media_url}", delete_after=12)
            except discord.HTTPException:
                pass
            return False

    def _record_request(self, info, playback_speed, requester):
        """Stores a song request in the stats database. A DB error never stops playback."""
        try:
            with sqlite3.connect(self.bot.data_dir / 'server_stats.db') as conn:
                conn.execute('''
                    INSERT INTO music_actions (
                        guild_id, user_id, user_name, media_title, media_url,
                        genre, playback_speed, duration, action
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'request')
                ''', (
                    self.guild.id,
                    requester.id if requester else None,
                    requester.display_name if requester else 'Unknown',
                    info['title'],
                    info['webpage_url'],
                    info.get('genre') or 'Unknown',
                    playback_speed,
                    info.get('duration'),
                ))
        except sqlite3.Error as e:
            log_error(self.bot, f"SQLite Error recording song request: {e}")

    def _after_play(self, error):
        """Callback function to be called after a song finishes playing."""
        if error:
            log_error(self.bot, f"Error in after_play: {error}")
        future = asyncio.run_coroutine_threadsafe(
            self._play_next_in_queue(), self.bot.loop)
        try:
            future.result()
        except Exception as e:
            log_error(self.bot, f"Error in _play_next_in_queue: {e}")

    async def add_to_queue(self, ctx, url, playback_speed=1.0):
        self.queue.append((url, playback_speed, ctx.author, ctx.channel))

    async def stop_playing(self):
        """Stops the music player and clears the state."""
        await self.delete_player_embed()
        self.is_playing = False
        self.current_video_info = None
        self.current_media_url = None
        await self.start_disconnect_timer()
        self.manager.cleanup_player(self.guild.id)

    async def delete_player_embed(self):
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
            log_error(self.bot, f"Failed to delete player message: {str(e)}")

    def _make_source(self, info, stream_info, playback_speed, start):
        """Builds the yt-dlp -> FFmpeg stream for a song, starting `start` seconds in."""
        cookie_file = self.cookie_file if self.cookie_file.is_file() else None
        return YTDLPAudio(
            info['webpage_url'], executable=self.ffmpeg_path,
            info=stream_info, cookie_file=cookie_file,
            log_file=self.bot.data_dir / 'logs' / 'stream.log',
            start=start, speed=playback_speed,
            **self._get_ffmpeg_options(playback_speed, start))

    def _get_ffmpeg_options(self, playback_speed, start=START_OFFSET):
        """Returns the FFmpeg options for a playback speed and start position (seconds)."""
        options = '-vn'
        if playback_speed != 1.0:
            # Resample to 48 kHz first so the speed factor is exact for any source rate.
            options += f' -filter:a "aresample=48000,asetrate=48000*{playback_speed},aresample=48000"'
        return {'before_options': f'-ss {start:.2f}', 'options': options}

    async def _play_next_in_queue(self):
        """Plays the next song in the queue, if available."""
        if len(self.queue) > 0:
            url, playback_speed, requester, channel = self.queue.pop(0)
            voice_client = discord.utils.get(
                self.bot.voice_clients, guild=self.guild)

            if not voice_client:
                return

            await self.play_youtube_audio(channel, voice_client, url, playback_speed, requester=requester)
        else:
            await self.stop_playing()

    async def start_disconnect_timer(self):
        """Starts a timer to disconnect the bot after inactivity."""
        if self.disconnect_timer:
            # timer is running arleady
            return

        log_debug(
            self.bot, f"Starting disconnect timer for guild: {self.guild.name} ({self.guild.id})")
        self.disconnect_timer = asyncio.create_task(
            self._disconnect_after_timeout())

    async def cancel_disconnect_timer(self):
        """Cancels the disconnect timer if it's running."""
        if self.disconnect_timer:
            self.disconnect_timer.cancel()
            self.disconnect_timer = None
            log_debug(
                self.bot, f"Canceled disconnect timer for guild: {self.guild.name} ({self.guild.id})")

    async def _disconnect_after_timeout(self):
        """Waits for the inactivity duration and disconnects the bot."""
        try:
            await asyncio.sleep(self.inactivity_duration)
            voice_client = discord.utils.get(
                self.bot.voice_clients, guild=self.guild)

            # stop_playing() drops this player from the manager, so a newer player
            # may own the voice connection by now; never cut that one off.
            current = self.manager.players.get(self.guild.id)
            if current is not None and current is not self and current.is_playing:
                return
            if voice_client and not (voice_client.is_playing() or voice_client.is_paused()):
                await voice_client.disconnect()
                log_debug(
                    self.bot, f"Disconnected from voice channel in guild '{self.guild.name}' due to inactivity.")
                await self.stop_playing()
        except asyncio.CancelledError:
            log_debug(
                self.bot, f"Disconnect timer was canceled for guild: {self.guild.name} ({self.guild.id})")
        except Exception as e:
            log_error(
                self.bot, f"Error in disconnect timer for guild '{self.guild.name}': {e}")
