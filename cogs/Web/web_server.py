"""The aiohttp app behind the music web UI.

Access rules (agreed with the owner):
- Log in with Discord; you see the servers you share with the bot.
- Only members in the bot's voice channel can use the controls.
- When the bot isn't in voice, a member who is in a voice channel can request a
  song and the bot joins *their* channel (like /play).
- Anyone who shares the server can use the browser player: the page plays songs
  itself, streamed as MP3 by the bot (web_audio.py), or listens along to the bot.
Discord playback goes through the MusicPlayer control API.
"""
import asyncio
import collections
import math
import secrets
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit

import discord
from aiohttp import WSMsgType, web

from cogs.Music.music_player import MusicPlayer, QueueItem
from cogs.Web.web_audio import Mp3Stream, SongCache, SongError, song_summary
from cogs.Web.web_audio import resolve as resolve_song
from cogs.Web.auth import SESSION_COOKIE, SESSION_TTL, STATE_COOKIE, STATE_TTL, DiscordOAuth, SessionStore, set_cookie
from utils.logger import log_debug, log_error, log_info

CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "yobot"
MAX_QUERY_LENGTH = 300
RATE_LIMIT = (30, 30.0)  # actions per seconds, per user
MAX_STREAMS = 6           # browser-player MP3 streams at once, in total (each is a download + FFmpeg)
MAX_STREAMS_PER_USER = 2  # per user: a seek or next song briefly overlaps the old stream
REQUEST_ICON = ":satellite: "

