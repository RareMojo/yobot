"""All music SQL in one place: song requests, likes and skips, and the stats queries."""
from typing import Optional

from utils.db import Database, timeframe_filter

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


class MusicStats:
    def __init__(self, db: Database):
        self.db = db
        db.executescript(SCHEMA)

    async def record(self, guild_id: int, user, info: dict, playback_speed: float, action: str) -> None:
        """Stores a request/like/skip of the song described by a yt-dlp info dict."""
        await self.db.aexecute('''
            INSERT INTO music_actions (
                guild_id, user_id, user_name, media_title, media_url,
                genre, playback_speed, duration, action
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
