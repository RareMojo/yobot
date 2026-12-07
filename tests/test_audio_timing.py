"""Real-time audio: FFmpeg + discord.py's real AudioPlayer with a fake voice client.

yt-dlp is replaced by a small script that streams a local test file, so these
tests need FFmpeg but no network. They take a few seconds each: `-m "not slow"`
skips them.
"""
import asyncio
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest import mock
from unittest.mock import AsyncMock

import discord
import pytest
from discord.player import AudioPlayer

from cogs.Music import music_player as mp
from cogs.Music.music_player import MusicPlayer
from cogs.Music.music_stats import MusicStats
from conftest import GUILD

pytestmark = [pytest.mark.slow,
              pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='needs FFmpeg')]

FEEDER = ("import sys,time\n"
          "f=open(sys.argv[1],'rb'); time.sleep(0.8)  # yt-dlp startup\n"
          "while True:\n"
          "    b=f.read(16384)\n"
          "    if not b: break\n"
          "    sys.stdout.buffer.write(b); sys.stdout.buffer.flush(); time.sleep(0.01)\n")


@pytest.fixture(scope='module')
def song_file(tmp_path_factory):
    path = tmp_path_factory.mktemp('audio') / 'song.webm'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=60', '-c:a', 'libopus', str(path)],
                   check=True)
    return path


@pytest.fixture
def local_ytdlp(song_file):
    real_popen = subprocess.Popen

    def popen(cmd, **kwargs):
        if 'yt_dlp' in cmd:
            cmd = [sys.executable, '-c', FEEDER, str(song_file)]
        return real_popen(cmd, **kwargs)

    with mock.patch.object(mp.subprocess, 'Popen', popen):
        yield


class FakeVoice:
    """Enough of VoiceClient for AudioPlayer and MusicPlayer; timestamps every packet."""
    def __init__(self, loop):
        self.packets = []
        self.ws = SimpleNamespace(speak=AsyncMock())
        self.client = SimpleNamespace(loop=loop)
        self.guild = GUILD
        self._player = None

    def send_audio_packet(self, data, encode=True):
        self.packets.append(time.perf_counter())

    def is_connected(self):
        return True

    def play(self, source, after=None):
        self._player = AudioPlayer(source, self, after=after)
        self._player.start()

    def is_playing(self):
        return bool(self._player and self._player.is_playing())

    def is_paused(self):
        return bool(self._player and self._player.is_paused())

    def pause(self):
        self._player.pause()

    def resume(self):
        self._player.resume()

    def stop(self):
        if self._player:
            self._player.stop()

    @property
    def source(self):
        return self._player.source if self._player else None

    @source.setter
    def source(self, value):
        self._player.set_source(value)


def steady(timestamps):
    """(average gap, number of bursts) of packet timestamps."""
    gaps = [b - a for a, b in zip(timestamps, timestamps[1:])]
    return sum(gaps) / len(gaps), sum(1 for g in gaps if g < 0.010)


@pytest.fixture
async def setup(bot, local_ytdlp):
    loop = asyncio.get_running_loop()
    bot.loop = loop
    player = MusicPlayer(bot, GUILD, MusicStats(bot.db))
    vc = FakeVoice(loop)
    bot.voice_clients = [vc]
    info = {'webpage_url': 'http://song', 'title': 'Song', 'duration': 60}
    source = player._make_source(info, {'id': 'x'}, 1.0, start=player.START_OFFSET)
    await asyncio.to_thread(source.prime)  # as _start_song does, before play()
    vc.play(discord.PCMVolumeTransformer(source, volume=0.3))
    player.current_source, player.current_video_info, player.current_stream_info = source, info, {'id': 'x'}
    yield player, vc, source
    vc.stop()
    await asyncio.sleep(0.5)


async def test_primed_playback_is_steady(setup):
    player, vc, source = setup
    await asyncio.sleep(3)
    average, bursts = steady(vc.packets)
    assert 0.019 <= average <= 0.0215 and bursts < 3
    assert 3.0 <= source.position <= 4.3  # 1 s start offset + ~3 s played


async def test_live_speed_change(setup):
    player, vc, old = setup
    await asyncio.sleep(2)
    old_ffmpeg, old_ytdlp = old._process, old._ytdlp
    assert await player.change_speed(+1) == 1.25
    swapped_at = time.perf_counter()
    new = player.current_source
    assert vc.source.original is new and vc.source.volume == pytest.approx(0.3)
    assert abs(new.position - old.position) < 0.15          # continues where it was

    await asyncio.sleep(2)
    assert old_ffmpeg.poll() is not None and old_ytdlp.poll() is not None  # old stream cleaned up
    assert vc.is_playing()
    start = new.position
    await asyncio.sleep(2)
    assert 2.2 <= new.position - start <= 2.8               # 1.25x song time per second
    average, bursts = steady([t for t in vc.packets if t > swapped_at + 0.1])
    assert 0.019 <= average <= 0.0215 and bursts < 3

    vc.pause()
    await asyncio.sleep(0.3)
    assert await player.change_speed(-1) == 1.0 and vc.is_paused()
    frozen = player.current_source.position
    await asyncio.sleep(0.5)
    assert player.current_source.position == frozen


async def test_seek_jumps_and_stays_steady(setup):
    player, vc, old = setup
    await asyncio.sleep(1)
    assert await player.seek(40) == 40                     # forward
    swapped_at = time.perf_counter()
    new = player.current_source
    assert new is not old and vc.source.original is new and vc.source.volume == pytest.approx(0.3)
    assert 40 <= new.position < 40.3
    await asyncio.sleep(2)
    assert 41.7 <= new.position <= 42.4                    # plays on at normal speed from there
    average, bursts = steady([t for t in vc.packets if t > swapped_at + 0.1])
    assert 0.019 <= average <= 0.0215 and bursts < 3

    assert await player.seek(5) == 5                       # and back
    assert 5 <= player.current_source.position < 5.3

    vc.pause()
    await asyncio.sleep(0.3)
    assert await player.seek(20) == 20 and vc.is_paused()  # stays paused, at the new spot
    frozen = player.current_source.position
    await asyncio.sleep(0.5)
    assert player.current_source.position == frozen and 20 <= frozen < 20.1
