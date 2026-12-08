"""MusicPlayer control API: state transitions, failure handling, events."""
import asyncio
import json
from types import SimpleNamespace
from unittest import mock
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs.Music import music_player as mp
from cogs.Music.music_player import MusicPlayer, QueueItem
from cogs.Music.music_stats import MusicStats
from conftest import GUILD, make_channel, make_user, make_vc, sent_text


def song(title, duration=100, url=None):
    url = url or f'http://yt/{title}'
    return {'title': title, 'webpage_url': url, 'url': 'stream', 'duration': duration, 'thumbnail': 't'}


class FakeYDL:
    """yt_dlp.YoutubeDL stand-in: RESULTS maps search queries to info dicts (None = error)."""
    RESULTS = {}
    opts = []

    def __init__(self, opts):
        FakeYDL.opts.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, query, download):
        result = self.RESULTS[query]
        if result is None:
            raise RuntimeError('lookup failed')
        return result

    def sanitize_info(self, info):
        return info


class FakeSource(discord.AudioSource):
    """YTDLPAudio stand-in that never spawns processes."""
    def __init__(self, *args, start=0.0, speed=1.0, **kwargs):
        self.start, self.speed, self.position, self.cleaned = start, speed, start, False

    def prime(self):
        pass

    def read(self):
        return b'\0' * 3840

    def is_opus(self):
        return False

    def cleanup(self):
        self.cleaned = True


@pytest.fixture
async def player(bot):
    bot.loop = asyncio.get_running_loop()
    p = MusicPlayer(bot, GUILD, MusicStats(bot.db))
    p.create_player_embed = AsyncMock()
    p.update_progress_bar = AsyncMock()
    return p


@pytest.fixture
def fake_ytdl():
    FakeYDL.RESULTS = {}
    FakeYDL.opts = []
    with mock.patch.object(mp.yt_dlp, 'YoutubeDL', FakeYDL), \
            mock.patch.object(mp, 'YTDLPAudio', FakeSource):
        yield FakeYDL.RESULTS


def item(query, speed=1.0, user=None, channel=None):
    return QueueItem(query, speed, user or make_user(), channel or make_channel())


def requests(bot):
    return bot.db.fetchall("SELECT media_title, action, playback_speed FROM music_actions ORDER BY id")


async def test_play_starts_then_queues(bot, player, fake_ytdl):
    fake_ytdl['ytsearch1:one'] = {'entries': [song('one')]}
    vc = make_vc()
    bot.voice_clients = [vc]
    assert await player.play(item('one'), vc) == 'started'
    assert vc.play.called and player.is_playing
    assert player.current_video_info['title'] == 'one'
    assert await player.play(item('two'), vc) == 'queued'
    assert [i.query for i in player.queue_snapshot()] == ['two']
    assert requests(bot) == [('one', 'request', 1.0)]
    # B7: unused download options are gone
    assert not {'postprocessors', 'writethumbnail', 'outtmpl'} & set(FakeYDL.opts[0])


async def test_queue_full(player):
    player.is_playing = True
    player.queue = [item(str(i)) for i in range(MusicPlayer.MAX_QUEUE)]
    assert await player.play(item('x'), make_vc()) == 'full'


async def test_volume_read_when_song_starts(bot, player, fake_ytdl):
    fake_ytdl['ytsearch1:one'] = {'entries': [song('one')]}
    bot.config['media_volume'] = 35
    vc = make_vc()
    await player.play(item('one'), vc)
    assert vc.play.call_args.args[0].volume == pytest.approx(0.35)


async def test_failed_and_too_long_songs_move_on(bot, player, fake_ytdl):
    fake_ytdl['ytsearch1:long'] = {'entries': [song('long', duration=7200)]}
    fake_ytdl['ytsearch1:broken'] = None
    fake_ytdl['ytsearch1:good'] = {'entries': [song('good')]}
    channel = make_channel()
    vc = make_vc()
    bot.voice_clients = [vc]
    player.queue = [item('broken', channel=channel), item('good', channel=channel)]
    player.is_playing = True
    await player._start(item('long', channel=channel), vc)
    texts = [c.args[0] for c in channel.send.call_args_list]
    assert any('1:00:00' in t for t in texts), texts           # B12: configured limit
    assert any("Couldn't play: broken" in t for t in texts), texts
    assert player.current_video_info['title'] == 'good' and player.is_playing and not player.queue


async def test_failure_with_empty_queue_resets(bot, player, fake_ytdl):
    fake_ytdl['ytsearch1:broken'] = None
    vc = make_vc()
    bot.voice_clients = [vc]
    player.delete_player_embed = AsyncMock()
    await player.play(item('broken'), vc)
    assert not player.is_playing and player.current_video_info is None
    assert player.disconnect_timer is not None  # idle timer started
    await player.cancel_disconnect_timer()


async def test_pause_resume_emit_events(bot, player):
    events = []
    player.add_listener(lambda event, p, data: events.append(event))
    vc = make_vc(playing=True)
    bot.voice_clients = [vc]
    assert player.pause() and vc.pause.called
    vc.state.update(playing=False, paused=True)
    assert not player.pause()
    assert player.resume() and vc.resume.called
    assert events == ['pause', 'resume']


