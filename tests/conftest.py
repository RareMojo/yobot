"""Fakes for testing cogs and the music player without Discord.

The patterns: SimpleNamespace + AsyncMock stand in for ctx/channel/payload, and
commands are called as `Cog.command.callback(cog, ctx, ...)`.
"""
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from utils.db import Database  # noqa: E402

GUILD = SimpleNamespace(id=1, name='Test Guild')
MUSIC_CHANNEL_ID = 42


@pytest.fixture
def bot(tmp_path):
    """A stand-in for discord_bot.bot.Bot with a real database and config file."""
    (tmp_path / 'logs').mkdir()
    config = {'max_media_duration': 3600, 'inactivity_duration': 300, 'media_volume': 10,
              'music_channel_ids': [MUSIC_CHANNEL_ID], 'guild_whitelist': [GUILD.id],
              'bot_name': 'yobot', 'owner_name': 'owner', 'log_level': 'INFO'}
    config_file = tmp_path / 'config.json'
    config_file.write_text(json.dumps(config))
    log = logging.getLogger('yobot-tests')
    return SimpleNamespace(
        config=config, config_file=config_file, data_dir=tmp_path, configs_dir=tmp_path,
        avatar_file=tmp_path / 'avatar.png', db=Database(tmp_path / 'server_stats.db'),
        voice_clients=[], log=log, loop=None, user=SimpleNamespace(id=999, edit=AsyncMock()),
        display_name='yobot', running=True, stop_bot=AsyncMock())


def make_vc(guild=GUILD, playing=False, paused=False, connected=True):
    """A voice client whose playing/paused/connected state lives in `vc.state`."""
    vc = MagicMock()
    vc.guild = guild
    vc.state = {'playing': playing, 'paused': paused, 'connected': connected}
    vc.is_playing.side_effect = lambda: vc.state['playing']
    vc.is_paused.side_effect = lambda: vc.state['paused']
    vc.is_connected.side_effect = lambda: vc.state['connected']
    vc.disconnect = AsyncMock()
    vc.source = None
    return vc


def make_user(user_id=7, name='Alice', in_voice=True):
    return SimpleNamespace(id=user_id, display_name=name, mention=f'@{name}',
                           voice=SimpleNamespace(channel=object()) if in_voice else None, bot=False)


def make_channel(channel_id=MUSIC_CHANNEL_ID):
    return SimpleNamespace(id=channel_id, name='music', send=AsyncMock())


def make_ctx(author=None, channel=None, guild=GUILD):
    author = author or make_user()
    channel = channel or make_channel()
    return SimpleNamespace(author=author, guild=guild, channel=channel,
                           message=SimpleNamespace(channel=channel),
                           send=AsyncMock(), defer=AsyncMock(), command=SimpleNamespace(name='x'))


def sent_text(mock):
    """The text of the last send() call."""
    call = mock.call_args
    return call.args[0] if call and call.args else None
