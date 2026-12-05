"""Console commands. Add one by writing an async function and listing it in COMMANDS."""
import asyncio
import json
import logging
import threading
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

import discord
from discord.ext import commands

from utils.config import update_config

BLACK, CYAN, GREEN, PURPLE, BOLD, RESET = ("\u001b[30m", "\u001b[36m", "\u001b[32m",
                                            "\u001b[35m", "\u001b[1m", "\u001b[0m")


# ------------------------------------------------------------------ prompts
async def ainput(prompt: str = "") -> str:
    """input() without blocking the event loop.

    Runs in a daemon thread so a pending prompt never keeps the process alive at
    exit. Raises EOFError when the console has no input (e.g. stdin closed).
    """
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def settle(setter, value):
        if not future.done():
            setter(value)

    def read():
        try:
            value = input(prompt)
        except BaseException as e:  # EOFError, KeyboardInterrupt
            loop.call_soon_threadsafe(settle, future.set_exception, e)
        else:
            loop.call_soon_threadsafe(settle, future.set_result, value)

    threading.Thread(target=read, name="console-input", daemon=True).start()
    return await future


async def confirm(bot: commands.Bot, prompt: str) -> bool:
    """Asks a yes/no question until it gets an answer."""
    while True:
        answer = (await ainput(prompt)).strip().lower()
        if answer in ("true", "t", "yes", "y"):
            return True
        if answer in ("false", "f", "no", "n"):
            return False
        bot.log.warning("Invalid input. Try again.")


def read_config(bot: commands.Bot) -> dict:
    with open(bot.config_file, "r") as f:
        return json.load(f)


# ----------------------------------------------------------------- commands
async def exit_bot(bot: commands.Bot) -> None:
    bot.log.debug("Shutting down Bot...")
    await bot.stop_bot()


async def show_help(bot: commands.Bot) -> None:
    bot.log.info(f"{BLACK}{'-' * 24}[ {PURPLE}{BOLD}Available commands{RESET}{BLACK} ]{'-' * 24}{RESET}")
    bot.log.info("")
    bot.log.info(f"{CYAN}Simply type the command you want to execute and press enter.{RESET}")
    bot.log.info(f"{CYAN}A brief description of the command will be displayed below.{RESET}")
    bot.log.info("")
    for command in COMMANDS:
        bot.log.info(f"{GREEN}{command.name:<30}{BLACK}- {command.help:<45}{RESET}")
    bot.log.info("")
    bot.log.info(f"{BLACK}{'-' * 22}[ {PURPLE}{BOLD}End available commands{RESET}{BLACK} ]{'-' * 22}{RESET}")


async def show_aliases(bot: commands.Bot) -> None:
    bot.log.info(f"{BLACK}{'-' * 24}[ {PURPLE}{BOLD}Command Aliases{RESET}{BLACK} ]{'-' * 24}{RESET}")
    bot.log.info("")
    for command in COMMANDS:
        aliases = ", ".join(command.aliases)
        bot.log.info(f"{GREEN}{command.name:<30}{BLACK}- {aliases:<45}{RESET}")
    bot.log.info("")
    bot.log.info(f"{BLACK}{'-' * 22}[ {PURPLE}{BOLD}End command aliases{RESET}{BLACK} ]{'-' * 22}{RESET}")


async def ping(bot: commands.Bot) -> None:
    bot.log.info("Pong!")


async def set_bot_name(bot: commands.Bot) -> None:
    current = read_config(bot).get("bot_name")
    bot.log.info(f"Current name: {current}")
    if not await confirm(bot, "Do you want to change the bot name? (y/n) "):
        bot.log.info("Name not changed.")
        return
    new_name = await ainput("Enter new bot name: ")
    try:
        await bot.user.edit(username=new_name)
    except discord.HTTPException as e:
        bot.log.error(f"Error: {e}")
        bot.log.warning("Bot name not changed on Discord servers.")
        return
    update_config(bot.config_file, {"bot_name": new_name})
    bot.config["bot_name"] = new_name
    bot.display_name = new_name
    bot.log.info(f"Config change, bot_name: {current} -> {new_name}")


async def set_bot_presence(bot: commands.Bot) -> None:
    current = read_config(bot).get("presence")
    bot.log.info(f"Current presence: {current}")
    if not await confirm(bot, "Do you want to change the presence? (y/n) "):
        bot.log.info("Presence not changed.")
        return
    new_presence = await ainput("Enter new presence: ")
    update_config(bot.config_file, {"update_bot": True, "presence": new_presence})
    try:
        await bot.change_presence(activity=discord.Game(name=new_presence))
    except discord.HTTPException as e:
        bot.log.error(f"Error: {e}")
        bot.log.warning("Presence not changed.")
        return
    bot.log.info(f"Config change, presence: {current} -> {new_presence}")