async def test_async_listener_and_failing_listener(bot, player):
    got = []

    async def async_listener(event, p, data):
        got.append((event, data))

    def broken(event, p, data):
        raise RuntimeError('listener bug')

    player.add_listener(broken)
    player.add_listener(async_listener)
    player.set_volume(40)
    await asyncio.sleep(0)
    assert got == [('volume', {'percent': 40})]
    assert json.loads(bot.config_file.read_text())['media_volume'] == 40


async def test_skip_records_and_stops(bot, player):
    player.current_video_info = song('one')
    vc = make_vc(paused=True)  # works while paused too
    bot.voice_clients = [vc]
    assert await player.skip(make_user())
    assert vc.stop.called and requests(bot)[-1][:2] == ('one', 'skip')
    vc2 = make_vc()
    bot.voice_clients = [vc2]
    assert not await player.skip(make_user())


async def test_stop_clears_queue_and_ignores_late_callback(bot, player, fake_ytdl):
    fake_ytdl['ytsearch1:one'] = {'entries': [song('one')]}
    vc = make_vc()
    bot.voice_clients = [vc]
    await player.play(item('one'), vc)
    after = vc.play.call_args.kwargs['after']
    vc.state['playing'] = True
    player.queue.append(item('two'))
    vc.stop.side_effect = lambda: vc.state.update(playing=False)
    assert await player.stop()
    assert not player.queue and not player.is_playing and player.current_video_info is None
    # discord.py's audio thread fires the stopped song's callback afterwards: it must not
    # start anything or touch the state of a song started since.
    fake_ytdl['ytsearch1:three'] = {'entries': [song('three')]}
    await player.play(item('three'), vc)
    await asyncio.to_thread(after, None)
    assert player.current_video_info['title'] == 'three' and player.is_playing
    assert not await MusicPlayer(bot, GUILD, player.stats).stop()  # nothing playing
    await player.cancel_disconnect_timer()


async def test_track_end_plays_next(bot, player, fake_ytdl):
    fake_ytdl['ytsearch1:one'] = {'entries': [song('one')]}
    fake_ytdl['ytsearch1:two'] = {'entries': [song('two')]}
    vc = make_vc()
    bot.voice_clients = [vc]
    await player.play(item('one'), vc)
    await player.play(item('two'), vc)
    after = vc.play.call_args.kwargs['after']
    await asyncio.to_thread(after, None)
    assert player.current_video_info['title'] == 'two'
    after = vc.play.call_args.kwargs['after']
    player.delete_player_embed = AsyncMock()
    await asyncio.to_thread(after, None)
    assert not player.is_playing and player.delete_player_embed.await_count == 1
    await player.cancel_disconnect_timer()


async def test_replay_current_and_like(bot, player):
    assert not player.replay_current(make_user())
    assert not await player.like(make_user())
    player.current_video_info = song('one')
    player.current_media_url = 'http://yt/one'
    player.current_playback_speed = 1.25
    channel = make_channel()
    assert player.replay_current(make_user(), channel)
    assert player.queue[0] == QueueItem('http://yt/one', 1.25, player.queue[0].requester, channel)
    assert await player.like(make_user())
    assert requests(bot)[-1] == ('one', 'like', 1.25)


async def test_now_playing(bot, player):
    assert player.now_playing() is None
    player.current_video_info = song('one')
    player.current_item = item('one')
    player.current_source = SimpleNamespace(position=12.5)
    bot.voice_clients = [make_vc(paused=True)]
    info = player.now_playing()
    assert info['title'] == 'one' and info['position'] == 12.5 and info['paused']


async def test_progress_bar_uses_played_position(bot, player):
    """The bar keeps updating across pause/resume and shows played time, not wall time."""
    del player.update_progress_bar  # use the real one
    info = song('one', duration=60)
    player.current_video_info = info
    vc = make_vc(playing=True)
    src = SimpleNamespace(position=0.0)
    player.current_source = src
    clock = [0.0]
    edits = []
    player.player_message = SimpleNamespace(
        edit=AsyncMock(side_effect=lambda embed: edits.append((clock[0], embed.fields[-1].value))))

    def tick():  # play 0-12 s, pause 12-40 s, play 40-52 s, then stop
        t = clock[0]
        vc.state['playing'] = t < 12 or 40 <= t < 52
        vc.state['paused'] = 12 <= t < 40

    async def fake_sleep(seconds):
        if vc.state['playing']:
            src.position += seconds
        clock[0] += seconds
        tick()

    with mock.patch.object(mp.time, 'monotonic', lambda: clock[0]), \
            mock.patch.object(mp.asyncio, 'sleep', fake_sleep):
        await player.update_progress_bar(vc, info)
    assert any(t >= 40 for t, _ in edits)                          # resumed updating
    assert sum(1 for t, _ in edits if 12 <= t < 40) == 1          # one edit while paused
    last_shown = int(edits[-1][1][1:].split(']')[0].split(':')[1])
    assert 19 <= last_shown <= 24                                  # ~24 s played, not 52


