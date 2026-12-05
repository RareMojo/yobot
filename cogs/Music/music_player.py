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

    def __init__(self, url, *, executable, info=None, cookie_file=None, log_file=None,
                 before_options=None, options=None):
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
            return frame
        return super().read()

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

    async def create_player_embed(self, channel, url, title, playback_speed=1.0, thumbnail='https://i.imgur.com/tSuXN8P.png', requester=None):
        """Creates or updates the player embed."""
        if playback_speed > 1.0:
            player_title = f"{self.player_icon} Fast Playing"
        elif playback_speed < 1.0:
            player_title = f"{self.player_icon} Slow Playing"
        else:
            player_title = f"{self.player_icon} Now Playing"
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

        reactions = ['⏮️', '▶️', '⏸️', '⏹️', '⏭️', '❤️']
        for reaction in reactions:
            try:
                await self.player_message.add_reaction(reaction)
            except discord.Forbidden:
                log_error(
                    self.bot, f"Missing permissions to add reactions in {channel.name}")
                break

        await self.cancel_disconnect_timer()

    async def update_progress_bar(self, voice_client, video_info, playback_speed=1.0, requester=None, thumbnail=None):
        """Updates the progress bar as the song plays."""
        duration = (video_info.get('duration') or 0) / playback_speed
        title, url = video_info['title'], video_info['webpage_url']
        if playback_speed > 1.0:
            player_title = f"{self.player_icon} Fast Playing"
        elif playback_speed < 1.0:
            player_title = f"{self.player_icon} Slow Playing"
        else:
            player_title = f"{self.player_icon} Now Playing"
        # Count only time spent playing, so a pause doesn't advance the bar.
        elapsed_time = 0.0
        last_tick = time.monotonic()
        last_shown = None
        # Stop when playback ends or another song has taken over the player.
        while (voice_client.is_playing() or voice_client.is_paused()) \
                and self.current_video_info is video_info:
            now = time.monotonic()
            if voice_client.is_playing():
                elapsed_time += now - last_tick
            last_tick = now

            # Poll every second, but edit the message only every ~5 s of playback
            # (or once on pause) to stay within Discord's rate limits.
            if last_shown is not None and elapsed_time - last_shown < 5 \
                    and not (voice_client.is_paused() and elapsed_time != last_shown):
                await asyncio.sleep(1)
                continue
            last_shown = elapsed_time

            progress_percentage = min(elapsed_time / duration, 1.0) if duration else 0.0
            progress_bar = generate_progress_bar(progress_percentage)

            embed = discord.Embed(
                title=player_title,
                description=f"[{title}]({url})",
                color=discord.Color.blurple()
            )
            if thumbnail:
                embed.set_thumbnail(url=thumbnail)
            else:
                embed.set_thumbnail(url="https://i.imgur.com/tSuXN8P.png")
            embed.set_footer(
                text=f"Requested by {requester.display_name}" if requester else "Requested by someone")

            embed.clear_fields()
            if len(self.queue) > 0:
                next_song = self.queue[0]
                next_url = next_song[0]
                if not next_url.startswith('http'):
                    next_song_field = f"[{next_url}]"
                    embed.add_field(
                        name="Up Next", value=next_song_field, inline=False)
                else:
                    next_song_field = f"[Next Song]({next_url})"
                    embed.add_field(
                        name="Up Next", value=next_song_field, inline=False)

            embed.add_field(
                name="Progress",
                value=f"[{format_time(elapsed_time)}] {progress_bar} {format_time(duration)}",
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

            if duration and elapsed_time >= duration:
                break

            await asyncio.sleep(1)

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
            self.current_video_info = info
            self.current_media_url = info['webpage_url']

            await self.create_player_embed(channel, info['webpage_url'], info['title'], playback_speed, thumbnail_url, requester)

            ffmpeg_options = self._get_ffmpeg_options(playback_speed)
            cookie_file = self.cookie_file if self.cookie_file.is_file() else None
            log_debug(self.bot, f"Streaming {info['webpage_url']} | python: {sys.executable} | "
                                f"ffmpeg: {self.ffmpeg_path} | deno: {shutil.which('deno')}")
            source = YTDLPAudio(
                info['webpage_url'], executable=self.ffmpeg_path,
                info=stream_info, cookie_file=cookie_file,
                log_file=self.bot.data_dir / 'logs' / 'stream.log',
                **ffmpeg_options)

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

    def _get_ffmpeg_options(self, playback_speed):
        """Returns the appropriate FFmpeg options depending on the playback speed."""
        preload_time = 1  # seconds
        if playback_speed != 1.0:
            return {
                'before_options': f'-ss {preload_time}',
                'options': f'-vn -filter:a "asetrate=48000*{playback_speed},aresample=48000"'
            }
        return {
            'before_options': f'-ss {preload_time}',
            'options': '-vn',
        }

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
