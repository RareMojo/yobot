"""The admin page's SQL: managing the history, the stats and the deleted-plays trash.

Times in the database are UTC text ('YYYY-MM-DD HH:MM:SS', from CURRENT_TIMESTAMP); the
functions here take aware datetimes and convert them.
"""
import asyncio
import csv
import io
import json
from contextlib import closing
from datetime import datetime, timezone
from typing import Iterable, Optional

from cogs.Music.music_stats import title_search
from utils.db import Database

TRASH_DAYS = 7          # deleted plays can be restored for this long
PLAYS_PAGE = 50
MAX_BULK = 5000         # plays one bulk delete may remove

SCHEMA = '''
CREATE TABLE IF NOT EXISTS trash_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    plays INTEGER NOT NULL,
    deleted_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS trash_rows (
    batch_id INTEGER NOT NULL REFERENCES trash_batches (id) ON DELETE CASCADE,
    row_id INTEGER NOT NULL,
    user_id INTEGER,
    row TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trash_rows_batch ON trash_rows (batch_id);
'''

# Tables the stats manager may reset by time range / export, with their timestamp column.
TABLES = {'music': 'music_actions', 'commands': 'command_usage'}


def db_time(when: datetime) -> str:
    """An aware datetime as the database stores times (UTC text)."""
    return when.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def _range(start: Optional[datetime], end: Optional[datetime], column: str = 'timestamp') -> tuple[str, list]:
    where, params = "", []
    if start is not None:
        where += f" AND {column} >= ?"
        params.append(db_time(start))
    if end is not None:
        where += f" AND {column} < ?"
        params.append(db_time(end))
    return where, params