KEY_BOT = web.AppKey("bot", object)
KEY_WEB = web.AppKey("web", object)


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class WebState:
    """What the routes share: sessions, OAuth, the live connections, the access rules."""

    def __init__(self, bot, oauth: DiscordOAuth, sessions: SessionStore, music_cog_getter: Callable):
        self.bot = bot
        self.oauth = oauth
        self.sessions = sessions
        self._music_cog = music_cog_getter
        self.sockets: dict[int, set] = collections.defaultdict(set)  # guild id -> {(ws, user_id)}
        self._listening: dict[int, MusicPlayer] = {}
        self._pending: set[int] = set()
        self._actions: dict[int, collections.deque] = collections.defaultdict(collections.deque)
        self._tasks: set[asyncio.Task] = set()
        # Browser player: recent lookups, and open MP3 streams per user and in total.
        self.songs = SongCache()
        self.streams: dict[int, int] = collections.defaultdict(int)
        self.streams_total = 0

    # ---------------------------------------------------------- browser player
    @property
    def cookie_file(self) -> Optional[Path]:
        configs = getattr(self.bot, "configs_dir", None)
        return configs / "cookies.txt" if configs else None

    @property
    def stream_log(self) -> Optional[Path]:
        data = getattr(self.bot, "data_dir", None)
        return data / "logs" / "stream.log" if data else None

    async def lookup(self, query: str) -> dict:
        """A song's yt-dlp info for the browser player (cached), or a 4xx ApiError."""
        try:
            return await resolve_song(self.songs, query, self.cookie_file,
                                      self.bot.config.get("max_media_duration", 3600))
        except SongError as e:
            raise ApiError(422, str(e))

    def stream_info(self, guild, url: str) -> Optional[dict]:
        """The info to stream `url`: the bot's current song in this server (listen along) or a recent lookup."""
        cog = self._music_cog()
        player = cog.music_manager.get(guild.id) if cog is not None else None
        info = getattr(player, "current_video_info", None)
        if info is not None and info.get("webpage_url") == url and player.current_stream_info:
            return player.current_stream_info
        return self.songs.get(url)

    # ---------------------------------------------------------------- lookups
    @property
    def music(self):
        cog = self._music_cog()
        if cog is None:
            raise ApiError(503, "The music module isn't loaded.")
        return cog

    def guild_for(self, user, guild_id: int):
        """(guild, member) for a guild the user shares with the bot, else 404."""
        guild = self.bot.get_guild(guild_id)
        member = guild.get_member(user.id) if guild else None
        if member is None:
            raise ApiError(404, "Server not found.")
        return guild, member

    def visible_guilds(self, user) -> list:
        return [g for g in self.bot.guilds if g.get_member(user.id) is not None]

    def player(self, guild) -> MusicPlayer:
        """The guild's player, with our listener attached (players persist per guild)."""
        player = self.music.music_manager.get_or_create(guild)
        if self._listening.get(guild.id) is not player:
            old = self._listening.get(guild.id)
            if old is not None:
                old.remove_listener(self.on_player_event)
            player.add_listener(self.on_player_event)
            self._listening[guild.id] = player
        return player

    def detach(self) -> None:
        for player in self._listening.values():
            player.remove_listener(self.on_player_event)
        self._listening.clear()

    @staticmethod
    def bot_voice(guild):
        vc = guild.voice_client
        return vc if vc is not None and vc.is_connected() else None

    def access(self, guild, member) -> dict:
        vc = self.bot_voice(guild)
        bot_channel = vc.channel if vc else None
        user_channel = member.voice.channel if member.voice else None
        can_control = bot_channel is not None and user_channel is not None and user_channel.id == bot_channel.id
        can_start = bot_channel is None and user_channel is not None
        return {"bot_channel": bot_channel, "user_channel": user_channel,
                "can_control": can_control, "can_start": can_start, "voice_client": vc}

    def text_channel(self, guild, player: MusicPlayer):
        """Where the player posts its embed: the current player message's channel, or a music channel."""
        if player.player_message is not None:
            return player.player_message.channel
        for channel_id in self.bot.config.get("music_channel_ids", []):
            channel = guild.get_channel(channel_id)
            if channel is not None:
                return channel
        return None

    def run_background(self, coro) -> asyncio.Task:
        """Runs a coroutine after the response is sent, keeping a reference and logging failures."""
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)

        def done(t):
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                log_error(self.bot, f"Web request failed: {t.exception()}")

        task.add_done_callback(done)
        return task

    def check_rate(self, user) -> None:
        limit, window = RATE_LIMIT
        stamps = self._actions[user.id]
        now = time.monotonic()
        while stamps and now - stamps[0] > window:
            stamps.popleft()
        if len(stamps) >= limit:
            raise ApiError(429, "Slow down a little.")
        stamps.append(now)

    # --------------------------------------------------------------- snapshots
    def snapshot(self, guild, member) -> dict:
        player = self.player(guild)
        acc = self.access(guild, member)
        playing = player.now_playing()
        if playing is not None:
            requester = playing["requester"]
            playing["requester"] = getattr(requester, "display_name", None)
            playing["requester_avatar"] = _avatar_url(requester)
        return {
            "guild": {"id": str(guild.id), "name": guild.name,
                      "icon": guild.icon.url if guild.icon else None},
            "bot_channel": _channel_json(acc["bot_channel"]),
            "user_channel": _channel_json(acc["user_channel"]),
            "can_control": acc["can_control"],
            "can_start": acc["can_start"],
            "voice_channels": [_channel_json(c) for c in guild.voice_channels],
            "has_music_channel": self.text_channel(guild, player) is not None,
            "loading": bool(player.is_playing and playing is None),
            "now_playing": playing,
            "queue": [{"query": item.query, "is_url": item.is_url, "speed": item.speed,
                       "requester": getattr(item.requester, "display_name", None),
                       "requester_avatar": _avatar_url(item.requester)}
                      for item in player.queue_snapshot()],
            "volume": int(self.bot.config.get("media_volume", 10)),
            "speeds": list(MusicPlayer.SPEEDS),
            "server_time": time.time(),
        }

    # -------------------------------------------------------------- live push
    def on_player_event(self, event, player, data) -> None:
        self.schedule_push(player.guild.id)

    def schedule_push(self, guild_id: int) -> None:
        """Pushes a fresh snapshot to the guild's sockets, coalescing bursts of events."""
        if not self.sockets.get(guild_id) or guild_id in self._pending:
            return
        self._pending.add(guild_id)
        asyncio.get_running_loop().create_task(self._push(guild_id))

    async def _push(self, guild_id: int) -> None:
        await asyncio.sleep(0.05)
        self._pending.discard(guild_id)
        guild = self.bot.get_guild(guild_id)
        for ws, user_id in list(self.sockets.get(guild_id, ())):
            member = guild.get_member(user_id) if guild else None
            try:
                if member is None:
                    await ws.close()
                    continue
                await ws.send_json({"type": "state", "state": self.snapshot(guild, member)})
            except (ConnectionResetError, RuntimeError):
                self.sockets[guild_id].discard((ws, user_id))
            except Exception as e:
                log_error(self.bot, f"Web push failed: {e}")

    async def close_sockets(self) -> None:
        for conns in list(self.sockets.values()):
            for ws, _ in list(conns):
                await ws.close(code=1001, message=b"Server shutting down")
        self.sockets.clear()


