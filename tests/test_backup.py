"""Stats database backups: consistent copies while the bot writes, rotation, rclone uploads."""
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cogs.Backup import backup as backup_mod
from cogs.Backup import backup_cog as cog_mod
from cogs.Backup.backup import (BackupError, backup_name, backup_time, list_backups, make_backup,
                                prune_backups, prune_remote, run_rclone, upload)
from cogs.Backup.backup_cog import FIRST_DELAY, BackupCog
from utils.db import Database

T0 = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)


def rows(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute('SELECT n FROM t ORDER BY n').fetchall()


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / 'server_stats.db')
    database.executescript('CREATE TABLE t (n INTEGER);')
    for n in range(3):
        database.execute('INSERT INTO t VALUES (?)', (n,))
    return database


def test_backup_includes_what_is_still_in_the_wal_file(db, tmp_path):
    # Keep a reader open so nothing gets checkpointed into the main file.
    with closing(sqlite3.connect(db.path)) as reader:
        reader.execute('BEGIN')
        reader.execute('SELECT * FROM t').fetchall()
        db.execute('INSERT INTO t VALUES (99)')
        assert (tmp_path / 'server_stats.db-wal').stat().st_size > 0
        path = make_backup(db.path, tmp_path / 'backups', T0)
    assert path.name == 'server_stats-20261207-120000Z.db'
    assert rows(path) == [(0,), (1,), (2,), (99,)]
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'  # one self-contained file
    assert [p.name for p in (tmp_path / 'backups').iterdir()] == [path.name]  # no .partial left


def test_missing_database_is_an_error(tmp_path):
    with pytest.raises(BackupError):
        make_backup(tmp_path / 'nope.db', tmp_path / 'backups')
    assert not list_backups(tmp_path / 'backups')


def test_names_sort_by_time_and_parse_back():
    later = T0 + timedelta(hours=6, seconds=5)
    assert backup_name(T0) < backup_name(later)
    assert backup_time(backup_mod.Path(backup_name(later))) == later


def test_rotation_keeps_the_newest(db, tmp_path):
    backups = tmp_path / 'backups'
    for h in range(5):
        make_backup(db.path, backups, T0 + timedelta(hours=h))
    (backups / 'notes.txt').write_text('not a backup')
    deleted = prune_backups(backups, 2)
    assert len(deleted) == 3
    assert [backup_time(p).hour for p in list_backups(backups)] == [15, 16]
    assert (backups / 'notes.txt').exists()
    prune_backups(backups, 0)  # always keeps one
    assert len(list_backups(backups)) == 1


async def test_rclone_commands(monkeypatch, tmp_path):
    calls = []

    async def fake(rclone, *args, **kw):
        calls.append((rclone, *args))
    monkeypatch.setattr(backup_mod, 'run_rclone', fake)
    dest = await upload('rclone', tmp_path / 'server_stats-20261207-120000Z.db', 'gdrive:YoBot/backups/')
    await prune_remote('rclone', 'gdrive:YoBot/backups', 30)
    assert dest == 'gdrive:YoBot/backups/server_stats-20261207-120000Z.db'
    assert calls == [
        ('rclone', 'copyto', str(tmp_path / 'server_stats-20261207-120000Z.db'), dest),
        ('rclone', 'delete', 'gdrive:YoBot/backups', '--min-age', '30d', '--include', 'server_stats-*Z.db'),
    ]


async def test_run_rclone_reports_failures():
    await run_rclone(sys.executable, '-c', 'pass')
    with pytest.raises(BackupError, match='failed .3.: boom'):
        await run_rclone(sys.executable, '-c', 'import sys; print("boom"); sys.exit(3)')
    with pytest.raises(BackupError, match='longer than'):
        await run_rclone(sys.executable, '-c', 'import time; time.sleep(5)', timeout=0.5)


@pytest.fixture
def cog(bot, db):
    bot.config.update(owner_id=7, backup_keep=3, backup_remote='', backup_interval_hours=6)
    return BackupCog(bot)


