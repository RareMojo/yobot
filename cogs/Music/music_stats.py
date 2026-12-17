"""All music SQL in one place: song requests, likes and skips, and the stats queries."""
from typing import Optional

from utils.db import Database, timeframe_filter

MAX_SEARCH_WORDS = 8  # history search: words beyond this are ignored

SCHEMA = '''
CREATE TABLE IF NOT EXISTS music_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    media_title TEXT NOT NULL,
    media_url TEXT NOT NULL,
    genre TEXT DEFAULT Unknown,
    playback_speed REAL,
    duration REAL,
    action TEXT NOT NULL,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_music_actions_guild_action ON music_actions (guild_id, action);
CREATE INDEX IF NOT EXISTS idx_music_actions_guild_action_timestamp ON music_actions (guild_id, action, timestamp);
CREATE INDEX IF NOT EXISTS idx_music_actions_guild_user ON music_actions (guild_id, user_id);
'''

GROUPS = {
    'song': ("SELECT media_title, media_url, COUNT(*) AS count", "GROUP BY media_title, media_url"),
    'hour': ("SELECT strftime('%H', timestamp) AS hour, COUNT(*) AS count", "GROUP BY hour"),
    'day': ("SELECT strftime('%w', timestamp) AS day_of_week, COUNT(*) AS count", "GROUP BY day_of_week"),
}


def title_search(search: Optional[str]) -> tuple[str, list]:
    """SQL (" AND ...") keeping titles that contain every word of `search`, in any order (case-insensitive)."""
    where, params = "", []
    for word in (search or "").split()[:MAX_SEARCH_WORDS]:
        escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where += " AND media_title LIKE ? ESCAPE '\\'"
        params.append(f"%{escaped}%")
    return where, params