def _avatar_url(user) -> Optional[str]:
    return getattr(getattr(user, "display_avatar", None), "url", None)


def _channel_json(channel) -> Optional[dict]:
    return {"id": str(channel.id), "name": channel.name} if channel is not None else None


# ------------------------------------------------------------------ middleware
def _origin_ok(request: web.Request, state: WebState) -> bool:
    origin = request.headers.get("Origin")
    if origin is None:
        return True
    allowed = {urlsplit(state.oauth.public_url).netloc, request.host}
    return urlsplit(origin).netloc in allowed


@web.middleware
async def guard(request: web.Request, handler):
    """CSRF/origin checks for state-changing requests, JSON errors, security headers."""
    state: WebState = request.app[KEY_WEB]
    try:
        if request.method == "POST":
            if request.headers.get(CSRF_HEADER) != CSRF_VALUE or not _origin_ok(request, state):
                raise ApiError(403, "Cross-site request refused.")
        response = await handler(request)
    except ApiError as e:
        response = web.json_response({"error": e.message}, status=e.status)
    except web.HTTPException as e:
        if not request.path.startswith("/api/"):
            raise
        response = web.json_response({"error": e.reason}, status=e.status)
    if not isinstance(response, web.WebSocketResponse):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self' ws: wss:; frame-ancestors 'none'")
    return response