async def test_run_backup_locally(cog, tmp_path):
    message = await cog.run_backup()
    assert message.startswith('Stats backed up to server_stats-') and 'uploaded' not in message
    assert len(list_backups(tmp_path / 'backups')) == 1


async def test_run_backup_uploads_and_prunes_the_remote(cog, monkeypatch):
    cog.bot.config['backup_remote'] = 'gdrive:YoBot/backups'
    monkeypatch.setattr(cog_mod.shutil, 'which', lambda name: '/usr/bin/rclone')
    up = AsyncMock(return_value='gdrive:YoBot/backups/x.db')
    prune = AsyncMock()
    monkeypatch.setattr(cog_mod, 'upload', up)
    monkeypatch.setattr(cog_mod, 'prune_remote', prune)
    message = await cog.run_backup()
    assert 'uploaded to gdrive:YoBot/backups/x.db' in message
    assert up.await_args.args[0] == '/usr/bin/rclone' and up.await_args.args[2] == 'gdrive:YoBot/backups'
    prune.assert_awaited_once_with('/usr/bin/rclone', 'gdrive:YoBot/backups', 30)


async def test_upload_problems_keep_the_local_copy(cog, monkeypatch, tmp_path):
    cog.bot.config['backup_remote'] = 'gdrive:YoBot/backups'
    monkeypatch.setattr(cog_mod.shutil, 'which', lambda name: None)
    assert "rclone isn't installed" in await cog.run_backup()
    monkeypatch.setattr(cog_mod.shutil, 'which', lambda name: '/usr/bin/rclone')
    monkeypatch.setattr(cog_mod, 'upload', AsyncMock(side_effect=BackupError('rclone copyto failed (1): no token')))
    assert 'upload failed: rclone copyto failed (1): no token' in await cog.run_backup()
    assert list_backups(tmp_path / 'backups')  # the local copy stays either way


async def test_failed_backup_is_reported_not_raised(cog):
    cog.db_path = cog.db_path.with_name('missing.db')
    assert (await cog.run_backup()).startswith('Stats backup failed:')


def test_schedule_follows_the_newest_backup(cog, db, tmp_path):
    assert cog._next_delay() == FIRST_DELAY  # none yet: soon after startup
    make_backup(db.path, tmp_path / 'backups', datetime.now(timezone.utc) - timedelta(hours=1))
    assert 5 * 3600 - 60 < cog._next_delay() <= 5 * 3600
    for p in list_backups(tmp_path / 'backups'):
        p.unlink()
    make_backup(db.path, tmp_path / 'backups', datetime.now(timezone.utc) - timedelta(hours=7))
    assert cog._next_delay() == FIRST_DELAY  # overdue


def test_a_manual_backup_postpones_the_scheduled_one(cog, db, tmp_path):
    assert cog._due()  # none yet
    make_backup(db.path, tmp_path / 'backups', datetime.now(timezone.utc) - timedelta(minutes=1))  # /backup
    assert not cog._due()
    make_backup(db.path, tmp_path / 'backups', datetime.now(timezone.utc) - timedelta(hours=6))
    for p in list_backups(tmp_path / 'backups')[1:]:
        p.unlink()  # only the 6-hour-old one left
    assert cog._due()


async def test_cog_starts_and_stops_its_task(cog):
    await cog.cog_load()
    assert cog.task is not None
    await cog.cog_unload()
    assert cog.task is None
    cog.bot.config['backup_enabled'] = False
    await cog.cog_load()
    assert cog.task is None


async def test_backup_command_is_owner_only(cog, tmp_path):
    ctx = SimpleNamespace(author=SimpleNamespace(id=8), interaction=None, send=AsyncMock())
    await BackupCog.backup_now.callback(cog, ctx)
    assert 'Only the bot' in ctx.send.await_args.args[0]
    assert not list_backups(tmp_path / 'backups')
    ctx.author.id = 7
    await BackupCog.backup_now.callback(cog, ctx)
    assert ctx.send.await_args.args[0].startswith('Stats backed up')
    assert len(list_backups(tmp_path / 'backups')) == 1
