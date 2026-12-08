"""MusicCog: commands and reaction buttons go through the player API."""
import asyncio
from types import SimpleNamespace
from unittest import mock
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs.Music import music_cog as mc
from conftest import GUILD, MUSIC_CHANNEL_ID, make_channel, make_ctx, make_user, make_vc, sent_text


@pytest.fixture
async def cog(bot):
    return mc.MusicCog(bot)


def fake_player(cog, **attrs):
    """Registers a MagicMock player for GUILD with async controls."""
    player = MagicMock()
    player.player_message = SimpleNamespace(id=555, channel=make_channel(), remove_reaction=AsyncMock())
    player.current_playback_speed = 1.0
    for name in ('stop', 'skip', 'like', 'change_speed', 'play'):
        setattr(player, name, AsyncMock())
    for key, value in attrs.items():
        setattr(player, key, value)
    cog.music_manager.players[GUILD.id] = player
    return player


def payload(emoji, message_id=555, user_id=7, member=None):
    member = member if member is not None else make_user(user_id)
    return SimpleNamespace(guild_id=GUILD.id, user_id=user_id, emoji=emoji,
                           message_id=message_id, member=member)


# --------------------------------------------------------------- reactions
async def test_reactions_never_create_players(cog):
    await cog.on_raw_reaction_add(payload('⏸️'))
    assert not cog.music_manager.players


async def test_reactions_only_on_player_message(cog):
    player = fake_player(cog)
    await cog.on_raw_reaction_add(payload('⏹️', message_id=1))
    await cog.on_raw_reaction_add(payload('⏹️', user_id=999))                     # the bot itself
    await cog.on_raw_reaction_add(payload('👍'))                                   # not a control
    await cog.on_raw_reaction_add(payload('⏹️', member=SimpleNamespace(bot=True, voice=None)))
    assert not player.stop.called
    await cog.on_raw_reaction_add(payload('⏹️'))
    assert player.stop.await_count == 1


@pytest.mark.parametrize('emoji, method', [('▶️', 'resume'), ('⏸️', 'pause')])
async def test_pause_resume_buttons(cog, emoji, method):
    player = fake_player(cog)
    await cog.on_raw_reaction_add(payload(emoji))
    assert getattr(player, method).called


async def test_skip_and_replay_need_voice(cog):
    player = fake_player(cog)
    msg = player.player_message
    await cog._handle_player_control('⏭️', msg, make_user(in_voice=False), player)
    assert not player.skip.called and 'voice channel' in sent_text(msg.channel.send)
    player.skip.return_value = True
    await cog._handle_player_control('⏭️', msg, make_user(), player)
    assert sent_text(msg.channel.send) == 'Skipping song.'
    player.replay_current.return_value = True
    await cog._handle_player_control('⏮️', msg, make_user(), player)
    assert 'played again' in sent_text(msg.channel.send)


async def test_speed_buttons(cog):
    player = fake_player(cog)
    msg = player.player_message
    player.change_speed.return_value = 1.25
    await cog._handle_player_control('🐇', msg, make_user(), player)
    assert player.change_speed.await_args.args == (1,) and msg.remove_reaction.await_count == 1
    assert 'fast (1.25x)' in sent_text(msg.channel.send)

    player.current_playback_speed = 0.75
    player.change_speed.reset_mock()
    await cog._handle_player_control('🐢', msg, make_user(), player)
    assert not player.change_speed.called and 'slowest' in sent_text(msg.channel.send)

    # without Manage Messages the reaction stays, but the speed still changes
    player.current_playback_speed = 1.0
    msg.remove_reaction.side_effect = discord.Forbidden(MagicMock(status=403), 'no')
    await cog._handle_player_control('🐢', msg, make_user(), player)
    assert player.change_speed.await_args.args == (-1,)


async def test_like_button(cog):
    import sqlite3
    player = fake_player(cog)
    msg = player.player_message
    player.like.return_value = True
    await cog._handle_player_control('❤️', msg, make_user(), player)
    assert 'liked the song' in sent_text(msg.channel.send)
    player.like.side_effect = sqlite3.Error('locked')
    await cog._handle_player_control('❤️', msg, make_user(), player)
    assert sent_text(msg.channel.send) == 'Error while recording like.'


# ---------------------------------------------------------------- commands
async def test_music_context_checks(cog):
    ctx = make_ctx(author=make_user(in_voice=False))
    await cog.skip.callback(cog, ctx)
    assert 'voice channel' in sent_text(ctx.send)
    ctx = make_ctx(channel=make_channel(channel_id=1))
    await cog.stop.callback(cog, ctx)
    assert 'music chat' in sent_text(ctx.send)


async def test_skip_and_stop_without_player(cog):
    for command in (cog.skip, cog.stop):
        ctx = make_ctx()
        await command.callback(cog, ctx)
        assert sent_text(ctx.send) == 'No audio is playing.'
    assert not cog.music_manager.players


async def test_skip_and_stop_commands(cog):
    player = fake_player(cog)
    player.skip.return_value = True
    player.stop.return_value = True
    ctx = make_ctx()
    await cog.skip.callback(cog, ctx)
    assert sent_text(ctx.send) == 'Skipping song.' and player.skip.await_args.args == (ctx.author,)
    await cog.stop.callback(cog, ctx)
    assert 'Stopping audio' in sent_text(ctx.send)


