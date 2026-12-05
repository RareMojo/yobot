from typing import Optional

from cogs.Music.music_player import MusicPlayer
from cogs.Music.music_stats import MusicStats
from utils.logger import log_debug


class MusicManager:
    """Keeps one MusicPlayer per guild.

    Players live as long as the bot is in the guild (stopping music doesn't
    remove them), so listeners registered on a player keep working across songs.
    """

    def __init__(self, bot, stats: MusicStats):
        self.bot = bot
        self.stats = stats
        self.players: dict[int, MusicPlayer] = {}

    def get(self, guild_id: int) -> Optional[MusicPlayer]:
        """The guild's player, or None. Never creates one."""
        return self.players.get(guild_id)

    def get_or_create(self, guild) -> MusicPlayer:
        player = self.players.get(guild.id)
        if player is None:
            player = self.players[guild.id] = MusicPlayer(self.bot, guild, self.stats)
        return player

    def remove(self, guild_id: int) -> None:
        if self.players.pop(guild_id, None) is not None:
            log_debug(self.bot, f"Cleaned up MusicPlayer for guild ID: {guild_id}")
