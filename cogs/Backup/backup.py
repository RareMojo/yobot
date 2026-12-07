"""Backups of the stats database: consistent copies, rotation, and uploads with rclone.

The copies are taken with SQLite's online backup API, which is safe while the bot
keeps writing (the database is in WAL mode); copying the raw file could catch it
half-written or miss what is still in the -wal file.
"""
import asyncio
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

PREFIX = 'server_stats-'
NAME_RE = re.compile(r'^server_stats-\d{8}-\d{6}Z\.db$')
RCLONE_TIMEOUT = 600  # seconds for one rclone run (it retries by itself when Google rate-limits it)


class BackupError(Exception):
    pass


def backup_name(when: datetime) -> str:
    """server_stats-YYYYMMDD-HHMMSSZ.db (UTC), so names sort by time."""
    return f"{PREFIX}{when.astimezone(timezone.utc):%Y%m%d-%H%M%S}Z.db"


def list_backups(backup_dir: Path) -> list[Path]:
    """The backups in `backup_dir`, oldest first."""
    if not backup_dir.is_dir():
        return []
    return sorted(p for p in backup_dir.iterdir() if p.is_file() and NAME_RE.match(p.name))


def backup_time(path: Path) -> datetime:
    return datetime.strptime(path.name[len(PREFIX):-len('Z.db')], '%Y%m%d-%H%M%S').replace(tzinfo=timezone.utc)


def make_backup(db_path: Path, backup_dir: Path, when: Optional[datetime] = None) -> Path:
    """Copies the database into `backup_dir` and checks the copy. Returns the new file.

    Blocking: run it in a worker thread.
    """
    if not db_path.is_file():
        raise BackupError(f"{db_path} doesn't exist.")
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / backup_name(when or datetime.now(timezone.utc))
    partial = target.with_name(target.name + '.partial')
    partial.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(db_path, timeout=30)) as src, closing(sqlite3.connect(partial)) as dst:
            src.backup(dst)
            dst.execute('PRAGMA journal_mode=DELETE;')  # a single self-contained file
            result = dst.execute('PRAGMA integrity_check;').fetchone()[0]
        if result != 'ok':
            raise BackupError(f"The copy failed its integrity check: {result}")
        partial.replace(target)
    except sqlite3.Error as e:
        raise BackupError(f"Couldn't copy the database: {e}") from e
    finally:
        partial.unlink(missing_ok=True)
    return target


def prune_backups(backup_dir: Path, keep: int) -> list[Path]:
    """Deletes all but the newest `keep` backups (at least one is always kept). Returns the deleted files."""
    backups = list_backups(backup_dir)
    old = backups[:-max(1, keep)]
    for path in old:
        path.unlink(missing_ok=True)
    return old


async def run_rclone(rclone: str, *args: str, timeout: float = RCLONE_TIMEOUT) -> None:
    """Runs rclone with `args`; raises BackupError with the end of its output if it fails."""
    proc = await asyncio.create_subprocess_exec(
        rclone, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise BackupError(f"rclone {args[0]} took longer than {timeout:.0f} s.")
    if proc.returncode != 0:
        tail = out.decode(errors='replace').strip().splitlines()[-3:]
        raise BackupError(f"rclone {args[0]} failed ({proc.returncode}): {' | '.join(tail)}")


async def upload(rclone: str, path: Path, remote: str) -> str:
    """Copies `path` to the rclone `remote` (e.g. gdrive:YoBot/backups). Returns where it went."""
    dest = f"{remote.rstrip('/')}/{path.name}"
    await run_rclone(rclone, 'copyto', str(path), dest)
    return dest


async def prune_remote(rclone: str, remote: str, keep_days: int) -> None:
    """Deletes backups older than `keep_days` from the remote (by modification time, which
    rclone copies from the local file, so it is when the backup was made)."""
    await run_rclone(rclone, 'delete', remote.rstrip('/'), '--min-age', f'{max(1, keep_days)}d',
                     '--include', f'{PREFIX}*Z.db')
