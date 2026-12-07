"""Console commands, config creation/validation, and the bot's lifecycle helpers."""
import json
from unittest import mock
from unittest.mock import AsyncMock

import pytest

from discord_bot import terminal
from discord_bot.build import BuildBot
from utils import config as cfg
from utils import terminal_cmds as tc


def answers(*values):
    """Patches terminal_cmds.ainput to return `values` in order."""
    return mock.patch.object(tc, 'ainput', AsyncMock(side_effect=list(values)))


def test_every_alias_resolves_and_is_unique():
    seen = set()
    for command in tc.COMMANDS:
        for key in (command.name, *command.aliases):
            assert key not in seen
            seen.add(key)
            assert tc.find_command(f'  {key.upper()} ') is command
    assert tc.find_command('nope') is None


async def test_dispatch_and_unknown(bot):
    fake = mock.Mock(func=AsyncMock())
    with mock.patch.dict(tc._LOOKUP, {'p': fake}):
        await terminal.handle_terminal_command(bot, ' P ')
    fake.func.assert_awaited_once_with(bot)
    await terminal.handle_terminal_command(bot, '   ')            # blank line: ignored
    await terminal.handle_terminal_command(bot, 'definitely-not')  # logged, no crash


async def test_terminal_loop_ends_on_closed_console(bot):
    with mock.patch.object(terminal, 'ainput', AsyncMock(side_effect=EOFError)):
        await terminal.terminal_command_loop(bot)  # returns instead of spinning


async def test_wipebot_shuts_down(bot):
    with answers('y', 'y'):
        await tc.wipe_config(bot)
    assert bot.config_file.read_text() == '' and bot.stop_bot.await_count == 1


async def test_wipebot_cancelled_keeps_config(bot):
    with answers('n'):
        await tc.wipe_config(bot)
    assert json.loads(bot.config_file.read_text()) and not bot.stop_bot.called


async def test_confirm_reprompts(bot):
    with answers('maybe', 'yes'):
        assert await tc.confirm(bot, '?')


async def test_debug_toggles_and_exits(bot):
    with answers(''):
        await tc.toggle_debug_mode(bot)
    assert json.loads(bot.config_file.read_text())['log_level'] == 'DEBUG'
    assert bot.stop_bot.await_count == 1


async def test_setbotname_keeps_config(bot):
    with answers('y', 'NewYo'):
        await tc.set_bot_name(bot)
    saved = json.loads(bot.config_file.read_text())
    assert saved['bot_name'] == 'NewYo' and saved['media_volume'] == 10
    bot.user.edit.assert_awaited_once_with(username='NewYo')


async def test_setowner_and_presence(bot):
    bot.change_presence = AsyncMock()
    with answers('y', 'Someone'):
        await tc.set_owner(bot)
    with answers('y', 'listening'):
        await tc.set_bot_presence(bot)
    saved = json.loads(bot.config_file.read_text())
    assert saved['owner_name'] == 'Someone' and saved['presence'] == 'listening' and saved['update_bot']


async def test_ainput_reads_console():
    with mock.patch('builtins.input', return_value='hello'):
        assert await tc.ainput('> ') == 'hello'
    with mock.patch('builtins.input', side_effect=EOFError):
        with pytest.raises(EOFError):
            await tc.ainput('> ')


# ----------------------------------------------------------------- config
def builder(tmp_path):
    paths = {'logs': tmp_path, 'cogs': tmp_path, 'configs': tmp_path, 'data': tmp_path}
    return BuildBot(paths), tmp_path / 'config.json'


def complete_config():
    asked = {'owner_name': 'x', 'owner_id': 1, 'bot_name': 'x', 'music_channel_ids': [1], 'guild_whitelist': [1]}
    return {key: asked.get(key, spec[0]) for key, *spec in cfg.CONFIG_SCHEMA}


@pytest.mark.parametrize('initial', [None, ''])
def test_new_or_empty_config_is_created(tmp_path, initial):
    build, path = builder(tmp_path)
    if initial is not None:
        path.write_text(initial)
    with mock.patch('builtins.input', side_effect=['Owner', '123', 'Yo', '42', '7']):
        build.__make_config__(path)
    config = json.loads(path.read_text())
    assert [key for key, *_ in cfg.CONFIG_SCHEMA] == list(config)
    assert config['owner_id'] == 123 and config['music_channel_ids'] == [42] and config['media_volume'] == 10


def test_complete_config_is_not_rewritten(tmp_path):
    build, path = builder(tmp_path)
    text = json.dumps(complete_config())  # compact: a rewrite would re-indent it
    path.write_text(text)
    build.__make_config__(path)
    assert path.read_text() == text


def test_missing_keys_are_filled(tmp_path):
    build, path = builder(tmp_path)
    config = complete_config()
    del config['media_volume'], config['guild_whitelist']
    path.write_text(json.dumps(config))
    with mock.patch('builtins.input', return_value='5, 6'):
        build.__make_config__(path)
    saved = json.loads(path.read_text())
    assert saved['media_volume'] == 10 and saved['guild_whitelist'] == [5, 6]


def test_malformed_config_is_left_alone(tmp_path):
    build, path = builder(tmp_path)
    path.write_text('{"a": 1,}')
    with pytest.raises(SystemExit):
        build.__make_config__(path)
    assert path.read_text() == '{"a": 1,}'


def test_update_config_merges(tmp_path):
    path = tmp_path / 'c.json'
    path.write_text(json.dumps({'a': 1, 'b': 2}))
    cfg.update_config(path, {'b': 3, 'c': 4})
    assert json.loads(path.read_text()) == {'a': 1, 'b': 3, 'c': 4}



async def test_slash_commands_sync_only_when_they_change(tmp_path):
    from types import SimpleNamespace

    from discord_bot.bot import Bot

    command = SimpleNamespace(to_dict=lambda tree: {"name": "web", "description": "link"})
    tree = SimpleNamespace(get_commands=lambda: [command], sync=AsyncMock(return_value=[command]))
    fake = SimpleNamespace(data_dir=tmp_path, tree=tree, log=mock.MagicMock())

    await Bot.sync_commands_if_changed(fake)  # first start: nothing pushed yet
    await Bot.sync_commands_if_changed(fake)  # same commands: no second sync
    assert tree.sync.await_count == 1

    command.to_dict = lambda tree: {"name": "web", "description": "changed"}
    await Bot.sync_commands_if_changed(fake)
    assert tree.sync.await_count == 2

    tree.sync.side_effect = RuntimeError("Discord is down")
    command.to_dict = lambda tree: {"name": "web", "description": "again"}
    await Bot.sync_commands_if_changed(fake)  # logged, not raised
    fake.log.error.assert_called_once()
