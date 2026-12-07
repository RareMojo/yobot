"""Backups of the stats database: consistent copies, rotation, and uploads with rclone.

The copies are taken with SQLite's online backup API, which is safe while the bot
keeps writing (the database is in WAL mode); copying the raw file could catch it
half-written or miss what is still in the -wal file.
"""
import asyncio
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

PREFIX = 'server_stats-'
NAME_RE = re.compile(r'^server_stats-\d{8}-\d{6}Z\.db\Z')  # \Z: no trailing newline
# backup_remote: a remote configured in rclone.conf, then a folder ("gdrive:YoBot/backups").
# No inline backends (":sftp,host=...:"), options ("--...") or "..", so the setting can only
# point at storage the machine's owner set up with `rclone config`.
REMOTE_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_. -]*:[A-Za-z0-9_ ./-]*\Z')


def valid_remote(remote: str) -> bool:
    """Whether `remote` is empty or a plain `name:path` (see REMOTE_RE)."""
    return not remote or (REMOTE_RE.match(remote) is not None and '..' not in remote and len(remote) <= 200)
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


async def run_rclone(rclone: str, *args: str, timeout: float = RCLONE_TIMEOUT) -> str:
    """Runs rclone with `args` and returns what it printed; raises BackupError with the end
    of its output if it fails."""
    proc = await asyncio.create_subprocess_exec(
        rclone, *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise BackupError(f"rclone {args[0]} took longer than {timeout:.0f} s.")
    if proc.returncode != 0:
        tail = (err or out).decode(errors='replace').strip().splitlines()[-3:]
        raise BackupError(f"rclone {args[0]} failed ({proc.returncode}): {' | '.join(tail)}")
    return out.decode(errors='replace')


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


async def list_remote(rclone: str, remote: str) -> list[dict]:
    """The backups on the remote: [{name, size, time (ISO, UTC)}], oldest first."""
    out = await run_rclone(rclone, 'lsjson', remote.rstrip('/'), '--files-only', '--include', f'{PREFIX}*Z.db',
                           timeout=60)
    try:
        entries = json.loads(out or '[]')
    except ValueError:
        raise BackupError("rclone lsjson printed something unexpected.")
    found = [{'name': e['Name'], 'size': e.get('Size', 0),
              'time': backup_time(Path(e['Name'])).isoformat().replace('+00:00', 'Z')}
             for e in entries if NAME_RE.match(e.get('Name', ''))]
    return sorted(found, key=lambda e: e['name'])


async def fetch_remote(rclone: str, remote: str, name: str, dest: Path) -> Path:
    """Downloads backup `name` from the remote to `dest`."""
    if not NAME_RE.match(name):
        raise BackupError("That isn't a backup name.")
    await run_rclone(rclone, 'copyto', f"{remote.rstrip('/')}/{name}", str(dest))
    return dest


async def delete_remote(rclone: str, remote: str, name: str) -> None:
    if not NAME_RE.match(name):
        raise BackupError("That isn't a backup name.")
    await run_rclone(rclone, 'deletefile', f"{remote.rstrip('/')}/{name}", timeout=60)


def check_backup(path: Path) -> dict:
    """Opens a backup read-only, checks it, and counts its rows: {table: count}. Blocking."""
    try:
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as conn:
            result = conn.execute('PRAGMA integrity_check;').fetchone()[0]
            if result != 'ok':
                raise BackupError(f"The backup failed its integrity check: {result}")
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
            if 'music_actions' not in tables:
                raise BackupError("That file isn't a YoBot stats database.")
            return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    except sqlite3.Error as e:
        raise BackupError(f"Couldn't read the backup: {e}") from e


def restore_backup(source: Path, db_path: Path) -> None:
    """Replaces the live database's contents with `source`, using SQLite's backup API, so the
    bot can keep running (its other connections see the restored data). Blocking."""
    try:
        with closing(sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)) as src,                 closing(sqlite3.connect(db_path, timeout=30)) as dst:
            src.backup(dst)
            dst.execute('PRAGMA journal_mode=WAL;')
    except sqlite3.Error as e:
        raise BackupError(f"Couldn't restore the backup: {e}") from e
