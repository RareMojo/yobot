"""Discord-facing helpers: embeds, formatting, joining voice, and startup sync."""
import json
from datetime import datetime, timezone

import discord
from discord.ext import commands

from utils.logger import log_error

DAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']


def create_embed(title: str, description: str, color: discord.Color, thumbnail: str = None) -> discord.Embed:
    """An embed with the bot's standard footer (name and UTC time)."""
    embed = discord.Embed(title=title, description=description, color=color)
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    embed.set_footer(text="  yobot | " + datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S') + " UTC")
    return embed


def format_time(seconds) -> str:
    """
    Formats seconds as 'M:SS' or 'H:MM:SS'.
    >>> format_time(65)
    '1:05'
    >>> format_time(3665)
    '1:01:05'
    """
    total_seconds = int(seconds)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def generate_progress_bar(progress_percentage: float) -> str:
    """
    A 10-block progress bar.
    >>> generate_progress_bar(0.5)
    '▰▰▰▰▰▱▱▱▱▱'
    """
    total_bars = 10
    filled_bars = int(progress_percentage * total_bars)
    return "▰" * filled_bars + "▱" * (total_bars - filled_bars)


async def join_voice_channel(bot: commands.Bot, ctx, allowed_text_channels: list):
    """Joins (or moves to) the author's voice channel. Returns the VoiceClient, or None."""
    if ctx.author.voice is None:
        await ctx.send("You need to be in a voice channel to use this command!", delete_after=12)
        return None
    if ctx.channel.id not in allowed_text_channels:
        await ctx.send("You need to type in the music chat to use this command!", delete_after=12)
        return None

    voice_channel = ctx.author.voice.channel
    voice_client = discord.utils.get(bot.voice_clients, guild=ctx.guild)
    try:
        if voice_client is None:
            voice_client = await voice_channel.connect()
        elif voice_client.channel != voice_channel:
            await voice_client.move_to(voice_channel)
    except Exception as e:
        await ctx.send(f"An unexpected error occurred:\n{e}\n\nReport this to your server admin if you think this is a bug.")
        log_error(bot, f"Unexpected error in join_voice_channel: {e}")
        return None
    return voice_client


async def welcome_to_bot(bot: commands.Bot) -> None:
    """Logs the bot's details and a welcome message once it's ready."""
    bot_name = bot.config.get("bot_name")
    bot.log.info("Bot Instance Details:")
    bot.log.info(f"Display name: {bot_name}")
    bot.log.info(f"Presence: {bot.config.get('presence')}")
    for guild in bot.guilds:
        bot.log.info(f"Linked with {guild} | ID: {guild.id}")
    bot.log.info("Bot is online and ready.")
    if bot.config.get("update_bot") == False:
        bot.log.info(f"Welcome back to {bot_name}, {bot.config.get('owner_name')}!")
    else:
        bot.log.info(f"Welcome to {bot_name}!")
        bot.log.info("Be sure to check out the documentation at the GitHub repository.")
    bot.log.info("Type 'help' for a list of terminal commands.")


async def update_with_discord(bot: commands.Bot) -> None:
    """Pushes the configured name, avatar and presence to Discord when `update_bot` is set."""
    if bot.config.get("update_bot") != True:
        bot.log.info("Bot settings are up to date.")
        bot.log.info("Connected to Discord.")
        return

    bot.log.info("First run or changes detected!")
    bot.log.info("Setting name, presence, and avatar to config values.")
    bot.log.warning("This action is rate limited, so to change it later, edit the config file.")
    bot.log.warning("You may also manually set these attributes with the terminal.")
    try:
        with open(bot.avatar_file, "rb") as f:
            await bot.user.edit(avatar=f.read())
        await bot.user.edit(username=bot.config.get("bot_name"))
        await bot.change_presence(
            status=discord.Status.online,
            activity=discord.Activity(type=discord.ActivityType.watching, name=bot.config.get("presence")))
    except Exception as e:
        bot.log.error(f"Error: {e}")
        bot.log.error("Failed to synchronize bot settings with Discord.")
        bot.log.warning("Bot name, avatar, or presence not changed on Discord servers.")
        bot.log.warning("This will be run again on next startup.")
        return

    bot.log.debug("Successfully synchronized bot settings with Discord.")
    bot.config["update_bot"] = False
    with open(bot.config_file, "w") as f:
        json.dump(bot.config, f, indent=4)