class AdminData:
    def __init__(self, db: Database):
        self.db = db
        self.ensure_schema()

    def ensure_schema(self) -> None:
        self.db.executescript(SCHEMA)

    # ------------------------------------------------------------------ plays
    @staticmethod
    def _play_filter(guild_id: int, search: Optional[str], user_id: Optional[int],
                     start: Optional[datetime], end: Optional[datetime]) -> tuple[str, list]:
        where, params = "guild_id = ? AND action = 'request'", [guild_id]
        search_where, search_params = title_search(search)
        range_where, range_params = _range(start, end)
        where += search_where + range_where
        params += search_params + range_params
        if user_id is not None:
            where += " AND user_id = ?"
            params.append(user_id)
        return where, params

    async def plays(self, guild_id: int, search: Optional[str] = None, user_id: Optional[int] = None,
                    start: Optional[datetime] = None, end: Optional[datetime] = None,
                    before_id: Optional[int] = None, limit: int = PLAYS_PAGE) -> tuple[list[dict], int]:
        """Plays (song requests) matching the filters, newest first, and how many match in all."""
        where, params = self._play_filter(guild_id, search, user_id, start, end)
        total = (await self.db.afetchone(f"SELECT COUNT(*) FROM music_actions WHERE {where}", params))[0]
        page_where, page_params = where, list(params)
        if before_id is not None:
            page_where += " AND id < ?"
            page_params.append(before_id)
        rows = await self.db.afetchall(
            f"SELECT id, media_title, media_url, user_id, user_name, playback_speed, duration, timestamp, source "
            f"FROM music_actions WHERE {page_where} ORDER BY id DESC LIMIT ?", page_params + [limit])
        keys = ('id', 'title', 'url', 'user_id', 'user_name', 'speed', 'duration', 'timestamp', 'source')
        return [dict(zip(keys, row)) for row in rows], total

    def _delete_plays(self, guild_id: int, play_ids: Optional[list[int]], filters: Optional[dict],
                      expect: Optional[int], description: str) -> dict:
        """Moves plays, and the likes and skips recorded while each one played, to a new trash batch."""
        with closing(self.db._connect()) as conn, conn:
            if play_ids is not None:
                marks = ",".join("?" * len(play_ids))
                ids = [r[0] for r in conn.execute(
                    f"SELECT id FROM music_actions WHERE guild_id = ? AND action = 'request' AND id IN ({marks})",
                    [guild_id, *play_ids])]
            else:
                where, params = self._play_filter(guild_id, **filters)
                ids = [r[0] for r in conn.execute(f"SELECT id FROM music_actions WHERE {where}", params)]
            if expect is not None and len(ids) != expect:
                raise ValueError(f"{len(ids)} plays match now, not {expect}. Check the list again.")
            if not ids:
                return {'batch': None, 'plays': 0, 'rows': 0}
            if len(ids) > MAX_BULK:
                raise ValueError(f"That's {len(ids)} plays; delete at most {MAX_BULK} at a time.")
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS doomed_plays (id INTEGER PRIMARY KEY)")
            conn.execute("DELETE FROM doomed_plays")
            conn.executemany("INSERT INTO doomed_plays VALUES (?)", [(i,) for i in ids])
            # A play's likes and skips: same song, recorded after it and before the next play in the server.
            rows = conn.execute('''
                WITH plays AS (
                    SELECT id, media_url,
                           LEAD(id) OVER (ORDER BY id) AS next_id
                    FROM music_actions WHERE guild_id = ? AND action = 'request'
                )
                SELECT m.* FROM music_actions m WHERE m.id IN (SELECT id FROM doomed_plays)
                UNION
                SELECT a.* FROM music_actions a JOIN plays p ON p.id IN (SELECT id FROM doomed_plays)
                WHERE a.guild_id = ? AND a.action IN ('like', 'skip') AND a.media_url = p.media_url
                  AND a.id > p.id AND (p.next_id IS NULL OR a.id < p.next_id)
            ''', (guild_id, guild_id))
            columns = [d[0] for d in rows.description]
            found = [dict(zip(columns, r)) for r in rows.fetchall()]
            batch = conn.execute("INSERT INTO trash_batches (guild_id, description, plays) VALUES (?, ?, ?)",
                                 (guild_id, description, len(ids))).lastrowid
            conn.executemany("INSERT INTO trash_rows (batch_id, row_id, user_id, row) VALUES (?, ?, ?, ?)",
                             [(batch, r['id'], r['user_id'], json.dumps(r)) for r in found])
            conn.executemany("DELETE FROM music_actions WHERE id = ?", [(r['id'],) for r in found])
            conn.execute("DROP TABLE doomed_plays")
            return {'batch': batch, 'plays': len(ids), 'rows': len(found)}

    async def delete_plays(self, guild_id: int, play_ids: list[int], description: str) -> dict:
        return await self._athread(self._delete_plays, guild_id, play_ids, None, None, description)

    async def delete_matching(self, guild_id: int, filters: dict, expect: int, description: str) -> dict:
        return await self._athread(self._delete_plays, guild_id, None, filters, expect, description)

    # ------------------------------------------------------------------ trash
    async def purge_trash(self) -> None:
        await self.db.aexecute(f"DELETE FROM trash_rows WHERE batch_id IN (SELECT id FROM trash_batches "
                               f"WHERE deleted_at < datetime('now', '-{TRASH_DAYS} days'))")
        await self.db.aexecute(f"DELETE FROM trash_batches WHERE deleted_at < datetime('now', '-{TRASH_DAYS} days')")

    async def trash(self, guild_id: int) -> list[dict]:
        await self.purge_trash()
        rows = await self.db.afetchall(
            "SELECT b.id, b.description, b.plays, b.deleted_at, COUNT(r.row_id) FROM trash_batches b "
            "LEFT JOIN trash_rows r ON r.batch_id = b.id WHERE b.guild_id = ? GROUP BY b.id ORDER BY b.id DESC",
            (guild_id,))
        return [{'id': r[0], 'description': r[1], 'plays': r[2], 'deleted_at': r[3], 'rows': r[4]} for r in rows]

    def _restore(self, guild_id: int, batch_id: int) -> Optional[int]:
        with closing(self.db._connect()) as conn, conn:
            if conn.execute("SELECT 1 FROM trash_batches WHERE id = ? AND guild_id = ?",
                            (batch_id, guild_id)).fetchone() is None:
                return None
            columns = {r[1] for r in conn.execute("PRAGMA table_info(music_actions)")}
            restored = 0
            for (row,) in conn.execute("SELECT row FROM trash_rows WHERE batch_id = ?", (batch_id,)).fetchall():
                data = {k: v for k, v in json.loads(row).items() if k in columns}
                names = ", ".join(data)
                cur = conn.execute(f"INSERT OR IGNORE INTO music_actions ({names}) VALUES "
                                   f"({', '.join('?' * len(data))})", list(data.values()))
                restored += cur.rowcount
            conn.execute("DELETE FROM trash_rows WHERE batch_id = ?", (batch_id,))
            conn.execute("DELETE FROM trash_batches WHERE id = ?", (batch_id,))
            return restored

    async def restore(self, guild_id: int, batch_id: int) -> Optional[int]:
        """Puts a trash batch back (with the rows' original ids). Returns the rows restored, None if no batch."""
        return await self._athread(self._restore, guild_id, batch_id)

    # ------------------------------------------------------------------ stats
    async def people(self, guild_id: int) -> list[dict]:
        """Everyone with music or command records in the server, most records first."""
        rows = await self.db.afetchall('''
            SELECT user_id, MAX(user_name), SUM(music), SUM(commands) FROM (
                SELECT user_id, user_name, 1 AS music, 0 AS commands FROM music_actions WHERE guild_id = ?
                UNION ALL
                SELECT user_id, user_name, 0, 1 FROM command_usage WHERE guild_id = ?
            ) GROUP BY user_id ORDER BY SUM(music) + SUM(commands) DESC
        ''', (guild_id, guild_id))
        return [{'user_id': r[0], 'user_name': r[1], 'music': r[2], 'commands': r[3]} for r in rows]

    def _erase_person(self, guild_id: int, user_id: int) -> dict:
        with closing(self.db._connect()) as conn, conn:
            music = conn.execute("DELETE FROM music_actions WHERE guild_id = ? AND user_id = ?",
                                 (guild_id, user_id)).rowcount
            commands = conn.execute("DELETE FROM command_usage WHERE guild_id = ? AND user_id = ?",
                                    (guild_id, user_id)).rowcount
            # Their rows in the trash go too, so a restore can't bring them back.
            conn.execute("DELETE FROM trash_rows WHERE user_id = ? AND batch_id IN "
                         "(SELECT id FROM trash_batches WHERE guild_id = ?)", (user_id, guild_id))
            conn.execute("DELETE FROM trash_batches WHERE guild_id = ? AND id NOT IN "
                         "(SELECT DISTINCT batch_id FROM trash_rows)", (guild_id,))
            return {'music': music, 'commands': commands}

    async def erase_person(self, guild_id: int, user_id: int) -> dict:
        """Deletes all of a person's music and command records in the server, for good."""
        return await self._athread(self._erase_person, guild_id, user_id)

    async def commands(self, guild_id: int) -> list[dict]:
        rows = await self.db.afetchall(
            "SELECT command_name, COUNT(*) FROM command_usage WHERE guild_id = ? "
            "GROUP BY command_name ORDER BY COUNT(*) DESC, command_name", (guild_id,))
        return [{'name': r[0], 'count': r[1]} for r in rows]

    async def reset_commands(self, guild_id: int, name: Optional[str] = None) -> int:
        """Deletes the server's command counts: all, or one command's. Returns rows deleted."""
        if name is None:
            return await self.db.aexecute_rowcount("DELETE FROM command_usage WHERE guild_id = ?", (guild_id,))
        return await self.db.aexecute_rowcount(
            "DELETE FROM command_usage WHERE guild_id = ? AND command_name = ?", (guild_id, name))

    async def count_range(self, guild_id: int, tables: Iterable[str], start: Optional[datetime],
                          end: Optional[datetime]) -> dict:
        where, params = _range(start, end)
        return {t: (await self.db.afetchone(f"SELECT COUNT(*) FROM {TABLES[t]} WHERE guild_id = ?{where}",
                                            [guild_id] + params))[0] for t in tables}

    async def delete_range(self, guild_id: int, tables: Iterable[str], start: Optional[datetime],
                           end: Optional[datetime]) -> dict:
        """Deletes the server's records in [start, end) from the given tables, for good."""
        where, params = _range(start, end)
        return {t: await self.db.aexecute_rowcount(f"DELETE FROM {TABLES[t]} WHERE guild_id = ?{where}",
                                                   [guild_id] + params) for t in tables}

    def _csv(self, guild_id: int, table: str) -> str:
        with closing(self.db._connect()) as conn:
            cur = conn.execute(f"SELECT * FROM {TABLES[table]} WHERE guild_id = ? ORDER BY id", (guild_id,))
            out = io.StringIO()
            writer = csv.writer(out)
            writer.writerow([d[0] for d in cur.description])
            writer.writerows([safe_cell(v) for v in row] for row in cur)
            return out.getvalue()

    async def export_csv(self, guild_id: int, table: str) -> str:
        return await self._athread(self._csv, guild_id, table)

    @staticmethod
    async def _athread(fn, *args):
        return await asyncio.to_thread(fn, *args)


def safe_cell(value):
    """A CSV cell that spreadsheets show as text: song titles and names starting with = + - @
    (or a tab/return) would otherwise run as formulas in Excel and the like."""
    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', chr(9), chr(13)):
        return "'" + value
    return value


def ensure_all_schemas(db: Database) -> None:
    """Re-creates every table and column the bot expects, e.g. after restoring an older backup."""
    from cogs.Core.core_cog import SCHEMA as CORE_SCHEMA
    from cogs.Music.music_stats import MusicStats
    from cogs.Quotes.quotes_cog import SCHEMA as QUOTES_SCHEMA
    db.executescript(CORE_SCHEMA)
    db.executescript(QUOTES_SCHEMA)
    MusicStats(db)
    AdminData(db)

