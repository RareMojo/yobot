"""Songs for the browser player: YouTube lookups and MP3 streams made by the bot.

The browser can't fetch YouTube's audio itself (the stream URLs are tied to the
machine that looked them up), so the bot does what it does for Discord: yt-dlp
downloads, FFmpeg converts, and the result is streamed to the page as MP3. Seeking
starts a new stream at the chosen time (`-ss`), like the Discord player does.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from collections import OrderedDict
from pathlib import Path
from typing import Optional

import yt_dlp

from cogs.Music.music_player import MusicPlayer

CACHE_TTL = 30 * 60      # seconds a lookup is reused (YouTube's stream URLs last hours)
CACHE_SIZE = 64          # lookups kept
CHUNK = 16 * 1024        # bytes per write to the browser
MP3_BITRATE = "160k"


class SongError(Exception):
    """A song that can't be played in the browser, with a message for the user."""


def song_summary(info: dict) -> dict:
    """What the page needs to show and stream a song."""
    return {"title": info.get("title"), "url": info.get("webpage_url"),
            "duration": info.get("duration"), "thumbnail": info.get("thumbnail")}


class SongCache:
    """Recent yt-dlp lookups (sanitized info dicts) by YouTube URL, so seeking and
    replaying don't repeat the seconds-long lookup."""

    def __init__(self):
        self._entries: OrderedDict[str, tuple[float, dict]] = OrderedDict()

    def get(self, url: str) -> Optional[dict]:
        entry = self._entries.get(url)
        if entry is None or time.monotonic() - entry[0] > CACHE_TTL:
            self._entries.pop(url, None)
            return None
        self._entries.move_to_end(url)
        return entry[1]

    def put(self, info: dict) -> None:
        self._entries[info["webpage_url"]] = (time.monotonic(), info)
        self._entries.move_to_end(info["webpage_url"])
        while len(self._entries) > CACHE_SIZE:
            self._entries.popitem(last=False)


def _ydl_opts(cookie_file: Optional[Path]) -> dict:
    opts = {"format": "bestaudio/best", "noplaylist": True, "quiet": True, "retries": 20}
    if cookie_file is not None and cookie_file.is_file():
        opts["cookiefile"] = str(cookie_file)
    return opts


def _lookup(query: str, cookie_file: Optional[Path]) -> dict:
    """Blocking: a search term or YouTube URL -> sanitized info of the first match."""
    query = query.replace("music.", "")
    search = query if MusicPlayer.URL_REGEX.match(query) else f"ytsearch1:{query}"
    with yt_dlp.YoutubeDL(_ydl_opts(cookie_file)) as ydl:
        info = ydl.extract_info(search, download=False)
        if "entries" in info:
            if not info["entries"]:
                raise SongError(f"No results found for: {query}")
            info = info["entries"][0]
        return ydl.sanitize_info(info)


async def resolve(cache: SongCache, query: str, cookie_file: Optional[Path], max_duration: float) -> dict:
    """Looks a song up (or reuses a recent lookup) and checks it can be played."""
    info = cache.get(query) if MusicPlayer.URL_REGEX.match(query) else None
    if info is None:
        try:
            info = await asyncio.to_thread(_lookup, query, cookie_file)
        except SongError:
            raise
        except Exception as e:
            raise SongError(f"YouTube lookup failed: {str(e)[:200]}")
        if not info.get("webpage_url") or not MusicPlayer.URL_REGEX.match(info["webpage_url"]):
            raise SongError("Only YouTube songs can be played.")
        cache.put(info)
    if (info.get("duration") or 0) > max_duration:
        raise SongError("That song is longer than this bot allows.")
    return info


class Mp3Stream:
    """yt-dlp | FFmpeg for one song from `start` seconds, read as MP3 chunks."""

    def __init__(self, info: dict, start: float, cookie_file: Optional[Path], log_file: Optional[Path]):
        self.info, self.start = info, start
        self.cookie_file, self.log_file = cookie_file, log_file
        self._procs: list[asyncio.subprocess.Process] = []
        self._info_file: Optional[str] = None
        self._log = None

    def download_command(self, info_file: str) -> list[str]:
        """yt-dlp writing the song's audio to stdout, reusing the lookup instead of repeating it."""
        cmd = [sys.executable, "-m", "yt_dlp", "-f", "bestaudio/best", "--no-playlist", "-q", "-o", "-"]
        if self.cookie_file is not None and self.cookie_file.is_file():
            cmd += ["--cookies", str(self.cookie_file)]
        return cmd + ["--load-info-json", info_file]

    async def open(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".info.json", delete=False, encoding="utf-8") as f:
            json.dump(self.info, f)
        self._info_file = f.name
        ytdlp = self.download_command(self._info_file)
        ffmpeg = [shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error",
                  "-ss", f"{self.start:.2f}", "-i", "pipe:0", "-vn",
                  "-c:a", "libmp3lame", "-b:a", MP3_BITRATE, "-f", "mp3", "pipe:1"]
        self._log = open(self.log_file, "ab") if self.log_file else None
        if self._log:
            self._log.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} web {self.info.get('webpage_url')}"
                            f" from {self.start:.0f}s\n".encode())
            self._log.flush()
        err = self._log if self._log else asyncio.subprocess.DEVNULL
        read_end, write_end = os.pipe()  # yt-dlp's download goes straight into FFmpeg
        try:
            self._procs.append(await asyncio.create_subprocess_exec(
                *ytdlp, stdin=asyncio.subprocess.DEVNULL, stdout=write_end, stderr=err))
            self._procs.append(await asyncio.create_subprocess_exec(
                *ffmpeg, stdin=read_end, stdout=asyncio.subprocess.PIPE, stderr=err))
        except Exception:
            await self.close()
            raise
        finally:
            os.close(read_end)
            os.close(write_end)

    async def read(self) -> bytes:
        """The next chunk of MP3, or b'' at the end of the song."""
        return await self._procs[-1].stdout.read(CHUNK)

    async def close(self) -> None:
        for proc in self._procs:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
        self._procs.clear()
        if self._info_file:
            try:
                os.remove(self._info_file)
            except OSError:
                pass
            self._info_file = None
        if self._log:
            self._log.close()
            self._log = None
