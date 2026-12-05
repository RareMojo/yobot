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
        duration = video_info['duration'] / playback_speed
        title, url = video_info['title'], video_info['webpage_url']
        start_time = time.time()
        if playback_speed > 1.0:
            player_title = f"{self.player_icon} Fast Playing"
        elif playback_speed < 1.0:
            player_title = f"{self.player_icon} Slow Playing"
        else:
            player_title = f"{self.player_icon} Now Playing"
        while voice_client.is_playing():
            elapsed_time = time.time() - start_time
            progress_percentage = min(elapsed_time / duration, 1.0)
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

            await asyncio.sleep(5)

            if elapsed_time >= duration:
                break

    async def play_youtube_audio(self, channel, voice_client, media_url=None, playback_speed=1.0, volume=0.2, requester=None):
        """Plays YouTube audio and updates the player UI."""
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
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '198',
            }],
            'retries': 20,
            'writethumbnail': True,
            'outtmpl': 'thumbnails/%(id)s.%(ext)s',
        }
        if self.cookie_file.is_file():
            ydl_opts['cookiefile'] = str(self.cookie_file)

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                # Run the lookup in a worker thread: it takes seconds and would
                # otherwise freeze the whole bot (commands, heartbeats) meanwhile.
                info = await asyncio.to_thread(ydl.extract_info, search_query, download=False)
                info = info['entries'][0] if 'entries' in info else info
                stream_info = ydl.sanitize_info(info)
                media_url = info.get('url')
                genre = info.get('genre', 'Unknown')

                if info.get('duration') > self.max_media_duration:
                    await channel.send("Sorry, I can't play songs longer than 2 hours.", delete_after=12)
                    return

                if not media_url:
                    raise ValueError("Failed to extract media URL")

                with sqlite3.connect(self.bot.data_dir / 'server_stats.db') as conn:
                    cursor = conn.cursor()

                    media_title = info['title']

                    cursor.execute('''
                        INSERT INTO music_actions (
                            guild_id,
                            user_id,
                            user_name,
                            media_title,
                            media_url,
                            genre,
                            playback_speed,
                            duration,
                            action
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'request')
                    ''', (
                        self.guild.id,
                        requester.id if requester else None,
                        requester.display_name if requester else 'Unknown',
                        media_title,
                        info['webpage_url'],
                        genre,
                        playback_speed,
                        info['duration']
                    ))

                    conn.commit()

                    thumbnail_url = info['thumbnail']
                    self.current_video_info = info
                    self.current_media_url = self.current_video_info['webpage_url']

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

                    # Wait for the first frame off the event loop so playback starts
                    # in real time instead of bursting to catch up.
                    await asyncio.to_thread(source.prime)
                    if not voice_client.is_connected():
                        source.cleanup()
                        self.is_playing = False
                        return

                    voice_client.play(discord.PCMVolumeTransformer(
                        source, volume=volume), after=self._after_play)

                    self.is_playing = True
                    asyncio.create_task(self.update_progress_bar(
                        voice_client, info, playback_speed, requester, thumbnail_url))

        except sqlite3.Error as e:
            log_error(self.bot, f"SQLite Error in play_youtube_audio: {e}")
        except Exception as e:
            log_error(self.bot, f"Error in play_youtube_audio: {e}")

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

            if voice_client and not voice_client.is_playing():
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
