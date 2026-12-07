"""The admin page's audit log: who did what, and what was refused.

It lives in its own database (data/admin_audit.db), apart from the stats database, so
restoring a stats backup or erasing someone's stats never touches it. Only the owner reads it.
"""
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from utils.db import Database

KEEP_DAYS = 365
PAGE = 50

SCHEMA = '''
CREATE TABLE IF NOT EXISTS admin_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at DATETIME DEFAULT CURRENT_TIMESTAMP,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    guild_id INTEGER,
    guild_name TEXT,
    denied INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_admin_audit_action ON admin_audit (action, denied, id);
'''


class AuditLog:
    def __init__(self, path: Path):
        self.db = Database(path)
        self.db.executescript(SCHEMA)
        self.strangers_seen: dict[int, float] = {}  # user id -> when their last refused visit was recorded

    async def record(self, user, action: str, details: str = "", guild=None, denied: bool = False) -> None:
        """Stores one entry. `user` has .id and .name (the logged-in web user)."""
        await self.db.aexecute(
            "INSERT INTO admin_audit (user_id, user_name, action, details, guild_id, guild_name, denied) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user.id, user.name, action, details[:2000], getattr(guild, "id", None), getattr(guild, "name", None),
             int(denied)))
        await self.db.aexecute(f"DELETE FROM admin_audit WHERE at < datetime('now', '-{KEEP_DAYS} days')")

    async def entries(self, before_id: Optional[int] = None, denied_only: bool = False,
                      limit: int = PAGE) -> list[dict]:
        """Newest first. Times are UTC."""
        where, params = "1 = 1", []
        if before_id is not None:
            where += " AND id < ?"
            params.append(before_id)
        if denied_only:
            where += " AND denied = 1"
        rows = await self.db.afetchall(
            f"SELECT id, at, user_id, user_name, action, details, guild_id, guild_name, denied "
            f"FROM admin_audit WHERE {where} ORDER BY id DESC LIMIT ?", params + [limit])
        keys = ("id", "at", "user_id", "user_name", "action", "details", "guild_id", "guild_name", "denied")
        return [dict(zip(keys, row)) for row in rows]

    async def last(self, action: str) -> Optional[datetime]:
        """When `action` last went through (not a refused attempt), in UTC."""
        row = await self.db.afetchone(
            "SELECT at FROM admin_audit WHERE action = ? AND denied = 0 ORDER BY id DESC LIMIT 1", (action,))
        return datetime.fromisoformat(row[0]).replace(tzinfo=timezone.utc) if row else None
