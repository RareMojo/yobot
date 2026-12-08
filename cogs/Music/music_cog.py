import asyncio
import sqlite3
from typing import Optional

import discord
from discord.ext import commands

from cogs.Music.music_manager import MusicManager
from cogs.Music.music_player import MusicPlayer, QueueItem
from cogs.Music.music_stats import MusicStats
from utils.charts import send_chart
from utils.discord_helpers import DAY_NAMES, create_embed, format_time, join_voice_channel
from utils.logger import log_debug, log_error

NOT_IN_VOICE = "You need to be in a voice channel to use this command!"
NOT_IN_MUSIC_CHAT = "You need to type in the music chat to use this command!"
# After the bot leaves voice, how long to wait for discord.py's automatic
# reconnect before treating it as a real disconnect (seconds).
RECONNECT_GRACE = 10.0
RECONNECT_POLL = 0.5


class MusicCog(commands.Cog, name="MusicCog", description="Streams audio from the internet with various effects."):

    PLAYER_CONTROLS = MusicPlayer.REACTIONS
    SPEED_STEPS = {'🐢': -1, '🐇': 1}
    SPEED_NAMES = {0.75: 'slow', 1.0: 'normal', 1.25: 'fast'}
    REQUEST_ICON = ':satellite: '
    THUMBNAIL = 'https://i.imgur.com/tSuXN8P.png'

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.music_channel_ids = self.bot.config['music_channel_ids']
        self.stats = MusicStats(bot.db)
        self.music_manager = MusicManager(bot, self.stats)
        log_debug(bot, "MusicCog initialized.")

    async def _check_music_context(self, ctx) -> bool:
        """True if the author is in voice and typing in a music channel; otherwise says why."""
        if ctx.author.voice is None:
            await ctx.send(NOT_IN_VOICE, delete_after=12)
            return False
        if ctx.channel.id not in self.music_channel_ids:
            await ctx.send(NOT_IN_MUSIC_CHAT, delete_after=12)
            return False
        return True

    async def _request(self, ctx, query: str, speed: float, announcement: str):
        """Joins voice and plays or queues `query` (shared by /play, /slowplay, /fastplay, /replay)."""
        voice_client = await join_voice_channel(self.bot, ctx, self.music_channel_ids)
        if voice_client is None:
            return
        player = self.music_manager.get_or_create(ctx.guild)
        if len(player.queue) >= player.MAX_QUEUE:
            await ctx.send(f"The queue is full! Maximum queue size is {player.MAX_QUEUE} songs.", delete_after=12)
            return
        await ctx.send(f"{self.REQUEST_ICON} **Song Requested**\n{announcement}")
        await player.play(QueueItem(query, speed, ctx.author, ctx.channel), voice_client)

    # ------------------------------------------------------------- commands
    @commands.hybrid_command(name="play", help="Plays a song provided by the user. Can be search term or URL.")
    async def play_song(self, ctx, song: str):
        """Plays a song based on the provided song URL or search term."""
        await ctx.defer()  # joining voice can exceed Discord's 3s slash-command reply window
        await self._request(ctx, song, 1.0, f"Added to the queue:\n{song}")

    @commands.hybrid_command(name="slowplay", help="Plays a song at 0.75x speed.")
    async def slowplay(self, ctx, song: str):
        """Adds a song to the queue and plays at slow 0.75x speed."""
        await ctx.defer()
        await self._request(ctx, song, 0.75, f"Added song at slowplay speed to the queue:\n{song}")

    @commands.hybrid_command(name="fastplay", help="Plays a song at 1.25x speed.")
    async def fastplay(self, ctx, song: str):
        """Adds a song to the queue and plays at fast 1.25x speed."""
        await ctx.defer()
        await self._request(ctx, song, 1.25, f"Added song at fastplay speed to the queue:\n{song}")

    # for jonston
    @commands.hybrid_command(name="replay", help="Plays the most recent song played in general.")
    async def replay_song(self, ctx):
        """Plays the most recent song played in the current guild."""
        await ctx.defer()
        recent_song = await self.stats.most_recent_request(ctx.guild.id)
        if recent_song is None:
            await ctx.send("No songs have been requested yet!", delete_after=12)
            return
        media_title, media_url, playback_speed, user_name = recent_song
        playback_speed = playback_speed or 1.0
        await self._request(
            ctx, media_url, playback_speed,
            f"Added the most recent song to the queue:\n{media_title} requested by {user_name} (at speed {playback_speed}x)")

    @commands.hybrid_command(name="stop", help="Stops the audio and clears the queue.")
    async def stop(self, ctx):
        """Stops the audio and clears the queue."""
        if not await self._check_music_context(ctx):
            return
        player = self.music_manager.get(ctx.guild.id)
        if player and await player.stop():
            await ctx.send("Stopping audio and clearing the queue.", delete_after=12)
        else:
            await ctx.send("No audio is playing.", delete_after=12)

    @commands.hybrid_command(name="skip", help="Skips the current song.")
    async def skip(self, ctx):
        """Skips the current song."""
        if not await self._check_music_context(ctx):
            return
        player = self.music_manager.get(ctx.guild.id)
        if player and await player.skip(ctx.author):
            await ctx.send("Skipping song.", delete_after=12)
        else:
            await ctx.send("No audio is playing.", delete_after=12)

    @commands.hybrid_command(name="queue", help="Displays the current queue.")
    async def list_queue(self, ctx):
        """Lists the current queue."""
        player = self.music_manager.get(ctx.guild.id)
        queue = player.queue_snapshot() if player else []
        if not queue:
            await ctx.send("The queue is empty.", delete_after=12)
            return

        queue_list = ""
        for index, item in enumerate(queue, start=1):
            entry = f"<{item.query}>" if item.is_url else item.query
            speed_note = f" at {item.speed}x" if item.speed != 1.0 else ""
            line = f"{index}. {entry}{speed_note} requested by {item.requester.display_name}\n"
            if len(queue_list) + len(line) > 3800:  # embed descriptions max out at 4096
                queue_list += f"...and {len(queue) - index + 1} more\n"
                break
            queue_list += line

        embed = create_embed("Current Queue", f"Current queue:\n{queue_list}", discord.Color.blue(), self.THUMBNAIL)
        await ctx.send(embed=embed)

    @commands.hybrid_command(name="clear", help="Clears the current queue.")
    async def clear_queue(self, ctx):
        """Clears the queue."""
        if not await self._check_music_context(ctx):
            return
        player = self.music_manager.get(ctx.guild.id)
        if player:
            player.clear_queue()
        await ctx.send("Queue cleared.", delete_after=12)

    @commands.hybrid_command(name="volume", help="Sets the volume of the music player.")
    async def set_volume(self, ctx, volume: Optional[int] = None):
        """Sets the volume of the music player (0-100). Applies now and to later songs."""
        if not await self._check_music_context(ctx):
            return
        if volume is None:
            embed = create_embed(
                "Current Volume",
                f"The current volume is: {self.bot.config['media_volume']}\nUse /volume <0-100> to set the volume.",
                discord.Color.blue(), self.THUMBNAIL)
        elif not 0 <= volume <= 100:
            embed = create_embed("Invalid Volume", "Volume must be between 0 and 100.", discord.Color.red(), self.THUMBNAIL)
        else:
            self.music_manager.get_or_create(ctx.guild).set_volume(volume)
            embed = create_embed("Volume Set", f"Volume set to {volume}", discord.Color.green(), self.THUMBNAIL)
        await ctx.send(embed=embed)

    # ------------------------------------------------------- player buttons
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
        music_player = self.music_manager.get(payload.guild_id)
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

    async def _handle_player_control(self, emoji, message, user, player: MusicPlayer):
        channel = message.channel

        if emoji == '▶️':
            player.resume()

        elif emoji == '⏸️':
            player.pause()

        elif emoji == '⏹️':
            if await player.stop():
                await channel.send("Audio stopped and queue cleared.", delete_after=12)

        # for jonston
        elif emoji == '⏮️':
            if user.voice is None:
                await channel.send(NOT_IN_VOICE, delete_after=12)
            elif player.replay_current(user, channel):
                await channel.send("Previous song will be played again.", delete_after=12)
            else:
                await channel.send("No previous song to play.", delete_after=12)

        elif emoji == '⏭️':
            if user.voice is None:
                await channel.send(NOT_IN_VOICE, delete_after=12)
            elif await player.skip(user):
                await channel.send("Skipping song.", delete_after=12)

        elif emoji in self.SPEED_STEPS:
            # Take the user's reaction back off so the button can be pressed again.
            try:
                await message.remove_reaction(emoji, user)
            except discord.HTTPException:
                pass  # needs Manage Messages; the button still works once per user
            if user.voice is None:
                await channel.send(NOT_IN_VOICE, delete_after=12)
                return
            step = self.SPEED_STEPS[emoji]
            speed = player.current_playback_speed
            if (step < 0 and speed <= MusicPlayer.SPEEDS[0]) or (step > 0 and speed >= MusicPlayer.SPEEDS[-1]):
                await channel.send(f"Already at the {'slowest' if step < 0 else 'fastest'} speed.", delete_after=12)
                return
            new_speed = await player.change_speed(step)
            if new_speed is not None:
                await channel.send(f"{emoji} Speed set to {self.SPEED_NAMES.get(new_speed, new_speed)} ({new_speed}x).", delete_after=12)

        elif emoji == '❤️':
            try:
                if await player.like(user):
                    await channel.send(f"❤️ **{user.display_name}** liked the song.", delete_after=12)
            except sqlite3.Error:
                await channel.send("Error while recording like.", delete_after=12)

    # ---------------------------------------------------------------- stats
    @commands.hybrid_command(name="musicstats", help="request/like/skip/duration | all/today/week/month | song/hour/day | bar/pie")
    async def music_stats(self, ctx, stat_type: str = "request", timeframe: str = "all", user: discord.Member = None, chart: str = None, group: str = "song"):
        await ctx.defer()  # chart generation can exceed the 3s reply window
        if stat_type not in ('request', 'like', 'skip', 'duration'):
            await ctx.send(f"**Error**\nInvalid stat_type: {stat_type}.\nValid options are: request, like, skip, duration.", delete_after=12)
            return
        if timeframe not in ('all', 'today', 'week', 'month'):
            await ctx.send(f"**Error**\nInvalid timeframe: {timeframe}.\nValid options are: all, today, week, month.", delete_after=12)
            return
        if chart not in ('bar', 'pie', None):
            await ctx.send(f"**Error**\nInvalid chart type: {chart}.\nValid options are: bar, pie.", delete_after=12)
            return
        if group not in ('song', 'hour', 'day'):
            await ctx.send(f"**Error**\nInvalid group: {group}.\nValid options are: song, hour, day.", delete_after=12)
            return

        user_id = user.id if user else None
        if stat_type == "duration":
            total = await self.stats.total_listening_time(ctx.guild.id, timeframe, user_id)
            if total:
                who = f" for {user.display_name}" if user else ""
                await ctx.send(f"Total listening time{who}: **{format_time(total)}**")
            else:
                await ctx.send("No data available for the selected filters.")
            return

        data = await self.stats.top(ctx.guild.id, stat_type, timeframe, group, user_id)
        if not data:
            await ctx.send("No data available for the selected filters.", delete_after=12)
            return

        title = f"Top {stat_type}s by {group} ({timeframe})"
        if chart:
            await send_chart(ctx, chart, data, title=title, xlabel=group.title(),
                             ylabel=f"Number of {stat_type}s", group=group)
            return

        message = f"**{title}:**\n"
        for i, row in enumerate(data, start=1):
            if group == 'song':
                media_title, media_url, count = row
                message += f"{i}. [{media_title}](<{media_url}>): {count} {stat_type}s\n"
            elif group == 'hour':
                hour, count = row
                message += f"{i}. Hour {hour}: {count} {stat_type}s\n"
            else:
                day_of_week, count = row
                message += f"{i}. {DAY_NAMES[int(day_of_week)]}: {count} {stat_type}s\n"
        await ctx.send(message)

    # ------------------------------------------------------------- lifecycle
    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        """Stops the player when the bot leaves (or is kicked from) voice.

        When the voice connection drops, discord.py leaves the channel for a
        moment and rejoins, and its audio thread holds the song until then.
        So the player stops only if the bot hasn't rejoined within
        RECONNECT_GRACE seconds; stopping at once would end the song and wipe
        the queue on every network blip.
        """
        if member == self.bot.user and before.channel and not after.channel:
            guild = before.channel.guild
            # Look up without creating: a disconnect must not spawn a player.
            if self.music_manager.get(guild.id) is None:
                return
            loop = asyncio.get_running_loop()
            deadline = loop.time() + RECONNECT_GRACE
            while loop.time() < deadline:
                await asyncio.sleep(RECONNECT_POLL)
                voice_client = getattr(guild, 'voice_client', None)
                if voice_client is not None and voice_client.is_connected():
                    log_debug(self.bot, f"Voice reconnected in '{guild.name}'; music keeps playing.")
                    return
            player = self.music_manager.get(guild.id)
            if player is not None:
                await player.stop()

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        """Stops music and forgets the player when the bot is removed from a guild."""
        player = self.music_manager.get(guild.id)
        if player is not None:
            await player.stop()
            await player.cancel_disconnect_timer()
        voice_client = discord.utils.get(self.bot.voice_clients, guild=guild)
        if voice_client:
            try:
                await voice_client.disconnect(force=True)
            except Exception as e:
                log_debug(self.bot, f"Voice disconnect after guild removal failed: {e}")
        self.music_manager.remove(guild.id)


async def setup(bot: commands.Bot):
    """Loads the cog."""
    await bot.add_cog(MusicCog(bot))
