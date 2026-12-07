import asyncio
import os
import sys
from pathlib import Path
from discord_bot.build import BuildBot
from utils.config import make_filepaths
from utils.console import install as install_console_copy

#                     __                 __
#                    /\ \               /\ \__
#  __  __      ___   \ \ \____    ___   \ \ ,_\
# /\ \/\ \    / __`\  \ \ '__`\  / __`\  \ \ \/
# \ \ \_\ \  /\ \L\ \  \ \ \L\ \/\ \L\ \  \ \ \_
#  \/`____ \ \ \____/   \ \_,__/\ \____/   \ \__\
#   `/___/> \ \/___/     \/___/  \/___/     \/__/
#      /\___/
#      \/__/
#
# yobot: A Cog-driven Discord bot written in Python.
# Thanks and have fun yall! -RareMojo


async def main():
    """
    Main entry point for the bot. Sets up paths, builds the bot, and starts it.
    """
    src_dir = Path(__file__).parent.absolute()
    paths = {
        "root": src_dir,
        "bot": src_dir / "discord_bot",
        "configs": src_dir / "configs",
        "src": src_dir,
        "data": src_dir / "data",
        "assets": src_dir / "assets",
        "logs": src_dir / "data" / "logs",
        "cogs": src_dir / "cogs",
    }

    make_filepaths(paths)

    builder = BuildBot(paths)
    bot = builder.build_bot()

    if bot:
        try:
            await bot.start_bot()  # cleans up after itself, also on Ctrl+C
        except Exception as e:
            bot.log.error(f"Unexpected error: {str(e)}")
        return getattr(bot, "restart_requested", False)
    else:
        print("Bot failed to build or start.")
        input("Press ENTER to EXIT.")
    return False


if __name__ == "__main__":
    install_console_copy()  # before any logger exists: the admin page's Server Console reads this copy
    try:
        restart = asyncio.run(main())
    except KeyboardInterrupt:
        restart = False  # Ctrl+C: start_bot() has already shut down cleanly
    if restart:
        # Restart from the admin page: run this script again in the same process, so
        # whatever started the bot (systemd, start.bat) keeps tracking it.
        os.execv(sys.executable, [sys.executable, *sys.argv])
