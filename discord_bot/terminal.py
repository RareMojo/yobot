from discord.ext import commands

from utils.terminal_cmds import ainput, find_command

GREEN, PURPLE, BLACK, BOLD, RESET = "\x1b[32m", "\x1b[35m", "\x1b[30m", "\x1b[1m", "\x1b[0m"


async def terminal_command_loop(bot: commands.Bot):
    """Reads console commands until the bot stops (see utils/terminal_cmds.py for the commands)."""
    owner_name = bot.config.get("owner_name")
    bot_name = bot.config.get("bot_name")
    prompt = (f"{BOLD}{GREEN}{owner_name}{RESET}{BOLD}{BLACK}@{RESET}{BOLD}{PURPLE}{bot_name}{RESET}"
              f"{BLACK}{BOLD}: > {RESET}")

    while bot.running:
        try:
            line = await ainput(prompt)
        except EOFError:
            bot.log.debug("Console input closed; terminal commands disabled.")
            return
        await handle_terminal_command(bot, line)


async def handle_terminal_command(bot: commands.Bot, line: str):
    user_command = line.strip().lower()
    if not user_command:
        return
    bot.log.info(f"Received command: {user_command}")
    command = find_command(user_command)
    if command is None:
        bot.log.info(f"{user_command} is not a recognized command.")
        return
    try:
        await command.func(bot)
    except Exception as e:
        bot.log.error(f"Error in terminal command {command.name}: {e}")
