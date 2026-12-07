import asyncio
import hashlib
import json
import logging
import os
import traceback

from discord.ext import commands
from dotenv import load_dotenv

from discord_bot.terminal import terminal_command_loop
from utils.charts import shutdown_chart_pool
from utils.db import Database

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")


class Bot(commands.Bot):
    """The bot: config, paths, database, cog loading, and start/shutdown."""

    def __init__(self, intents, paths: dict, logger):
        self.log = logger
        self.log.debug("Bot built.")
        self.paths = paths
        self.configs_dir = self.paths["configs"]
        self.config_file = self.paths["configs"] / "config.json"
        self.avatar_file = self.paths["assets"] / "images" / "avatar.png"
        self.cogs_dir = self.paths["cogs"]
        self.data_dir = self.paths["data"]
        self.text_logo = self.paths["assets"] / "texts" / "logo.txt"
        self.discord_token = str(DISCORD_TOKEN)

        with open(self.config_file, "r") as f:
            self.config = json.load(f)

        self.display_name = self.config.get("bot_name")
        self.db = Database(self.data_dir / "server_stats.db")
        self._terminal_task = None

        super().__init__(command_prefix=self.config.get("prefix"), intents=intents)
        self.log.debug("Bot initialized.")
        self.running = True
        self.restart_requested = False  # set by the admin page; main.py then starts the bot again

    async def start_bot(self):
        """Loads the cogs and runs the bot until it is closed (terminal `exit`, Ctrl+C)."""
        self.log.info("Bot starting...")

        # bot.start() (unlike bot.run()) does not configure discord.py's logger, so its
        # internal errors (voice connections, audio player thread) would otherwise be lost.
        discord_log = logging.getLogger("discord")
        discord_log.setLevel(logging.INFO)
        for handler in self.log.handlers:
            discord_log.addHandler(handler)

        try:
            await self.load_cogs()
            await self.start(self.discord_token)
        finally:
            await self.shutdown()

    async def setup_hook(self):
        await self.sync_commands_if_changed()

    async def sync_commands_if_changed(self):
        """Pushes the slash commands to Discord when they differ from the last push.

        Without this, new commands only appeared after the console `reload`, which a bot
        running as a service has no way to type. The last pushed set is remembered as a
        hash in data/, so an unchanged bot doesn't sync on every start (Discord rate-limits it).
        """
        hash_file = self.data_dir / "commands.sha256"
        try:
            payload = json.dumps([c.to_dict(self.tree) for c in self.tree.get_commands()], sort_keys=True)
            digest = hashlib.sha256(payload.encode()).hexdigest()
            if hash_file.exists() and hash_file.read_text().strip() == digest:
                return
            synced = await self.tree.sync()
            hash_file.write_text(digest)
            self.log.info(f"Slash commands changed; {len(synced)} commands synchronized with Discord.")
        except Exception:
            self.log.error(f"Couldn't synchronize slash commands:\n{traceback.format_exc()}")

    def start_terminal(self):
        """Starts the console command loop, once (on_ready fires again after reconnects)."""
        if self._terminal_task is None:
            self._terminal_task = asyncio.create_task(terminal_command_loop(self), name="terminal")

    async def stop_bot(self):
        """Stops the bot; start_bot() then returns and the process exits."""
        self.log.info("Bot stopping...")
        self.running = False
        await self.close()

    async def shutdown(self):
        """Releases everything start_bot() started. Safe to call more than once."""
        self.running = False
        if self._terminal_task is not None and self._terminal_task is not asyncio.current_task():
            self._terminal_task.cancel()
        shutdown_chart_pool()
        if not self.is_closed():
            await self.close()

    async def load_cogs(self):
        """Loads every *cog.py under the cogs folder. A broken cog is logged and skipped."""
        self.log.debug("Loading cogs...")
        total_loaded = 0
        for dirpath, _dirnames, filenames in os.walk(self.cogs_dir):
            loaded = []
            for filename in sorted(filenames):
                if not filename.endswith("cog.py"):
                    continue
                rel_path = os.path.relpath(dirpath, self.cogs_dir)
                package = "cogs" if rel_path == "." else f"cogs.{rel_path.replace(os.sep, '.')}"
                cog_name = f"{package}.{filename[:-3]}"
                if cog_name in self.extensions:
                    continue
                try:
                    await self.load_extension(cog_name)
                except Exception:
                    self.log.error(f"Failed to load {cog_name}:\n{traceback.format_exc()}")
                    continue
                loaded.append(filename[:-3])
                total_loaded += 1
            if loaded:
                package_name = "Standalone Cogs" if dirpath == str(self.cogs_dir) else os.path.basename(dirpath)
                self.log.debug("Loaded:")
                self.log.debug(f"Package Name: {package_name}")
                self.log.debug(f"Extensions: {', '.join(loaded)}")
        self.log.info(f"Loaded total {total_loaded} cogs.")
