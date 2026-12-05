"""Music/command stats queries, the DB helper, and chart rendering."""
from unittest import mock

import pytest

from cogs.Core import core_cog as cc
from cogs.Music import music_cog as mc
from cogs.Music.music_stats import MusicStats
from conftest import GUILD, make_ctx, make_user, sent_text
from utils import charts
from utils.db import Database


async def test_database_wal_and_roundtrip(tmp_path):
    db = Database(tmp_path / 'x.db')
    assert db.fetchone('PRAGMA journal_mode')[0] == 'wal'
    db.executescript('CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);')
    row_id = await db.aexecute('INSERT INTO t (v) VALUES (?)', ('a',))
    assert row_id == 1 and await db.afetchall('SELECT v FROM t') == [('a',)]
    assert await db.aexecute_rowcount('DELETE FROM t WHERE v = ?', ('zzz',)) == 0


async def seed_music(stats):
    alice, bob = make_user(1, 'Alice'), make_user(2, 'Bob')
    for user, title, speed, action in [(alice, 'A', 1.0, 'request'), (alice, 'A', 1.0, 'request'),
                                       (bob, 'B', 1.25, 'request'), (bob, 'A', 1.0, 'like')]:
        await stats.record(GUILD.id, user, {'title': title, 'webpage_url': f'u/{title}', 'duration': 100},
                           speed, action)
    return alice, bob


async def test_music_stats_queries(bot):
    stats = MusicStats(bot.db)
    alice, bob = await seed_music(stats)
    assert await stats.top(GUILD.id, 'request', 'all', 'song') == [('A', 'u/A', 2), ('B', 'u/B', 1)]
    assert await stats.top(GUILD.id, 'request', 'today', 'song', user_id=bob.id) == [('B', 'u/B', 1)]
    assert await stats.top(GUILD.id, 'like', 'week', 'song') == [('A', 'u/A', 1)]
    assert len(await stats.top(GUILD.id, 'request', 'month', 'hour')) == 1
    # listening time is duration / speed: 100 + 100 + 80
    assert await stats.total_listening_time(GUILD.id, 'all') == pytest.approx(280)
    assert await stats.total_listening_time(GUILD.id, 'all', user_id=bob.id) == pytest.approx(80)
    assert await stats.total_listening_time(999, 'all') is None
    assert (await stats.most_recent_request(GUILD.id))[0] == 'B'


@pytest.mark.parametrize('group', ['song', 'hour', 'day'])
async def test_musicstats_text(bot, group):
    cog = mc.MusicCog(bot)
    await seed_music(cog.stats)
    ctx = make_ctx()
    await cog.music_stats.callback(cog, ctx, 'request', 'all', None, None, group)
    assert sent_text(ctx.send).startswith(f'**Top requests by {group} (all):**')


async def test_musicstats_duration_and_validation(bot):
    cog = mc.MusicCog(bot)
    await seed_music(cog.stats)
    ctx = make_ctx()
    await cog.music_stats.callback(cog, ctx, 'duration', 'all', None, None, 'song')
    assert sent_text(ctx.send) == 'Total listening time: **4:40**'
    await cog.music_stats.callback(cog, ctx, 'nope', 'all', None, None, 'song')
    assert 'Invalid stat_type' in sent_text(ctx.send)


async def test_musicstats_chart_goes_to_send_chart(bot):
    cog = mc.MusicCog(bot)
    await seed_music(cog.stats)
    with mock.patch.object(mc, 'send_chart') as send_chart:
        await cog.music_stats.callback(cog, make_ctx(), 'request', 'all', None, 'pie', 'song')
    assert send_chart.await_args.args[1] == 'pie'


async def test_commandstats(bot):
    cog = cc.CoreCog(bot)
    for name in ('play', 'play', 'skip'):
        ctx = make_ctx()
        ctx.command.name = name
        await cog.on_command(ctx)
    ctx = make_ctx()
    await cog.command_stats.callback(cog, ctx, 'all', None, None, None, 'command')
    assert '`play`: 2 uses' in sent_text(ctx.send)
    with mock.patch.object(cc, 'send_chart') as send_chart:
        await cog.command_stats.callback(cog, ctx, 'week', None, 'skip', 'bar', 'command')
    assert send_chart.await_args.args[2] == [('skip', 1)]


def test_bot_check_blocks_dms(bot):
    cog = cc.CoreCog(bot)
    assert cog.bot_check(make_ctx())
    assert not cog.bot_check(make_ctx(guild=None))


@pytest.mark.parametrize('group, rows', [
    ('song', [('A', 'u', 3)]), ('command', [('play', 2)]), ('hour', [('09', 4)]), ('day', [('1', 5)])])
@pytest.mark.parametrize('kind', ['bar', 'pie'])
def test_render_chart_png(kind, group, rows):
    png = charts.render_chart(kind, rows, title='t', group=group)
    assert png.startswith(b'\x89PNG')


async def test_send_chart_uses_worker_process():
    ctx = make_ctx()
    try:
        await charts.send_chart(ctx, 'bar', [('play', 2), ('skip', 1)], title='t', group='command')
    finally:
        charts.shutdown_chart_pool()
    sent_file = ctx.send.call_args.kwargs['file']
    assert sent_file.filename == 'bar_chart.png'
    await charts.send_chart(ctx, 'bar', [('x',)], group='song')
    assert sent_text(ctx.send) == 'Data format not recognized.'
