import asyncio
import shutil
import time
from datetime import datetime, timedelta, timezone

from discord.ext import commands

from cogs.Backup.backup import (BackupError, backup_time, list_backups, make_backup, prune_backups,
                                prune_remote, upload, valid_remote)
from utils.logger import log_error, log_info, log_warning

FIRST_DELAY = 120  # seconds after startup before a due backup runs, so startup stays quick


class BackupCog(commands.Cog, name="BackupCog", description="Backs up the stats database."):
    """Copies data/server_stats.db into data/backups every `backup_interval_hours`, keeps the
    newest `backup_keep`, and uploads each copy to `backup_remote` (an rclone remote such as
    gdrive:YoBot/backups) when it is set, deleting copies there older than `backup_remote_keep_days`.
    """

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db_path = bot.data_dir / "server_stats.db"
        self.backup_dir = bot.data_dir / "backups"
        self.task = None
        self.lock = asyncio.Lock()
        self.next_run: datetime | None = None  # when the scheduled backup runs next (UTC)
        self.last_result: tuple[datetime, bool, str] | None = None  # (when, ok, message) of the last run

    @property
    def remote(self) -> str:
        return (self.bot.config.get("backup_remote") or "").strip()

    @staticmethod
    def rclone() -> str | None:
        return shutil.which("rclone")

    @property
    def interval(self) -> float:
        return max(1.0, float(self.bot.config.get("backup_interval_hours", 6))) * 3600

    async def cog_load(self):
        self.reschedule()

    async def cog_unload(self):
        if self.task is not None:
            self.task.cancel()
            self.task = None
        self.next_run = None

    def reschedule(self) -> None:
        """(Re)starts the schedule from the config, e.g. after the interval or backup_enabled changed."""
        if self.task is not None:
            self.task.cancel()
            self.task = None
        self.next_run = None
        if self.bot.config.get("backup_enabled", True):
            self.task = asyncio.create_task(self._schedule())

    def _age(self) -> float | None:
        """Seconds since the newest backup (None when there is none)."""
        backups = list_backups(self.backup_dir)
        if not backups:
            return None
        return (datetime.now(timezone.utc) - backup_time(backups[-1])).total_seconds()

    def _next_delay(self) -> float:
        """Seconds until the next backup: the interval after the newest one, at least FIRST_DELAY."""
        age = self._age()
        return FIRST_DELAY if age is None else max(FIRST_DELAY, self.interval - age)

    def _due(self) -> bool:
        age = self._age()
        return age is None or age >= self.interval - FIRST_DELAY

    async def _schedule(self):
        while True:
            delay = self._next_delay()
            self.next_run = datetime.now(timezone.utc) + timedelta(seconds=delay)
            await asyncio.sleep(delay)
            # A /backup in the meantime counts: then the next one waits a full interval after it.
            if self._due():
                await self.run_backup()

    async def run_backup(self) -> str:
        """Makes a backup (and uploads it if a remote is set). Never raises; returns what happened."""
        message = await self._run_backup()
        ok = message.startswith("Stats backed up") and "failed" not in message and "not uploaded" not in message
        self.last_result = (datetime.now(timezone.utc), ok, message)
        return message

    async def _run_backup(self) -> str:
        async with self.lock:
            started = time.monotonic()
            try:
                path = await asyncio.to_thread(make_backup, self.db_path, self.backup_dir)
                await asyncio.to_thread(prune_backups, self.backup_dir, int(self.bot.config.get("backup_keep", 28)))
            except Exception as e:
                log_error(self.bot, f"Stats backup failed: {e}")
                return f"Stats backup failed: {e}"
            message = f"Stats backed up to {path.name} ({path.stat().st_size / 1024:.0f} KB)"
            remote = self.remote
            if remote and not valid_remote(remote):
                log_warning(self.bot, f"{message}; not uploaded: backup_remote isn't a plain rclone remote (name:path).")
                return f"{message}; not uploaded: backup_remote isn't a plain rclone remote (name:path)."
            if remote:
                rclone = shutil.which("rclone")
                if rclone is None:
                    log_warning(self.bot, f"{message}; not uploaded: rclone isn't installed.")
                    return f"{message}; not uploaded: rclone isn't installed."
                try:
                    dest = await upload(rclone, path, remote)
                    message += f" and uploaded to {dest}"
                    await prune_remote(rclone, remote, int(self.bot.config.get("backup_remote_keep_days", 30)))
                except BackupError as e:
                    log_error(self.bot, f"{message}; upload failed: {e}")
                    return f"{message}; upload failed: {e}"
            message += f" in {time.monotonic() - started:.1f} s."
            log_info(self.bot, message)
            return message

    @commands.hybrid_command(name="backup", help="Owner only: back up the stats database now.")
    async def backup_now(self, ctx: commands.Context):
        if ctx.author.id != self.bot.config.get("owner_id"):
            await ctx.send("Only the bot's owner can do that.", ephemeral=True)
            return
        if ctx.interaction is not None:
            await ctx.defer(ephemeral=True)  # an upload can take longer than Discord's 3 s
        await ctx.send(await self.run_backup(), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(BackupCog(bot))