async def test_player_buttons_survive_the_message_going_away(bot, player):
    """The player may stop while the buttons are being added; that must not fail the song."""
    del player.create_player_embed  # use the real one
    player.build_embed = MagicMock()
    channel = make_channel()

    def cleared_meanwhile(reaction):  # e.g. the player stopped and deleted its message
        player.player_message = None
    message = SimpleNamespace(add_reaction=AsyncMock(side_effect=cleared_meanwhile))
    channel.send.return_value = message
    await player.create_player_embed(channel)
    assert message.add_reaction.await_count == 1

    response = SimpleNamespace(status=404, reason='Not Found')
    message = SimpleNamespace(add_reaction=AsyncMock(side_effect=discord.NotFound(response, 'Unknown Message')))
    channel.send.return_value = message
    await player.create_player_embed(channel)
    assert message.add_reaction.await_count == 1 and player.player_message is message

    message = SimpleNamespace(add_reaction=AsyncMock())
    channel.send.return_value = message
    player.player_message = None
    await player.create_player_embed(channel)
    assert message.add_reaction.await_count == len(player.REACTIONS)


async def test_change_speed_guards(bot, player):
    info = song('one')
    old = SimpleNamespace(position=10.0)
    wrapper = MagicMock(spec=discord.PCMVolumeTransformer)
    wrapper.volume = 0.2
    vc = make_vc(playing=True)
    vc.source = wrapper
    bot.voice_clients = [vc]
    player.current_source, player.current_video_info, player.current_stream_info = old, info, {}
    new = MagicMock(spec=discord.AudioSource)
    new.is_opus.return_value = False
    player._make_source = MagicMock(return_value=new)

    def song_changes(n, o):
        player.current_video_info = {'other': True}

    with mock.patch.object(MusicPlayer, '_catch_up', staticmethod(song_changes)):
        assert await player.change_speed(+1) is None
    assert new.cleanup.called and vc.source is wrapper

    player.current_video_info = info
    gate = asyncio.Event()

    async def slow_to_thread(fn, *args):
        await gate.wait()

    with mock.patch.object(mp.asyncio, 'to_thread', slow_to_thread):
        first = asyncio.create_task(player.change_speed(+1))
        await asyncio.sleep(0)
        assert await player.change_speed(+1) is None  # button spam ignored
        gate.set()
        assert await first == 1.25
    assert player.current_source is new and player.current_playback_speed == 1.25
    assert await player.change_speed(+1) is None      # already fastest


async def test_seek(bot, player):
    events = []
    player.add_listener(lambda e, p, d: events.append((e, d)))
    assert await player.seek(30) is None  # nothing playing

    info = song('one', duration=100)
    wrapper = MagicMock(spec=discord.PCMVolumeTransformer)
    wrapper.volume = 0.2
    vc = make_vc(paused=True)
    vc.source = wrapper
    bot.voice_clients = [vc]
    player.current_source, player.current_video_info, player.current_stream_info = \
        SimpleNamespace(position=10.0), info, {}
    player.current_playback_speed = 1.25
    made = []

    def make_source(info, stream_info, speed, start):
        new = MagicMock(spec=mp.YTDLPAudio)
        new.is_opus.return_value = False
        new.prime.return_value = b'frame'
        new.start, new.speed = start, speed
        made.append(new)
        return new
    player._make_source = make_source

    assert await player.seek(42.5) == 42.5
    new = made[-1]
    assert (new.start, new.speed) == (42.5, 1.25)          # same speed, new spot
    assert player.current_source is new and vc.source.original is new
    assert vc.source.volume == 0.2 and vc.pause.called      # keeps volume, stays paused
    assert events[-1] == ('seek', {'position': 42.5}) and player._seeks == 1

    assert await player.seek(500) == 98 and made[-1].start == 98  # stops short of the end
    assert await player.seek(-5) == 0.0

    made_before = len(made)
    nothing = MagicMock(spec=mp.YTDLPAudio)
    nothing.prime.return_value = b''
    player._make_source = MagicMock(return_value=nothing)
    assert await player.seek(50) is None                    # no audio there: keep playing as before
    assert nothing.cleanup.called and player.current_source is made[made_before - 1]
    assert player._seeks == 3


async def test_disconnect_timer_spares_paused_audio(bot, player):
    player.inactivity_duration = 0
    vc = make_vc(paused=True)
    bot.voice_clients = [vc]
    await player._disconnect_after_timeout()
    assert vc.disconnect.await_count == 0
    vc.state['paused'] = False
    await player._disconnect_after_timeout()
    assert vc.disconnect.await_count == 1


def test_ffmpeg_options():
    p = MusicPlayer.__new__(MusicPlayer)
    assert p._get_ffmpeg_options(1.0) == {'before_options': '-ss 1.00', 'options': '-vn'}
    fast = p._get_ffmpeg_options(1.25, 30.5)
    assert fast['before_options'] == '-ss 30.50' and 'asetrate=48000*1.25' in fast['options']