def current_user(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    user = state.sessions.get(request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise ApiError(401, "Log in with Discord first.")
    return user


# ------------------------------------------------------------------- auth routes
async def login(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    if state.oauth.client_id is None:
        raise web.HTTPServiceUnavailable(text="The bot is still starting; try again in a moment.")
    nonce = secrets.token_urlsafe(24)
    response = web.HTTPFound(state.oauth.authorize_url(nonce))
    set_cookie(response, STATE_COOKIE, nonce, STATE_TTL, state.oauth.secure_cookies)
    raise response


async def callback(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    expected = request.cookies.get(STATE_COOKIE)
    given = request.query.get("state", "")
    code = request.query.get("code")
    if not expected or not secrets.compare_digest(expected, given) or not code:
        raise web.HTTPFound("/")  # cancelled, expired or forged: start over
    user = await state.oauth.fetch_user(code)
    if not state.visible_guilds(user):
        raise web.HTTPForbidden(text="You aren't in any server with this bot.")
    response = web.HTTPFound("/")
    set_cookie(response, SESSION_COOKIE, state.sessions.create(user), SESSION_TTL, state.oauth.secure_cookies)
    response.del_cookie(STATE_COOKIE, path="/")
    log_info(state.bot, f"Web UI login: {user.name} ({user.id})")
    raise response


async def logout(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    state.sessions.delete(request.cookies.get(SESSION_COOKIE))
    response = web.json_response({"ok": True})
    response.del_cookie(SESSION_COOKIE, path="/")
    return response


# -------------------------------------------------------------------- api routes
async def me(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    from cogs.Web.admin import is_admin, is_owner  # admin imports this module
    return web.json_response({"user": user.to_json(), "is_owner": is_owner(state.bot, user),
                              "is_admin": is_admin(state.bot, user)})


async def guilds(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    return web.json_response({"guilds": [
        {"id": str(g.id), "name": g.name, "icon": g.icon.url if g.icon else None}
        for g in state.visible_guilds(user)]})


def _guild_id(request: web.Request) -> int:
    try:
        return int(request.match_info["guild_id"])
    except ValueError:
        raise ApiError(404, "Server not found.")


async def guild_state(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    guild, member = state.guild_for(current_user(request), _guild_id(request))
    return web.json_response(state.snapshot(guild, member))


STATS_TIMEFRAMES = ("week", "month", "year", "all")
HISTORY_PAGE = 50
MAX_SEARCH_LENGTH = 100  # history search text beyond this is cut off


def _person(guild, user_id, stored_name) -> dict:
    """A requester as the page shows them: their current server name and avatar when still a member."""
    member = guild.get_member(user_id) if user_id is not None else None
    avatar = _avatar_url(member)
    return {"id": str(user_id) if user_id is not None else None,
            "name": member.display_name if member else stored_name,
            "avatar": avatar}


def _utc_iso(timestamp: Optional[str]) -> Optional[str]:
    return f"{timestamp.replace(' ', 'T')}Z" if timestamp else None


def _flag(request: web.Request, name: str) -> bool:
    return request.query.get(name) in ("1", "true")


async def history(request: web.Request):
    """Song requests, newest first: ?before=<id> pages back, ?mine=1 limits to you,
    ?q=<words> keeps titles containing every word. Browser-player plays are left out
    unless ?browser=1."""
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    guild, member = state.guild_for(user, _guild_id(request))
    try:
        before = int(request.query["before"]) if "before" in request.query else None
    except ValueError:
        raise ApiError(400, "Bad page.")
    search = request.query.get("q", "")[:MAX_SEARCH_LENGTH]
    rows = await state.music.stats.history(guild.id, HISTORY_PAGE + 1, before,
                                           member.id if _flag(request, "mine") else None, viewer_id=member.id,
                                           search=search, include_web=_flag(request, "browser"))
    items = [{"id": row["id"], "title": row["title"], "url": row["url"], "speed": row["speed"] or 1.0,
              "duration": row["duration"], "played_at": _utc_iso(row["timestamp"]), "liked": row["liked"],
              "requester": _person(guild, row["user_id"], row["user_name"]), "source": row["source"]}
             for row in rows[:HISTORY_PAGE]]
    return web.json_response({"items": items, "more": len(rows) > HISTORY_PAGE})


async def like_history(request: web.Request):
    """Toggles your like on a history entry's song. Any member who shares the server may like."""
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    guild, member = state.guild_for(user, _guild_id(request))
    try:
        entry_id = int(request.match_info["entry_id"])
    except ValueError:
        raise ApiError(404, "No such song in the history.")
    state.check_rate(user)
    liked = await state.music.stats.toggle_like(guild.id, entry_id, member)
    if liked is None:
        raise ApiError(404, "No such song in the history.")
    return web.json_response({"ok": True, "liked": liked})


async def stats(request: web.Request):
    """Totals, top songs/likes/skips, top listeners and activity for ?timeframe= and ?mine=1."""
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    guild, member = state.guild_for(user, _guild_id(request))
    timeframe = request.query.get("timeframe", "month")
    if timeframe not in STATS_TIMEFRAMES:
        raise ApiError(400, "Unknown timeframe.")
    user_id = member.id if _flag(request, "mine") else None
    music_stats = state.music.stats
    summary, songs, liked, skipped, listeners, activity = await asyncio.gather(
        music_stats.summary(guild.id, timeframe, user_id),
        music_stats.top_songs(guild.id, "request", timeframe, user_id),
        music_stats.top_songs(guild.id, "like", timeframe, user_id, limit=5),
        music_stats.top_songs(guild.id, "skip", timeframe, user_id, limit=5),
        music_stats.top_listeners(guild.id, timeframe) if user_id is None else asyncio.sleep(0, []),
        music_stats.activity(guild.id, timeframe, user_id))
    return web.json_response({
        "timeframe": timeframe,
        "summary": summary,
        "top_songs": songs,
        "most_liked": liked,
        "most_skipped": skipped,
        "top_listeners": [{**_person(guild, row["user_id"], row["user_name"]),
                           "count": row["count"], "listening_seconds": row["listening_seconds"]}
                          for row in listeners],
        "activity_utc": activity,
    })


async def _body(request: web.Request) -> dict:
    if not request.can_read_body:
        return {}
    try:
        body = await request.json()
    except ValueError:
        raise ApiError(400, "Expected a JSON body.")
    if not isinstance(body, dict):
        raise ApiError(400, "Expected a JSON object.")
    return body


async def action(request: web.Request):
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    guild, member = state.guild_for(user, _guild_id(request))
    name = request.match_info["action"]
    if name not in ACTIONS:
        raise ApiError(404, "Unknown action.")
    state.check_rate(user)
    body = await _body(request)
    player = state.player(guild)
    acc = state.access(guild, member)
    if name != "play" and not acc["can_control"]:
        raise ApiError(403, "Join the bot's voice channel to use the controls.")
    result = await ACTIONS[name](state, guild, member, player, acc, body)
    log_debug(state.bot, f"Web action {name} by {member.display_name} in {guild.name}")
    state.schedule_push(guild.id)
    return web.json_response({"ok": True, **(result or {})})


async def _play(state, guild, member, player, acc, body):
    query = body.get("query")
    speed = body.get("speed", 1.0)
    if not isinstance(query, str) or not query.strip():
        raise ApiError(400, "Enter a song name or URL.")
    query = query.strip()
    if len(query) > MAX_QUERY_LENGTH:
        raise ApiError(400, f"Keep it under {MAX_QUERY_LENGTH} characters.")
    if speed not in MusicPlayer.SPEEDS:
        raise ApiError(400, "Unknown speed.")
    if not (acc["can_control"] or acc["can_start"]):
        if acc["user_channel"] is None:
            raise ApiError(403, "Join a voice channel first.")
        raise ApiError(403, "The bot is in another voice channel; join it to add songs.")
    channel = state.text_channel(guild, player)
    if channel is None:
        raise ApiError(409, "This server has no music text channel configured.")
    if len(player.queue) >= player.MAX_QUEUE:
        raise ApiError(409, f"The queue is full ({player.MAX_QUEUE} songs).")

    voice_client = acc["voice_client"]
    if voice_client is None:
        try:
            voice_client = await acc["user_channel"].connect()
        except (discord.ClientException, discord.Forbidden, asyncio.TimeoutError) as e:
            raise ApiError(409, f"Couldn't join your voice channel: {e}")

    speed_note = f" at {speed}x" if speed != 1.0 else ""
    try:
        await channel.send(f"{REQUEST_ICON} **Song Requested** from the web by {member.display_name}{speed_note}\n{query}")
    except discord.HTTPException:
        pass  # the request still plays
    # play() can take a while (lookup, buffering); answer the browser right away.
    result = "queued" if player.is_playing else "started"
    state.run_background(player.play(QueueItem(query, float(speed), member, channel), voice_client))
    return {"result": result}


async def _pause(state, guild, member, player, acc, body):
    return {"changed": player.pause()}


async def _resume(state, guild, member, player, acc, body):
    return {"changed": player.resume()}


async def _skip(state, guild, member, player, acc, body):
    return {"changed": await player.skip(member)}


async def _stop(state, guild, member, player, acc, body):
    return {"changed": await player.stop()}


async def _clear(state, guild, member, player, acc, body):
    player.clear_queue()


async def _replay(state, guild, member, player, acc, body):
    if not player.replay_current(member, state.text_channel(guild, player)):
        raise ApiError(409, "Nothing to replay.")


async def _like(state, guild, member, player, acc, body):
    if not await player.like(member):
        raise ApiError(409, "Nothing is playing.")


async def _volume(state, guild, member, player, acc, body):
    volume = body.get("volume")
    if not isinstance(volume, int) or isinstance(volume, bool) or not 0 <= volume <= 100:
        raise ApiError(400, "Volume must be a whole number from 0 to 100.")
    player.set_volume(volume)


async def _speed(state, guild, member, player, acc, body):
    step = body.get("step")
    if step not in (-1, 1):
        raise ApiError(400, "Step must be -1 or 1.")
    if player.current_video_info is None:
        raise ApiError(409, "Nothing is playing.")
    speed = player.current_playback_speed
    if (step < 0 and speed <= MusicPlayer.SPEEDS[0]) or (step > 0 and speed >= MusicPlayer.SPEEDS[-1]):
        raise ApiError(409, f"Already at the {'slowest' if step < 0 else 'fastest'} speed.")
    new_speed = await player.change_speed(step)
    if new_speed is None:
        raise ApiError(409, "Couldn't change the speed.")
    return {"speed": new_speed}


async def _seek(state, guild, member, player, acc, body):
    position = body.get("position")
    if not isinstance(position, (int, float)) or isinstance(position, bool) \
            or not math.isfinite(position) or position < 0:
        raise ApiError(400, "Position must be a number of seconds.")
    if player.current_video_info is None:
        raise ApiError(409, "Nothing is playing.")
    new_position = await player.seek(position)
    if new_position is None:
        raise ApiError(409, "Couldn't jump there. Try again in a moment.")
    return {"position": new_position}


ACTIONS = {"play": _play, "pause": _pause, "resume": _resume, "skip": _skip, "stop": _stop,
           "clear": _clear, "replay": _replay, "like": _like, "volume": _volume, "speed": _speed,
           "seek": _seek}


# ------------------------------------------------------------ browser player
def _query(body: dict) -> str:
    query = body.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ApiError(400, "Enter a song name or URL.")
    query = query.strip()
    if len(query) > MAX_QUERY_LENGTH:
        raise ApiError(400, f"Keep it under {MAX_QUERY_LENGTH} characters.")
    return query


async def find_song(request: web.Request):
    """Looks a song up for the browser player: {query} -> title, url, duration, thumbnail."""
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    state.guild_for(user, _guild_id(request))
    state.check_rate(user)
    info = await state.lookup(_query(await _body(request)))
    return web.json_response(song_summary(info))


async def listen(request: web.Request):
    """The song at ?url= as an MP3 stream from ?t= seconds, for the browser player.

    Only YouTube URLs: either the song the bot is playing in this server (listen along)
    or one the page looked up. Streams are limited per user and in total, since each
    one is a download and an FFmpeg process on the bot's machine.
    """
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    guild, _member = state.guild_for(user, _guild_id(request))
    url = request.query.get("url", "")
    if not MusicPlayer.URL_REGEX.match(url):
        raise ApiError(400, "Only YouTube songs can be played.")
    try:
        start = float(request.query.get("t", "0"))
    except ValueError:
        raise ApiError(400, "Bad start time.")
    if not math.isfinite(start) or start < 0:
        raise ApiError(400, "Bad start time.")
    state.check_rate(user)
    if state.streams_total >= MAX_STREAMS or state.streams[user.id] >= MAX_STREAMS_PER_USER:
        raise ApiError(429, "Too many songs are streaming right now. Try again in a moment.")
    info = state.stream_info(guild, url) or await state.lookup(url)
    duration = info.get("duration") or 0
    if duration:
        start = min(start, max(0.0, duration - MusicPlayer.SEEK_END_MARGIN))

    state.streams[user.id] += 1
    state.streams_total += 1
    stream = Mp3Stream(info, start, state.cookie_file, state.stream_log)
    response = web.StreamResponse(headers={"Content-Type": "audio/mpeg", "Cache-Control": "no-store",
                                           "X-Content-Type-Options": "nosniff"})
    try:
        await stream.open()
        await response.prepare(request)
        while chunk := await stream.read():
            await response.write(chunk)
        await response.write_eof()
    except ConnectionError:
        pass  # the page stopped listening (pause, seek, next song, closed tab)
    finally:
        await stream.close()
        state.streams[user.id] -= 1
        state.streams_total -= 1
    return response


async def record_web_play(request: web.Request):
    """Records a song the browser player started, as a 'web' play in the history: {url, speed}."""
    state: WebState = request.app[KEY_WEB]
    user = current_user(request)
    guild, member = state.guild_for(user, _guild_id(request))
    state.check_rate(user)
    body = await _body(request)
    speed = body.get("speed", 1.0)
    if speed not in MusicPlayer.SPEEDS:
        raise ApiError(400, "Unknown speed.")
    info = state.songs.get(body.get("url") or "")
    if info is None:
        raise ApiError(409, "Look the song up first.")
    entry_id = await state.music.stats.record(guild.id, member, info, float(speed), "request", source="web")
    return web.json_response({"ok": True, "id": entry_id})


async def events(request: web.Request):
    """WebSocket: a state snapshot now and after every change."""
    state: WebState = request.app[KEY_WEB]
    if not _origin_ok(request, state):
        raise ApiError(403, "Cross-site connection refused.")
    user = current_user(request)
    guild, member = state.guild_for(user, _guild_id(request))
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    entry = (ws, user.id)
    state.sockets[guild.id].add(entry)
    try:
        await ws.send_json({"type": "state", "state": state.snapshot(guild, member)})
        async for msg in ws:
            if msg.type == WSMsgType.TEXT and msg.data == "refresh":
                state.schedule_push(guild.id)
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        state.sockets[guild.id].discard(entry)
    return ws


# ---------------------------------------------------------------------- static
def _static_routes(app: web.Application, dist: Path) -> None:
    index = dist / "index.html"

    async def index_page(request):
        if not index.exists():
            return web.Response(text="The web UI isn't built yet: run `npm install` and `npm run build` in web/.",
                                content_type="text/plain")
        return web.FileResponse(index, headers={"Cache-Control": "no-cache"})

    app.router.add_get("/", index_page)
    if (dist / "assets").is_dir():
        app.router.add_static("/assets", dist / "assets")
    # Top-level files from web/public (favicon, logo), fixed when the server starts.
    if dist.is_dir():
        for path in dist.iterdir():
            if path.is_file() and path.name != "index.html":
                async def static_file(request, f=path):
                    return web.FileResponse(f, headers={"Cache-Control": "max-age=3600"})
                app.router.add_get(f"/{path.name}", static_file)


def create_app(bot, oauth: DiscordOAuth, sessions: SessionStore, music_cog_getter: Callable,
               dist: Path) -> web.Application:
    app = web.Application(middlewares=[guard], client_max_size=16 * 1024)
    state = WebState(bot, oauth, sessions, music_cog_getter)
    app[KEY_BOT] = bot
    app[KEY_WEB] = state
    app.router.add_get("/auth/login", login)
    app.router.add_get("/auth/callback", callback)
    app.router.add_post("/auth/logout", logout)
    app.router.add_get("/api/me", me)
    app.router.add_get("/api/guilds", guilds)
    app.router.add_get("/api/guilds/{guild_id}", guild_state)
    app.router.add_get("/api/guilds/{guild_id}/ws", events)
    app.router.add_get("/api/guilds/{guild_id}/history", history)
    app.router.add_get("/api/guilds/{guild_id}/stats", stats)
    app.router.add_post("/api/guilds/{guild_id}/history/{entry_id}/like", like_history)
    app.router.add_post("/api/guilds/{guild_id}/songs", find_song)
    app.router.add_get("/api/guilds/{guild_id}/listen", listen)
    app.router.add_post("/api/guilds/{guild_id}/web-plays", record_web_play)
    app.router.add_post("/api/guilds/{guild_id}/{action}", action)
    from cogs.Web.admin import add_admin_routes  # imports this module, so not at the top
    add_admin_routes(app, bot)
    _static_routes(app, dist)

    async def on_shutdown(app):
        await state.close_sockets()
        state.detach()

    app.on_shutdown.append(on_shutdown)
    return app