async def set_bot_avatar(bot: commands.Bot) -> None:
    bot.log.info("This sets the avatar to the image at assets/images/avatar.png")
    if not await confirm(bot, "Do you want to change the avatar? (y/n) "):
        bot.log.info("Avatar not changed.")
        return
    with open(bot.avatar_file, "rb") as f:
        new_avatar = f.read()
    try:
        await bot.user.edit(avatar=new_avatar)
    except discord.HTTPException as e:
        bot.log.error(f"Error: {e}")
        bot.log.warning("Avatar not changed on Discord servers.")
        bot.log.warning("It will automatically be changed on the next startup.")
        return
    update_config(bot.config_file, {"update_bot": True})
    bot.log.info("Avatar changed.")


async def set_owner(bot: commands.Bot) -> None:
    current = read_config(bot).get("owner_name")
    bot.log.info(f"Current owner: {current}")
    if not await confirm(bot, "Do you want to change bot owner? (y/n) "):
        bot.log.info("Owner not changed.")
        return
    new_owner_name = await ainput("Enter new owner name: ")
    update_config(bot.config_file, {"update_bot": True, "owner_name": new_owner_name})
    bot.log.info(f"Config change, owner_name: {current} -> {new_owner_name}")


async def sync_commands(bot: commands.Bot) -> None:
    if not await confirm(bot, "Do you want to synchronize commands? (y/n) "):
        bot.log.info("Commands not synchronized.")
        return
    bot.log.debug("Updating commands on Discord servers...")
    sync_list = await bot.tree.sync()
    bot.log.info(f"{len(sync_list)} commands synchronized.")
    bot.config["update_bot"] = True


async def wipe_config(bot: commands.Bot) -> None:
    bot.log.warning("This will wipe the config file and shut down Bot.")
    if not (await confirm(bot, "Do you want to wipe the config file? (y/n) ")
            and await confirm(bot, "Are you sure you want to wipe config and restart? (y/n) ")):
        bot.log.info("Config file not wiped.")
        return
    with open(bot.config_file, "w") as f:
        f.write("")
    bot.log.info("Config file wiped.")
    bot.log.warning("Bot will now shut down.")
    await bot.stop_bot()


async def toggle_debug_mode(bot: commands.Bot) -> None:
    enable = read_config(bot).get("log_level") != "DEBUG"
    bot.log.info("Enabling debug mode..." if enable else "Disabling debug mode...")
    update_config(bot.config_file, {"log_level": "DEBUG" if enable else "INFO"})
    if enable:
        bot.log.setLevel(logging.DEBUG)
    bot.log.info("Restarting to apply changes...")
    await ainput("Press ENTER to EXIT.")
    await bot.stop_bot()


@dataclass(frozen=True)
class TerminalCommand:
    name: str
    aliases: tuple
    help: str
    func: Callable[[commands.Bot], Awaitable[None]]


COMMANDS = [
    TerminalCommand("exit", ("quit", "shutdown"), "Shuts Bot and the script down.", exit_bot),
    TerminalCommand("help", ("h", "?"), "Displays this message.", show_help),
    TerminalCommand("ping", ("p",), "Pongs.", ping),
    TerminalCommand("setbotname", ("setbot", "sbn"), "Changes the current Bot name.", set_bot_name),
    TerminalCommand("setpresence", ("setpres", "sp"), "Changes the current Bot presence.", set_bot_presence),
    TerminalCommand("setavatar", ("setava", "sa"), "Changes the current Bot avatar.", set_bot_avatar),
    TerminalCommand("setowner", ("setown",), "Sets the owner of the bot.", set_owner),
    TerminalCommand("reload", ("sync", "r"), "Synchronizes commands with Discord.", sync_commands),
    TerminalCommand("wipebot", ("wipeconfig", "wipe", "wb"), "Wipes the bot's configuration files.", wipe_config),
    TerminalCommand("aliases", ("alias", "a"), "Lists all command aliases.", show_aliases),
    TerminalCommand("debug", ("d",), "Toggles debug mode.", toggle_debug_mode),
]

_LOOKUP = {key: command for command in COMMANDS for key in (command.name, *command.aliases)}


def find_command(text: str) -> Optional[TerminalCommand]:
    return _LOOKUP.get(text.strip().lower())