class MusicStats:
    def __init__(self, db: Database):
        self.db = db
        self.ensure_schema()

    def ensure_schema(self) -> None:
        """Creates the table, and adds columns newer than the database (also after a restore)."""
        self.db.executescript(SCHEMA)
        # Added after the table existed: where a song was played ('discord', or 'web' for the
        # browser player). Older databases get the column, with their rows counted as Discord plays.
        columns = {row[1] for row in self.db.fetchall("PRAGMA table_info(music_actions)")}
        if 'source' not in columns:
            self.db.execute("ALTER TABLE music_actions ADD COLUMN source TEXT NOT NULL DEFAULT 'discord'")

    async def record(self, guild_id: int, user, info: dict, playback_speed: float, action: str,
                     source: str = 'discord') -> int:
        """Stores a request/like/skip of the song described by a yt-dlp info dict. Returns its id."""
        return await self.db.aexecute('''
            INSERT INTO music_actions (
                guild_id, user_id, user_name, media_title, media_url,
                genre, playback_speed, duration, action, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            guild_id,
            user.id if user else None,
            user.display_name if user else 'Unknown',
            info.get('title'),
            info.get('webpage_url'),
            info.get('genre') or 'Unknown',
            playback_speed,
            info.get('duration'),
            action,
            source,
        ))

    async def most_recent_request(self, guild_id: int) -> Optional[tuple]:
        """(media_title, media_url, playback_speed, user_name) of the guild's last request."""
        return await self.db.afetchone('''
            SELECT media_title, media_url, playback_speed, user_name
            FROM music_actions
            WHERE action = 'request' AND guild_id = ?
            ORDER BY timestamp DESC, id DESC
            LIMIT 1
        ''', (guild_id,))

    async def top(self, guild_id: int, action: str, timeframe: str, group: str,
                  user_id: Optional[int] = None, limit: int = 5) -> list:
        """Top rows for an action grouped by song/hour/day, most frequent first."""
        select_clause, group_clause = GROUPS[group]
        query = f"{select_clause} FROM music_actions WHERE action = ? AND guild_id = ?"
        params = [action, guild_id]
        query += timeframe_filter(timeframe)
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        query += f" {group_clause} ORDER BY count DESC LIMIT ?"
        params.append(limit)
        return await self.db.afetchall(query, params)

    async def total_listening_time(self, guild_id: int, timeframe: str,
                                   user_id: Optional[int] = None) -> Optional[float]:
        """Seconds of requested music as heard (duration / speed), or None if there is none."""
        query = ("SELECT SUM(duration / COALESCE(NULLIF(playback_speed, 0), 1)) FROM music_actions "
                 "WHERE action = 'request' AND guild_id = ?")
        params = [guild_id]
        query += timeframe_filter(timeframe)
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        row = await self.db.afetchone(query, params)
        return row[0] if row and row[0] else None

    # ------------------------------------------------- history and web stats
    @staticmethod
    def _filters(guild_id: int, timeframe: str, user_id: Optional[int]) -> tuple[str, list]:
        where = "guild_id = ?" + timeframe_filter(timeframe)
        params: list = [guild_id]
        if user_id is not None:
            where += " AND user_id = ?"
            params.append(user_id)
        return where, params

    async def history(self, guild_id: int, limit: int = 50, before_id: Optional[int] = None,
                      user_id: Optional[int] = None, viewer_id: Optional[int] = None,
                      search: Optional[str] = None, include_web: bool = True) -> list[dict]:
        """The guild's song requests, newest first (timestamps are UTC).

        `liked` says whether `viewer_id` has liked that song in this guild. `search` keeps
        songs whose title contains every one of its words, in any order (case-insensitive).
        `include_web=False` leaves out songs played in the browser player.
        """
        where, params = self._filters(guild_id, 'all', user_id)
        if not include_web:
            where += " AND source != 'web'"
        if before_id is not None:
            where += " AND id < ?"
            params.append(before_id)
        search_where, search_params = title_search(search)
        where += search_where
        params += search_params
        rows = await self.db.afetchall(
            f"SELECT id, media_title, media_url, user_id, user_name, playback_speed, duration, timestamp, "
            f"EXISTS (SELECT 1 FROM music_actions l WHERE l.action = 'like' AND l.guild_id = m.guild_id "
            f"        AND l.media_url = m.media_url AND l.user_id = ?), source "
            f"FROM music_actions m WHERE action = 'request' AND {where} ORDER BY id DESC LIMIT ?",
            [viewer_id] + params + [limit])
        keys = ('id', 'title', 'url', 'user_id', 'user_name', 'speed', 'duration', 'timestamp', 'liked', 'source')
        return [{**dict(zip(keys, row)), 'liked': bool(row[8])} for row in rows]

    async def toggle_like(self, guild_id: int, request_id: int, user) -> Optional[bool]:
        """Likes the song of a history entry, or takes the user's like back if they had one.

        Returns the new liked state, or None if there is no such request in the guild.
        """
        row = await self.db.afetchone(
            "SELECT media_title, media_url, playback_speed, duration FROM music_actions "
            "WHERE id = ? AND guild_id = ? AND action = 'request'", (request_id, guild_id))
        if row is None:
            return None
        title, url, speed, duration = row
        removed = await self.db.aexecute_rowcount(
            "DELETE FROM music_actions WHERE action = 'like' AND guild_id = ? AND media_url = ? AND user_id = ?",
            (guild_id, url, user.id))
        if removed:
            return False
        await self.record(guild_id, user, {'title': title, 'webpage_url': url, 'duration': duration},
                          speed or 1.0, 'like')
        return True

    async def summary(self, guild_id: int, timeframe: str, user_id: Optional[int] = None) -> dict:
        """Totals for a timeframe: plays, listening seconds, songs, listeners, likes, skips."""
        where, params = self._filters(guild_id, timeframe, user_id)
        row = await self.db.afetchone(f'''
            SELECT
                SUM(action = 'request'),
                SUM(CASE WHEN action = 'request' THEN duration / COALESCE(NULLIF(playback_speed, 0), 1) END),
                COUNT(DISTINCT CASE WHEN action = 'request' THEN media_url END),
                COUNT(DISTINCT CASE WHEN action = 'request' THEN user_id END),
                SUM(action = 'like'),
                SUM(action = 'skip')
            FROM music_actions WHERE {where}''', params)
        keys = ('plays', 'listening_seconds', 'songs', 'listeners', 'likes', 'skips')
        return {key: (value or 0) for key, value in zip(keys, row or ())} or dict.fromkeys(keys, 0)

    async def top_songs(self, guild_id: int, action: str, timeframe: str,
                        user_id: Optional[int] = None, limit: int = 10) -> list[dict]:
        where, params = self._filters(guild_id, timeframe, user_id)
        rows = await self.db.afetchall(
            f"SELECT media_title, media_url, COUNT(*) AS count FROM music_actions "
            f"WHERE action = ? AND {where} GROUP BY media_url ORDER BY count DESC, MAX(id) DESC LIMIT ?",
            [action] + params + [limit])
        return [{'title': t, 'url': u, 'count': c} for t, u, c in rows]

    async def top_listeners(self, guild_id: int, timeframe: str, limit: int = 10) -> list[dict]:
        """Who requested the most, with their listening time and latest stored name."""
        where, params = self._filters(guild_id, timeframe, None)
        rows = await self.db.afetchall(f'''
            SELECT user_id,
                   (SELECT user_name FROM music_actions m2 WHERE m2.user_id = m.user_id
                    ORDER BY id DESC LIMIT 1),
                   COUNT(*) AS count,
                   SUM(duration / COALESCE(NULLIF(playback_speed, 0), 1))
            FROM music_actions m WHERE action = 'request' AND {where}
            GROUP BY user_id ORDER BY count DESC LIMIT ?''', params + [limit])
        return [{'user_id': uid, 'user_name': name, 'count': count, 'listening_seconds': secs or 0}
                for uid, name, count, secs in rows]

    async def activity(self, guild_id: int, timeframe: str, user_id: Optional[int] = None) -> list[list]:
        """Request counts per [UTC day of week (0 = Sunday), UTC hour]: [[dow, hour, count], ...]."""
        where, params = self._filters(guild_id, timeframe, user_id)
        rows = await self.db.afetchall(
            f"SELECT CAST(strftime('%w', timestamp) AS INTEGER), CAST(strftime('%H', timestamp) AS INTEGER), "
            f"COUNT(*) FROM music_actions WHERE action = 'request' AND {where} GROUP BY 1, 2", params)
        return [list(row) for row in rows]