@pytest.mark.parametrize('command, speed', [('play_song', 1.0), ('slowplay', 0.75), ('fastplay', 1.25)])
async def test_play_commands_share_one_path(cog, command, speed):
    vc = make_vc()
    player = fake_player(cog, queue=[], MAX_QUEUE=100)
    ctx = make_ctx()
    with mock.patch.object(mc, 'join_voice_channel', AsyncMock(return_value=vc)):
        await getattr(cog, command).callback(cog, ctx, 'some song')
    queued = player.play.await_args.args[0]
    assert (queued.query, queued.speed, queued.requester) == ('some song', speed, ctx.author)
    assert 'Song Requested' in sent_text(ctx.send)


async def test_play_when_queue_full(cog):
    player = fake_player(cog, queue=[object()] * 100, MAX_QUEUE=100)
    ctx = make_ctx()
    with mock.patch.object(mc, 'join_voice_channel', AsyncMock(return_value=make_vc())):
        await cog.play_song.callback(cog, ctx, 'x')
    assert 'queue is full' in sent_text(ctx.send) and not player.play.called


async def test_replay_uses_last_request(cog, bot):
    ctx = make_ctx()
    await cog.replay_song.callback(cog, ctx)
    assert 'No songs' in sent_text(ctx.send)
    await cog.stats.record(GUILD.id, make_user(), {'title': 'T', 'webpage_url': 'http://yt/t'}, 0.75, 'request')
    player = fake_player(cog, queue=[], MAX_QUEUE=100)
    with mock.patch.object(mc, 'join_voice_channel', AsyncMock(return_value=make_vc())):
        await cog.replay_song.callback(cog, make_ctx())
    queued = player.play.await_args.args[0]
    assert (queued.query, queued.speed) == ('http://yt/t', 0.75)


async def test_queue_command(cog):
    from cogs.Music.music_player import QueueItem
    ctx = make_ctx()
    await cog.list_queue.callback(cog, ctx)
    assert 'empty' in sent_text(ctx.send)
    user = make_user()
    fake_player(cog, queue_snapshot=lambda: [QueueItem('https://youtu.be/x', 1.0, user, None),
                                             QueueItem('some song', 0.75, user, None)])
    await cog.list_queue.callback(cog, ctx)
    description = ctx.send.call_args.kwargs['embed'].description
    assert '1. <https://youtu.be/x> requested by Alice' in description
    assert '2. some song at 0.75x' in description


async def test_volume_command(cog, bot):
    ctx = make_ctx()
    await cog.set_volume.callback(cog, ctx, 150)
    assert ctx.send.call_args.kwargs['embed'].title == 'Invalid Volume'
    await cog.set_volume.callback(cog, ctx, 35)  # works with nothing playing
    assert bot.config['media_volume'] == 35
    assert cog.music_manager.get(GUILD.id).volume == pytest.approx(0.35)
    params = {p.name: p for p in cog.set_volume.app_command.parameters}
    assert params['volume'].type == discord.AppCommandOptionType.integer and not params['volume'].required


# --------------------------------------------------------------- lifecycle
@pytest.fixture
def short_grace(monkeypatch):
    monkeypatch.setattr(mc, 'RECONNECT_GRACE', 0.05)
    monkeypatch.setattr(mc, 'RECONNECT_POLL', 0.01)


async def test_voice_disconnect_stops_existing_player_only(cog, bot, short_grace):
    guild = SimpleNamespace(id=GUILD.id, name=GUILD.name, voice_client=None)
    before = SimpleNamespace(channel=SimpleNamespace(guild=guild))
    after = SimpleNamespace(channel=None)
    await cog.on_voice_state_update(bot.user, before, after)
    assert not cog.music_manager.players
    player = fake_player(cog)
    await cog.on_voice_state_update(bot.user, before, after)
    assert player.stop.await_count == 1


async def test_voice_reconnect_keeps_the_music_playing(cog, bot, short_grace):
    """discord.py leaves and rejoins voice when the connection drops; that must not stop the song."""
    vc = SimpleNamespace(connected=False)
    vc.is_connected = lambda: vc.connected
    guild = SimpleNamespace(id=GUILD.id, name=GUILD.name, voice_client=vc)
    player = fake_player(cog)
    before = SimpleNamespace(channel=SimpleNamespace(guild=guild))
    after = SimpleNamespace(channel=None)

    async def rejoin():
        await asyncio.sleep(0.02)
        vc.connected = True
    await asyncio.gather(cog.on_voice_state_update(bot.user, before, after), rejoin())
    assert player.stop.await_count == 0


async def test_guild_remove(cog, bot):
    player = fake_player(cog)
    player.cancel_disconnect_timer = AsyncMock()
    vc = make_vc(playing=True)
    bot.voice_clients = [vc]
    await cog.on_guild_remove(GUILD)
    assert player.stop.await_count == 1 and vc.disconnect.await_count == 1
    assert GUILD.id not in cog.music_manager.players
    await cog.on_guild_remove(GUILD)  # nothing left: still fine
