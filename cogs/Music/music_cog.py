import discord
import asyncio
import sqlite3
from discord.ext import commands
from cogs.Music.music_manager import MusicManager
from cogs.Music.music_player import MusicPlayer
from utils.logger import log_debug, log_error
from utils.tools import update_config, create_embed, join_voice_channel, format_time, generate_bar_chart, generate_pie_chart
from datetime import datetime
from random import shuffle
from typing import Optional


class MusicCog(commands.Cog, name="MusicCog", description="Streams audio from the internet with various effects."):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.music_channel_ids = self.bot.config['music_channel_ids']
        self.thumbnail = 'https://i.imgur.com/tSuXN8P.png'
        self.request_icon = ':satellite: '
        self.music_manager = MusicManager(self.bot)
        self._initialize_music_db()
        log_debug(bot, "MusicCog initialized.")

    def _initialize_music_db(self):
        """Initialize the SQLite database and create the required tables."""
        with sqlite3.connect(self.bot.data_dir / 'server_stats.db') as conn:
            cursor = conn.cursor()

            # idk some foreign key support
            cursor.execute('PRAGMA foreign_keys = ON;')

            # music tracking table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS music_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    user_name TEXT NOT NULL,
                    media_title TEXT NOT NULL,
                    media_url TEXT NOT NULL,
                    genre TEXT DEFAULT Unknown,
                    playback_speed REAL,
                    duration REAL,
                    action TEXT NOT NULL,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            cursor.execute(
                'CREATE INDEX IF NOT EXISTS idx_music_actions_guild_action ON music_actions (guild_id, action);')
            cursor.execute(
                'CREATE INDEX IF NOT EXISTS idx_music_actions_guild_action_timestamp ON music_actions (guild_id, action, timestamp);')
            cursor.execute(
                'CREATE INDEX IF NOT EXISTS idx_music_actions_guild_user ON music_actions (guild_id, user_id);')

            conn.commit()

    @commands.hybrid_command(name="play", help="Plays a song provided by the user. Can be search term or URL.")
    async def play_song(self, ctx, song: str):
        """Plays a song based on the provided song URL or search term."""
        # Joining voice can exceed Discord's 3s slash-command reply window.
        await ctx.defer()
        music_player = await self.music_manager.get_player(ctx.guild)
        voice_client = await join_voice_channel(self.bot, ctx, self.music_channel_ids)
        if voice_client is None:
            return

        if len(music_player.queue) >= 100:
            await ctx.send("The queue is full! Maximum queue size is 100 songs.", delete_after=12)
            return None

        await ctx.send(f"{self.request_icon} **Song Requested**\nAdded to the queue:\n{song}")

        if music_player.is_playing:
            await music_player.add_to_queue(ctx, song, 1.0)
        else:
            music_player.is_playing = True
            try:
                await music_player.play_youtube_audio(ctx.channel, voice_client, song, requester=ctx.author)
            except Exception as e:
                await ctx.send(f"Error playing {song}:\n\nReport this to your server admin if you think this is a bug.")
                log_error(self.bot, f"Error playing {song}: `{str(e)}`")
                music_player.is_playing = False

    # for jonston
    @commands.hybrid_command(name="replay", help="Plays the most recent song played in general.")
    async def replay_song(self, ctx):
        """Plays the most recent song played in the current guild."""
        await ctx.defer()
        music_player = await self.music_manager.get_player(ctx.guild)
        try:
            with sqlite3.connect(self.bot.data_dir / 'server_stats.db') as conn:
                cursor = conn.cursor()

                cursor.execute('''
                    SELECT media_title, media_url, playback_speed, user_name
                    FROM music_actions 
                    WHERE action = 'request' AND guild_id = ?
                    ORDER BY timestamp DESC 
                    LIMIT 1
                ''', (ctx.guild.id,))

                recent_song = cursor.fetchone()

                if recent_song is None:
                    await ctx.send("No songs have been requested yet!", delete_after=12)
                    return

                media_title, media_url, playback_speed, user_name = recent_song
                playback_speed = playback_speed or 1.0

                voice_client = await join_voice_channel(self.bot, ctx, self.music_channel_ids)
                if voice_client is None:
                    return

                await ctx.send(f"{self.request_icon} **Song Requested**\nAdded the most recent song to the queue:\n{media_title} requested by {user_name} (at speed {playback_speed}x)")

                if music_player.is_playing:
                    await music_player.add_to_queue(ctx, media_url, playback_speed)
                else:
                    music_player.is_playing = True
                    await music_player.play_youtube_audio(ctx.channel, voice_client, media_url, playback_speed=playback_speed, requester=ctx.author)
        except sqlite3.Error as e:
            await ctx.send(f"Error playing the most recent song:\n\nReport this to your server admin if you think this is a bug.")
            log_error(
                self.bot, f"Error playing the most recent song: {str(e)}")
            music_player.is_playing = False

    @commands.hybrid_command(name="slowplay", help="Plays a song at 0.75x speed.")
    async def slowplay(self, ctx, song: str):
        """Adds a song to the queue and plays at slow 0.75x speed."""
        await self._play_with_speed(ctx, song, 0.75, "slowplay")

    @commands.hybrid_command(name="fastplay", help="Plays a song at 1.25x speed.")
    async def fastplay(self, ctx, song: str):
        """Adds a song to the queue and plays at fast 1.25x speed."""
        await self._play_with_speed(ctx, song, 1.25, "fastplay")

    async def _play_with_speed(self, ctx, song: str, speed: float, label: str):
        """Helper to play songs with different speeds."""
        await ctx.defer()
        music_player = await self.music_manager.get_player(ctx.guild)
        try:
            voice_client = await join_voice_channel(self.bot, ctx, self.music_channel_ids)
            if voice_client is None:
                return

            if len(music_player.queue) >= 100:
                await ctx.send("The queue is full! Maximum queue size is 100 songs.", delete_after=12)
                return

            await ctx.send(f"{self.request_icon} **Song Requested**\nAdded song at {label} speed to the queue:\n{song}")

            if music_player.is_playing:
                await music_player.add_to_queue(ctx, song, speed)
            else:
                music_player.is_playing = True
                await music_player.play_youtube_audio(ctx.channel, voice_client, song, playback_speed=speed, requester=ctx.author)
        except Exception as e:
            await ctx.send(f"Error playing {song} at {label} speed:\n\nReport this to your server admin if you think this is a bug.")
            log_error(
                self.bot, f"Error playing {song} at {label} speed: {str(e)}")
            music_player.is_playing = False

    @commands.hybrid_command(name="stop", help="Stops the audio and clears the queue.")
    async def stop(self, ctx):
        """Stops the audio, clears the queue, and disconnects."""
        music_player = await self.music_manager.get_player(ctx.guild)
        try:
            if ctx.author.voice is None:
                await ctx.send("You need to be in a voice channel to use this command!", delete_after=12)
                return None
            elif ctx.message.channel.id not in self.music_channel_ids:
                await ctx.send("You need type in the music chat to use this command!", delete_after=12)
                return None

            voice_client = discord.utils.get(
                self.bot.voice_clients, guild=ctx.guild)
            if voice_client and (voice_client.is_playing() or voice_client.is_paused()):
                await ctx.send("Stopping audio and clearing the queue.", delete_after=12)
                music_player.queue.clear()
                voice_client.stop()
                await music_player.stop_playing()

            else:
                await ctx.send("No audio is playing.", delete_after=12)
        except Exception as e:
            await ctx.send(f"Error stopping audio:\n\nReport this to your server admin if you think this is a bug.")
            log_error(self.bot, f"Error stopping audio: {str(e)}")
            music_player.is_playing = False

    @commands.hybrid_command(name="skip", help="Skips the current song.")
    async def skip(self, ctx):
        """Skips the current song."""
        if ctx.author.voice is None:
            await ctx.send("You need to be in a voice channel to use this command!", delete_after=12)
            return
        elif ctx.message.channel.id not in self.music_channel_ids:
            await ctx.send("You need to type in the music chat to use this command!", delete_after=12)
            return

        music_player = self.music_manager.players.get(ctx.guild.id)
        if music_player and self._skip_current(ctx.guild, ctx.author, music_player):
            await ctx.send("Skipping song.", delete_after=12)
        else:
            await ctx.send("No audio is playing.", delete_after=12)

    @commands.hybrid_command(name="queue", help="Displays the current queue.")
    async def list_queue(self, ctx):
        """Lists the current queue."""
        music_player = self.music_manager.players.get(ctx.guild.id)

        if music_player is None or not music_player.queue:
            await ctx.send("The queue is empty.", delete_after=12)
            return

        queue_list = ""
        for index, (song, speed, requester, _channel) in enumerate(music_player.queue, start=1):
            entry = f"<{song}>" if song.startswith('http') else song
            speed_note = f" at {speed}x" if speed != 1.0 else ""
            line = f"{index}. {entry}{speed_note} requested by {requester.display_name}\n"
            if len(queue_list) + len(line) > 3800:  # embed descriptions max out at 4096
                queue_list += f"...and {len(music_player.queue) - index + 1} more\n"
                break
            queue_list += line

        embed = create_embed(
            "Current Queue", f"Current queue:\n{queue_list}", discord.Color.blue(), self.thumbnail)
        await ctx.send(embed=embed)

    @commands.hybrid_command(name="clear", help="Clears the current queue.")
    async def clear_queue(self, ctx):
        """Clears the queue."""
        music_player = await self.music_manager.get_player(ctx.guild)
        try:
            if ctx.author.voice is None:
                await ctx.send("You need to be in a voice channel to use this command!", delete_after=12)
                return None
            elif ctx.message.channel.id not in self.music_channel_ids:
                await ctx.send("You need type in the music chat to use this command!", delete_after=12)
                return None

            music_player.queue.clear()
            await ctx.send("Queue cleared.", delete_after=12)
        except Exception as e:
            await ctx.send(f"Error clearing the queue:\n\nReport this to your server admin if you think this is a bug.")
            log_error(self.bot, f"Error clearing the queue: {str(e)}")

    @commands.hybrid_command(name="volume", help="Sets the volume of the music player.")
    async def set_volume(self, ctx, volume: Optional[int] = None):
        """Sets the volume of the music player (0-100). Applies now and to later songs."""
        try:
            if ctx.author.voice is None:
                await ctx.send("You need to be in a voice channel to use this command!", delete_after=12)
                return None
            elif ctx.message.channel.id not in self.music_channel_ids:
                await ctx.send("You need type in the music chat to use this command!", delete_after=12)
                return None

            if volume is None:
                embed = create_embed(
                    "Current Volume", f"The current volume is: {self.bot.config['media_volume']}\nUse /volume <0-100> to set the volume.", discord.Color.blue(), self.thumbnail)
                await ctx.send(embed=embed)
                return
            elif volume < 0 or volume > 100:
                embed = create_embed(
                    "Invalid Volume", "Volume must be between 0 and 100.", discord.Color.red(), self.thumbnail)
                await ctx.send(embed=embed)
                return

            # Players read this value when each song starts.
            self.bot.config['media_volume'] = volume
            update_config(self.bot.config_file, {"media_volume": volume})

            voice_client = discord.utils.get(
                self.bot.voice_clients, guild=ctx.guild)
            if voice_client and isinstance(voice_client.source, discord.PCMVolumeTransformer):
                # PCMVolumeTransformer takes a multiplier (1.0 = 100%), not a percentage.
                voice_client.source.volume = volume / 100

            embed = create_embed(
                "Volume Set", f"Volume set to {volume}", discord.Color.green(), self.thumbnail)
            await ctx.send(embed=embed)
        except Exception as e:
            await ctx.send(f"Error setting the volume:\n\nReport this to your server admin if you think this is a bug.")
            log_error(self.bot, f"Error setting the volume: {str(e)}")

    PLAYER_CONTROLS = MusicPlayer.REACTIONS
    SPEED_STEPS = {'🐢': -1, '🐇': 1}
    SPEED_NAMES = {0.75: 'slow', 1.0: 'normal', 1.25: 'fast'}

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        """Handles the music player's reaction buttons.

        Uses the raw event so it works whether or not the message is cached, and
        only reacts to the current player message of a guild that has a player.
        """
        if payload.guild_id is None or payload.user_id == self.bot.user.id:
            return

        emoji = str(payload.emoji)
        if emoji not in self.PLAYER_CONTROLS:
            return

        # Look up without creating: reactions elsewhere must not spawn players.
        music_player = self.music_manager.players.get(payload.guild_id)
        if music_player is None or music_player.player_message is None:
            return
        if payload.message_id != music_player.player_message.id:
            return

        member = payload.member
        if member is None or member.bot:
            return

        try:
            await self._handle_player_control(emoji, music_player.player_message, member, music_player)
        except Exception as e:
            log_error(self.bot, f"Error handling player reaction {emoji}: {e}")

    def _record_music_action(self, guild, user, music_player, action):
        """Stores a like/skip for the current song in the stats database."""
        info = music_player.current_video_info or {}
        with sqlite3.connect(self.bot.data_dir / 'server_stats.db') as conn:
            conn.execute('PRAGMA foreign_keys = ON;')
            conn.execute('''
                INSERT INTO music_actions (
                    guild_id, user_id, user_name, media_title, media_url,
                    genre, playback_speed, duration, action
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                guild.id,
                user.id,
                user.display_name,
                info.get('title'),
                music_player.current_media_url,
                info.get('genre') or 'Unknown',
                getattr(music_player, 'current_playback_speed', 1.0),
                info.get('duration'),
                action,
            ))
            conn.commit()

    def _skip_current(self, guild, user, music_player):
        """Records a skip and stops the current song. Returns False if nothing is playing.

        stop() fires the after-play callback, which plays the next queued song or
        cleans up when the queue is empty, so don't call stop_playing() here.
        """
        voice_client = discord.utils.get(self.bot.voice_clients, guild=guild)
        if not voice_client or not (voice_client.is_playing() or voice_client.is_paused()):
            return False
        try:
            self._record_music_action(guild, user, music_player, 'skip')
        except sqlite3.Error as e:
            log_error(self.bot, f"Error recording skip: {e}")
        voice_client.stop()
        return True

    async def _handle_player_control(self, emoji, message, user, music_player):
        guild = message.guild
        channel = message.channel
        voice_client = discord.utils.get(self.bot.voice_clients, guild=guild)

        if emoji == '▶️':
            if voice_client and voice_client.is_paused():
                voice_client.resume()

        elif emoji == '⏸️':
            if voice_client and voice_client.is_playing():
                voice_client.pause()

        elif emoji == '⏹️':
            if voice_client and (voice_client.is_playing() or voice_client.is_paused()):
                music_player.queue.clear()
                voice_client.stop()
                await music_player.stop_playing()
                await channel.send("Audio stopped and queue cleared.", delete_after=12)

        # for jonston
        elif emoji == '⏮️':
            if user.voice is None:
                await channel.send("You need to be in a voice channel to use this command!", delete_after=12)
                return
            if music_player.current_media_url:
                music_player.queue.insert(0, (music_player.current_media_url,
                                              getattr(music_player, 'current_playback_speed', 1.0),
                                              user, channel))
                await channel.send("Previous song will be played again.", delete_after=12)
            else:
                await channel.send("No previous song to play.", delete_after=12)

        elif emoji == '⏭️':
            if user.voice is None:
                await channel.send("You need to be in a voice channel to use this command!", delete_after=12)
                return
            if self._skip_current(guild, user, music_player):
                await channel.send("Skipping song.", delete_after=12)

        elif emoji in self.SPEED_STEPS:
            # Take the user's reaction back off so the button can be pressed again.
            try:
                await message.remove_reaction(emoji, user)
            except discord.HTTPException:
                pass  # needs Manage Messages; the button still works once per user
            if user.voice is None:
                await channel.send("You need to be in a voice channel to use this command!", delete_after=12)
                return
            if not voice_client:
                return
            step = self.SPEED_STEPS[emoji]
            speed = music_player.current_playback_speed
            if (step < 0 and speed <= MusicPlayer.SPEEDS[0]) or (step > 0 and speed >= MusicPlayer.SPEEDS[-1]):
                await channel.send(f"Already at the {'slowest' if step < 0 else 'fastest'} speed.", delete_after=12)
                return
            new_speed = await music_player.change_speed(voice_client, step)
            if new_speed is not None:
                await channel.send(f"{emoji} Speed set to {self.SPEED_NAMES.get(new_speed, new_speed)} ({new_speed}x).", delete_after=12)

        elif emoji == '❤️':
            if not music_player.current_video_info:
                return
            try:
                self._record_music_action(guild, user, music_player, 'like')
                await channel.send(f"❤️ **{user.display_name}** liked the song.", delete_after=12)
            except sqlite3.Error as e:
                await channel.send("Error while recording like.", delete_after=12)
                log_error(self.bot, f"Error recording like: {e}")

    @commands.hybrid_command(name="musicstats", help="request/like/skip/duration | all/today/week/month | song/hour/day | bar/pie")
    async def music_stats(self, ctx, stat_type: str = "request", timeframe: str = "all", user: discord.Member = None, chart: str = None, group: str = "song"):
        await ctx.defer()  # chart generation can exceed the 3s reply window
        valid_stat_types = ['request', 'like', 'skip', 'duration']
        valid_timeframes = ['all', 'today', 'week', 'month']
        valid_charts = ['bar', 'pie', None]
        valid_group = ['song', 'hour', 'day']

        if stat_type not in valid_stat_types:
            await ctx.send(f"**Error**\nInvalid stat_type: {stat_type}.\nValid options are: request, like, skip, duration.", delete_after=12)
            return

        if timeframe not in valid_timeframes:
            await ctx.send(f"**Error**\nInvalid timeframe: {timeframe}.\nValid options are: all, today, week, month.", delete_after=12)
            return

        if chart not in valid_charts:
            await ctx.send(f"**Error**\nInvalid chart type: {chart}.\nValid options are: bar, pie.", delete_after=12)
            return

        if group not in valid_group:
            await ctx.send(f"**Error**\nInvalid group: {group}.\nValid options are: song, hour, day.", delete_after=12)
            return

        try:
            with sqlite3.connect(self.bot.data_dir / 'server_stats.db') as conn:
                cursor = conn.cursor()

                if stat_type == "duration":
                    await self._calculate_total_listening_time(ctx, cursor, timeframe, user)
                    return

                params = [stat_type, ctx.guild.id]

                if group == 'song':
                    select_clause = "SELECT media_title, media_url, COUNT(*) as count"
                    group_clause = "GROUP BY media_title, media_url"
                elif group == 'hour':
                    select_clause = "SELECT strftime('%H', timestamp) as hour, COUNT(*) as count"
                    group_clause = "GROUP BY hour"
                elif group == 'day':
                    select_clause = "SELECT strftime('%w', timestamp) as day_of_week, COUNT(*) as count"
                    group_clause = "GROUP BY day_of_week"

                query = f"{select_clause} FROM music_actions WHERE action = ? AND guild_id = ?"

                if timeframe == "today":
                    query += " AND DATE(timestamp) = DATE('now')"
                elif timeframe == "week":
                    query += " AND timestamp >= DATE('now', '-7 days')"
                elif timeframe == "month":
                    query += " AND timestamp >= DATE('now', '-30 days')"

                if user:
                    query += " AND user_id = ?"
                    params.append(str(user.id))

                query += f" {group_clause} ORDER BY count DESC LIMIT 5"

                cursor.execute(query, params)
                data = cursor.fetchall()

                if data:
                    if chart == "bar":
                        title = f"Top {stat_type}s by {group} ({timeframe})"
                        xlabel = group.title()
                        ylabel = f"Number of {stat_type}s"
                        await generate_bar_chart(ctx, data, title=title, xlabel=xlabel, ylabel=ylabel, group=group)
                    elif chart == "pie":
                        title = f"Top {stat_type}s by {group} ({timeframe})"
                        await generate_pie_chart(ctx, data, title=title, group=group)
                    else:
                        message = f"**Top {stat_type}s by {group} ({timeframe}):**\n"
                        for i, row in enumerate(data, start=1):
                            if group == 'song':
                                media_title, media_url, count = row
                                message += f"{i}. [{media_title}](<{media_url}>): {count} {stat_type}s\n"
                            elif group == 'hour':
                                hour, count = row
                                message += f"{i}. Hour {hour}: {count} {stat_type}s\n"
                            elif group == 'day':
                                day_of_week, count = row
                                day_name = ['Sunday', 'Monday', 'Tuesday', 'Wednesday',
                                            'Thursday', 'Friday', 'Saturday'][int(day_of_week)]
                                message += f"{i}. {day_name}: {count} {stat_type}s\n"
                        await ctx.send(message)
                else:
                    await ctx.send("No data available for the selected filters.", delete_after=12)
        except sqlite3.Error as e:
            await ctx.send(f"An error occurred with the database:\n{str(e)}")

    async def _calculate_total_listening_time(self, ctx, cursor, timeframe, user):
        """
        Calculates the total listening time, both globally and per user.
        """
        query = "SELECT SUM(playback_speed * duration) as total_time FROM music_actions WHERE action = 'request' AND guild_id = ?"
        params = [ctx.guild.id]

        if timeframe == "today":
            query += " AND DATE(timestamp) = DATE('now')"
        elif timeframe == "week":
            query += " AND timestamp >= DATE('now', '-7 days')"
        elif timeframe == "month":
            query += " AND timestamp >= DATE('now', '-30 days')"

        if user:
            query += " AND user_id = ?"
            params.append(str(user.id))

        cursor.execute(query, params)
        result = cursor.fetchone()

        if result and result[0]:
            total_seconds = result[0]
            total_time = format_time(total_seconds)
            user_message = f"Total listening time for {user.display_name}: **{total_time}**" if user else f"Total listening time: **{total_time}**"
            await ctx.send(user_message)
        else:
            await ctx.send("No data available for the selected filters.")

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        """Cleans up the player when the bot leaves (or is kicked from) voice."""
        if member == self.bot.user:
            if before.channel and not after.channel:
                # Look up without creating: a disconnect must not spawn a player.
                music_player = self.music_manager.players.get(before.channel.guild.id)
                if music_player is not None:
                    music_player.queue.clear()
                    await music_player.stop_playing()

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        """Handles the event when the bot is removed from a guild."""
        music_player = self.music_manager.players.get(guild.id)
        if music_player is not None:
            music_player.queue.clear()
            await music_player.cancel_disconnect_timer()
        voice_client = discord.utils.get(self.bot.voice_clients, guild=guild)
        if voice_client:
            voice_client.stop()
            try:
                await voice_client.disconnect(force=True)
            except Exception as e:
                log_debug(self.bot, f"Voice disconnect after guild removal failed: {e}")
        self.music_manager.cleanup_player(guild.id)


async def setup(bot: commands.Bot):
    """Loads the cog."""
    try:
        await bot.add_cog(MusicCog(bot))
    except Exception as e:
        log_error(bot, f"Error loading MusicCog: {str(e)}")
