"""Small SQLite helper shared by the cogs.

Every call opens its own short-lived connection, which is cheap for SQLite and
safe across threads. The async variants run the query in a worker thread so a
slow disk never stalls the event loop (and with it, audio timing).
"""
import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        with closing(self._connect()) as conn:
            # WAL lets readers (stats) and writers (song requests) work side by side.
            conn.execute('PRAGMA journal_mode=WAL;')

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute('PRAGMA foreign_keys = ON;')
        return conn

    # --- synchronous API (setup code, worker threads) -------------------------
    def executescript(self, script: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executescript(script)

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Runs a write and commits it. Returns the new row id (for INSERTs)."""
        with closing(self._connect()) as conn, conn:
            return conn.execute(sql, params).lastrowid

    def execute_rowcount(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Runs a write and commits it. Returns the number of rows changed."""
        with closing(self._connect()) as conn, conn:
            return conn.execute(sql, params).rowcount

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list:
        with closing(self._connect()) as conn:
            return conn.execute(sql, params).fetchall()

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[tuple]:
        with closing(self._connect()) as conn:
            return conn.execute(sql, params).fetchone()

    # --- async API (cogs) ------------------------------------------------------
    async def aexecute(self, sql: str, params: Sequence[Any] = ()) -> int:
        return await asyncio.to_thread(self.execute, sql, params)

    async def aexecute_rowcount(self, sql: str, params: Sequence[Any] = ()) -> int:
        return await asyncio.to_thread(self.execute_rowcount, sql, params)

    async def afetchall(self, sql: str, params: Sequence[Any] = ()) -> list:
        return await asyncio.to_thread(self.fetchall, sql, params)

    async def afetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[tuple]:
        return await asyncio.to_thread(self.fetchone, sql, params)


TIMEFRAME_FILTERS = {
    'all': '',
    'today': " AND DATE(timestamp) = DATE('now')",
    'week': " AND timestamp >= DATE('now', '-7 days')",
    'month': " AND timestamp >= DATE('now', '-30 days')",
    'year': " AND timestamp >= DATE('now', '-365 days')",
}


def timeframe_filter(timeframe: str) -> str:
    """SQL fragment limiting `timestamp` to a stats timeframe (all/today/week/month)."""
    return TIMEFRAME_FILTERS[timeframe]
