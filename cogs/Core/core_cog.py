import traceback
from datetime import timedelta

import discord
from discord import Forbidden, HTTPException, NotFound
from discord.ext import commands

from utils.charts import send_chart
from utils.db import timeframe_filter
from utils.discord_helpers import DAY_NAMES, update_with_discord, welcome_to_bot
from utils.logger import log_debug, log_error, log_info

SCHEMA = '''
CREATE TABLE IF NOT EXISTS command_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    command_name TEXT NOT NULL,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_command_usage_guild_id ON command_usage (guild_id);
'''

STATS_GROUPS = {
    'command': ("SELECT command_name, COUNT(*) AS count", "GROUP BY command_name"),
    'hour': ("SELECT strftime('%H', timestamp) AS hour, COUNT(*) AS count", "GROUP BY hour"),
    'day': ("SELECT strftime('%w', timestamp) AS day_of_week, COUNT(*) AS count", "GROUP BY day_of_week"),
}


class CoreCog(commands.Cog, name="CoreCog", description="The core cog for the bot."):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.guild_whitelist = self.bot.config['guild_whitelist']
        self.bot.db.executescript(SCHEMA)

    def bot_check(self, ctx: commands.Context) -> bool:
        """Global check: commands only work in servers, not DMs."""
        return ctx.guild is not None

    @commands.Cog.listener()
    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        # Hybrid/slash invocations wrap the real error; unwrap it.
        error = getattr(error, "original", error)

        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.CommandOnCooldown):
            await ctx.send(f"This command is on cooldown. Try again in {round(error.retry_after, 2)} seconds.", ephemeral=True, delete_after=10)
        elif isinstance(error, (commands.MissingPermissions, commands.BotMissingPermissions)):
            who = "You" if isinstance(error, commands.MissingPermissions) else "I"
            await ctx.send(f"{who} need the following permission(s): {', '.join(error.missing_permissions)}", ephemeral=True, delete_after=10)
        elif isinstance(error, (commands.MissingRequiredArgument, commands.BadArgument)):
            await ctx.send(f"Invalid command usage: {error}", ephemeral=True, delete_after=10)
        elif isinstance(error, commands.CheckFailure):
            await ctx.send("You can't use this command here.", ephemeral=True, delete_after=10)
        else:
            command_name = ctx.command.qualified_name if ctx.command else "unknown"
            tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))
            log_error(self.bot, f"Unhandled error in command '{command_name}':\n{tb}")
            try:
                await ctx.send("Something went wrong running that command. It has been logged.", ephemeral=True, delete_after=10)
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_connect(self):
        try:
            await update_with_discord(self.bot)
            log_debug(self.bot, "Bot connected to Discord.")
        except Exception as e:
            log_error(self.bot, f"Error updating Bot: {str(e)}")

    @commands.Cog.listener()
    async def on_ready(self):
        await welcome_to_bot(self.bot)
        self.bot.start_terminal()  # no-op after the first ready (reconnects fire on_ready again)

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        if guild.id not in self.guild_whitelist:
            log_info(self.bot, f"Left guild not in whitelist: {guild.name} (ID: {guild.id})")
            await guild.leave()
        else:
            log_info(self.bot, f"Joined whitelisted guild: {guild.name} (ID: {guild.id})")

    @commands.hybrid_command(name="helpyobot", help="Displays help with available commands.")
    async def help_command(self, ctx: commands.Context):
        """Sends the help command with available commands to the user via DM, grouped by cog."""
        await ctx.defer(ephemeral=True)  # sending several DMs can exceed the 3s reply window

        text_logo = self.bot.text_logo.read_text()

        commands_by_cog = {}

        for command in self.bot.commands:
            if not command.hidden:
                cog_name = command.cog_name or "Uncategorized"
                if cog_name not in commands_by_cog:
                    commands_by_cog[cog_name] = []
                commands_by_cog[cog_name].append(command)

        if "Uncategorized" in commands_by_cog:
            if len(commands_by_cog["Uncategorized"]) == 1 and commands_by_cog["Uncategorized"][0].name == "help":
                del commands_by_cog["Uncategorized"]

        commands_list = ""
        for cog_name, commands in commands_by_cog.items():
            if cog_name.endswith("Cog"):
                cog_name = cog_name[:-3]
            commands_list += f"-= {cog_name} Commands =-\n\n"
            for command in commands:
                command_line = f"/{command.name:<20} - {command.help or 'No description available.'}\n"
                commands_list += command_line
            commands_list += "\n"

        commands_per_message = 1800
        chunks = []
        current_chunk = ""

        for line in commands_list.splitlines():
            if len(current_chunk) + len(line) + 1 > commands_per_message:
                chunks.append(current_chunk)
                current_chunk = ""
            current_chunk += line + "\n"

        if current_chunk:
            chunks.append(current_chunk)

        try:
            await ctx.author.send(f"```{text_logo}```")

            for chunk in chunks:
                await ctx.author.send(f"```{chunk}```")
            await ctx.send("I’ve sent you a DM with the available commands!", ephemeral=True, delete_after=8)
        except discord.Forbidden:
            await ctx.send("I couldn’t send you a DM. Please check your DM settings or contact an Admin.", ephemeral=True, delete_after=8)
            log_debug(self.bot, "User or server has DMs disabled.")

    @commands.hybrid_command(name="prune", description="Delete a specified number of the bot's messages, except for certain command responses.")
    @commands.has_guild_permissions(manage_messages=True)
    async def prune(self, ctx: commands.Context, amount: int):
        """Deletes a specified number of the bot's own messages in the current channel, excluding certain command replies."""
        await ctx.send("Deleting messages...", ephemeral=True,  delete_after=5)

        if amount < 1:
            await ctx.send("You must specify a number greater than 0.")
            return

        if not ctx.channel.permissions_for(ctx.guild.me).manage_messages:
            await ctx.send("I don't have permissions to delete messages here.")
            return

        def is_bot_message(message):
            return message.author == self.bot.user

        # a means of protecting certain messages from deletion
        protected_phrases = [
            "Song Requested",  # music requests
            "Added song",  # music requests
            "Added to queue",  # legacy music requests
            "added to the queue",  # legacy music requests
            "Now Playing",  # music player
            "Progress",  # music player fail over
        ]

        def is_protected_message(message):
            return any(phrase in message.content for phrase in protected_phrases)

        try:
            to_delete = []
            skipped = 0
            # Cap how far back we scan so a huge channel can't stall the command.
            async for message in ctx.channel.history(limit=max(amount * 20, 1000)):
                if len(to_delete) >= amount:
                    break
                if is_bot_message(message):
                    if is_protected_message(message):
                        skipped += 1
                    else:
                        to_delete.append(message)

            skipped_note = (f" Skipped {skipped} protected message(s) (song requests / player)."
                            if skipped else "")

            if not to_delete:
                await ctx.send(f"No messages to delete.{skipped_note}", delete_after=15)
                return

            # Bulk delete only accepts 2-100 messages under 14 days old; older ones
            # must be deleted one at a time.
            cutoff = discord.utils.utcnow() - timedelta(days=14)
            recent = [m for m in to_delete if m.created_at > cutoff]
            old = [m for m in to_delete if m.created_at <= cutoff]
            deleted = 0

            for i in range(0, len(recent), 100):
                batch = recent[i:i + 100]
                if len(batch) == 1:
                    await batch[0].delete()
                else:
                    await ctx.channel.delete_messages(batch)
                deleted += len(batch)

            for message in old:
                try:
                    await message.delete()
                    deleted += 1
                except NotFound:
                    pass

            # Protected messages are skipped, so deletions may reach far up the channel;
            # say so, otherwise it looks like nothing happened.
            oldest_days = (discord.utils.utcnow() - to_delete[-1].created_at).days
            age_note = f" The oldest was {oldest_days} day(s) old." if oldest_days >= 1 else ""
            await ctx.send(f"Deleted {deleted} of my own messages.{age_note}{skipped_note}", delete_after=15)
        except NotFound:
            await ctx.send("Some messages were already deleted.", delete_after=5)
        except Forbidden:
            await ctx.send("I don't have permission to delete messages in this channel.", delete_after=10)
            log_debug(
                self.bot, "Bot doesn't have permission to delete message in this channel.")
        except HTTPException as e:
            await ctx.send(f"Discord rejected the delete request: {e.text or e}", delete_after=10)
            log_error(self.bot, f"HTTP error in prune: {e}")

    @commands.Cog.listener()
    async def on_command(self, ctx: commands.Context):
        """Log command usage when any command is invoked."""
        if ctx.guild is None:
            return  # DMs are rejected by bot_check
        await self.bot.db.aexecute(
            'INSERT INTO command_usage (guild_id, command_name, user_id, user_name) VALUES (?, ?, ?, ?)',
            (ctx.guild.id, ctx.command.name if ctx.command else "unknown", ctx.author.id, ctx.author.display_name))

    @commands.hybrid_command(
        name="commandstats",
        help="timeframe: all/today/week/month | group: command/hour/day | command_name: command | chart: bar/pie"
    )
    @commands.has_guild_permissions(manage_messages=True)
    async def command_stats(self, ctx, timeframe: str = "all", user: discord.User = None, command_name: str = None, chart: str = None, group: str = "command"):
        """Command usage stats by command/hour/day, optionally filtered by user or command, as text or a chart."""
        await ctx.defer()  # chart generation can exceed the 3s reply window
        valid_timeframes = ["all", "today", "week", "month"]
        valid_charts = ["bar", "pie", None]
        valid_groups = ["command", "hour", "day"]

        if timeframe not in valid_timeframes:
            await ctx.send(f"Invalid timeframe: {timeframe}. Valid options are: 'all', 'today', 'week', 'month'.", delete_after=12)
            return

        if chart not in valid_charts:
            await ctx.send(f"Invalid chart type: {chart}. Valid options are: 'bar', 'pie'.", delete_after=12)
            return

        if group not in valid_groups:
            await ctx.send(f"Invalid group: {group}. Valid options are: 'command', 'hour', 'day'.", delete_after=12)
            return

        select_clause, group_clause = STATS_GROUPS[group]
        query = f"{select_clause} FROM command_usage WHERE guild_id = ?" + timeframe_filter(timeframe)
        params = [ctx.guild.id]
        if user:
            query += " AND user_id = ?"
            params.append(user.id)
        if command_name:
            query += " AND command_name = ?"
            params.append(command_name)
        query += f" {group_clause} ORDER BY count DESC"
        results = await self.bot.db.afetchall(query, params)

        if not results:
            await ctx.send("No command usage data available for the selected filters.")
        elif chart == "bar":
            await send_chart(ctx, 'bar', results, title=f"Command Usage Stats by {group.title()} ({timeframe})",
                             xlabel=group.title(), ylabel="Usage Count", group=group)
        elif chart == "pie":
            await send_chart(ctx, 'pie', results, title=f"Command Usage Distribution by {group.title()} ({timeframe})",
                             group=group)
        else:
            await self._send_text_stats(ctx, results, timeframe, user, command_name, group)

    async def _send_text_stats(self, ctx, results, timeframe, user, command_name, group):
        """
        Sends the command usage stats as a text message.
        """
        user_info = f" for {user.display_name}" if user else ""
        command_info = f" for command '{command_name}'" if command_name else ""
        message = f"**Command Usage Stats by {group.title()} ({timeframe}){user_info}{command_info}:**\n"

        if group == 'command':
            for command_name, count in results:
                message += f"- `{command_name}`: {count} uses\n"
        elif group == 'hour':
            for hour, count in results:
                message += f"- Hour {hour}: {count} uses\n"
        elif group == 'day':
            for day_of_week, count in results:
                message += f"- {DAY_NAMES[int(day_of_week)]}: {count} uses\n"

        await ctx.send(message)

    @commands.hybrid_command(name="chickensandwich", help="Displays the chicken sandwich.")
    async def chicken_sandwich(self, ctx: commands.Context):
        image_url = "https://www.burgerking.com.my/upload/image/Product/2/Long%20Chicken.png"
        await ctx.send(image_url)


async def setup(bot: commands.Bot):
    await bot.add_cog(CoreCog(bot))
    log_debug(bot, "CoreCog loaded.")
