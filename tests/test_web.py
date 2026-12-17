"""The music web UI backend: auth, access rules, actions and live updates, with fakes."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from aiohttp.test_utils import TestClient, TestServer

from cogs.Music.music_player import QueueItem
from cogs.Music.music_stats import MusicStats
from cogs.Web import web_cog, web_server
from cogs.Web.auth import SESSION_COOKIE, STATE_COOKIE, DiscordOAuth, SessionStore, WebUser

PUBLIC = "https://music.example.com"
CSRF = {"X-Requested-With": "yobot"}


class FakeVoiceChannel(SimpleNamespace):
    pass


def make_guild(guild_id=1, name="Test Guild"):
    guild = SimpleNamespace(id=guild_id, name=name, icon=None, members={}, voice_client=None, text={})
    guild.get_member = guild.members.get
    guild.get_channel = guild.text.get
    guild.voice_channels = [FakeVoiceChannel(id=100 + i, name=f"voice{i}", guild=guild) for i in range(2)]
    for vchannel in guild.voice_channels:
        vchannel.connect = AsyncMock(side_effect=lambda ch=vchannel: connect(guild, ch))
    guild.text[42] = SimpleNamespace(id=42, name="music", send=AsyncMock())
    return guild


def connect(guild, channel):
    guild.voice_client = SimpleNamespace(channel=channel, is_connected=lambda: True)
    return guild.voice_client


def add_member(guild, user_id=7, name="Alice", channel=None):
    member = SimpleNamespace(id=user_id, display_name=name,
                             voice=SimpleNamespace(channel=channel) if channel else None)
    guild.members[user_id] = member
    return member


class FakePlayer:
    SPEEDS = (0.75, 1.0, 1.25)
    MAX_QUEUE = 100

    def __init__(self, guild):
        self.guild = guild
        self.queue = []
        self.is_playing = False
        self.player_message = None
        self.current_video_info = None
        self.current_playback_speed = 1.0
        self.listeners = []
        self.play = AsyncMock(return_value="started")
        self.skip = AsyncMock(return_value=True)
        self.stop = AsyncMock(return_value=True)
        self.like = AsyncMock(return_value=True)
        self.change_speed = AsyncMock(return_value=1.25)
        self.seek = AsyncMock(return_value=42.0)
        self.pause = MagicMock(return_value=True)
        self.resume = MagicMock(return_value=True)
        self.set_volume = MagicMock()
        self.clear_queue = MagicMock()
        self.replay_current = MagicMock(return_value=True)

    def add_listener(self, cb):
        self.listeners.append(cb)

    def remove_listener(self, cb):
        self.listeners.remove(cb)

    def emit(self, event):
        for cb in self.listeners:
            cb(event, self, {})

    def queue_snapshot(self):
        return list(self.queue)

    def now_playing(self):
        if self.current_video_info is None:
            return None
        return {"title": "Song", "url": "u", "duration": 100, "thumbnail": None, "position": 5.0,
                "speed": self.current_playback_speed, "paused": False, "requester": self.requester}


class FakeManager:
    def __init__(self):
        self.players = {}

    def get_or_create(self, guild):
        return self.players.setdefault(guild.id, FakePlayer(guild))

    def get(self, guild_id):
        return self.players.get(guild_id)


@pytest.fixture
async def env(bot):
    guild, other = make_guild(1), make_guild(2, "Other")
    bot.guilds = [guild, other]
    bot.get_guild = {g.id: g for g in bot.guilds}.get
    bot.config["music_channel_ids"] = [42]
    manager = FakeManager()
    music_cog = SimpleNamespace(music_manager=manager, stats=MusicStats(bot.db))
    sessions = SessionStore()
    oauth = DiscordOAuth(lambda: 555, "secret", PUBLIC)
    app = web_server.create_app(bot, oauth, sessions, lambda: music_cog, bot.data_dir / "nodist")
    client = TestClient(TestServer(app))
    await client.start_server()
    member = add_member(guild)
    sid = sessions.create(WebUser(id=member.id, name="Alice", avatar=None))
    env = SimpleNamespace(client=client, guild=guild, other=other, member=member, manager=manager, stats=music_cog.stats,
                          sessions=sessions, oauth=oauth, app=app, bot=bot,
                          cookies={"Cookie": f"{SESSION_COOKIE}={sid}"})
    yield env
    await client.close()


def player_of(env):
    return env.manager.get_or_create(env.guild)


async def post(env, action, body=None, headers=None):
    hdrs = {**env.cookies, **CSRF, **(headers or {})}
    return await env.client.post(f"/api/guilds/{env.guild.id}/{action}", json=body, headers=hdrs)


def put_bot_in_voice(env, channel_index=0):
    return connect(env.guild, env.guild.voice_channels[channel_index])


# ----------------------------------------------------------------------- auth
async def test_api_requires_login(env):
    for path in ("/api/me", "/api/guilds", f"/api/guilds/{env.guild.id}"):
        resp = await env.client.get(path)
        assert resp.status == 401
    resp = await env.client.post(f"/api/guilds/{env.guild.id}/pause", headers=CSRF)
    assert resp.status == 401


async def test_me_and_guilds_show_only_shared_servers(env):
    resp = await env.client.get("/api/me", headers=env.cookies)
    assert (await resp.json())["user"]["name"] == "Alice"
    resp = await env.client.get("/api/guilds", headers=env.cookies)
    assert [g["name"] for g in (await resp.json())["guilds"]] == ["Test Guild"]
    resp = await env.client.get(f"/api/guilds/{env.other.id}", headers=env.cookies)
    assert resp.status == 404


async def test_post_needs_csrf_header_and_same_origin(env):
    put_bot_in_voice(env)
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[0])
    resp = await env.client.post(f"/api/guilds/{env.guild.id}/pause", headers=env.cookies)
    assert resp.status == 403
    resp = await post(env, "pause", headers={"Origin": "https://evil.example"})
    assert resp.status == 403
    resp = await post(env, "pause", headers={"Origin": PUBLIC})
    assert resp.status == 200


async def test_login_redirects_with_state_and_callback_checks_it(env, monkeypatch):
    resp = await env.client.get("/auth/login", allow_redirects=False)
    assert resp.status == 302
    target = urlsplit(resp.headers["Location"])
    params = parse_qs(target.query)
    assert target.netloc == "discord.com" and params["client_id"] == ["555"]
    assert params["redirect_uri"] == [f"{PUBLIC}/auth/callback"] and params["scope"] == ["identify"]
    state = params["state"][0]
    assert resp.cookies[STATE_COOKIE].value == state

    # forged state: no session
    resp = await env.client.get("/auth/callback?code=c&state=wrong", allow_redirects=False,
                                headers={"Cookie": f"{STATE_COOKIE}={state}"})
    assert resp.status == 302 and SESSION_COOKIE not in resp.cookies

    monkeypatch.setattr(env.oauth, "fetch_user", AsyncMock(return_value=WebUser(id=7, name="Alice", avatar=None)))
    resp = await env.client.get(f"/auth/callback?code=c&state={state}", allow_redirects=False,
                                headers={"Cookie": f"{STATE_COOKIE}={state}"})
    assert resp.status == 302 and resp.headers["Location"] == "/"
    cookie = resp.cookies[SESSION_COOKIE]
    assert cookie["httponly"] and cookie["secure"] and cookie["samesite"] == "Lax"
    assert env.sessions.get(cookie.value).id == 7


async def test_callback_refuses_users_without_a_shared_server(env, monkeypatch):
    monkeypatch.setattr(env.oauth, "fetch_user", AsyncMock(return_value=WebUser(id=99, name="Eve", avatar=None)))
    resp = await env.client.get("/auth/callback?code=c&state=s", allow_redirects=False,
                                headers={"Cookie": f"{STATE_COOKIE}=s"})
    assert resp.status == 403


async def test_logout_ends_the_session(env):
    resp = await env.client.post("/auth/logout", headers={**env.cookies, **CSRF})
    assert resp.status == 200
    assert (await env.client.get("/api/me", headers=env.cookies)).status == 401


# ------------------------------------------------------------- access rules
async def test_controls_need_the_bots_voice_channel(env):
    resp = await post(env, "pause")
    assert resp.status == 403  # bot not in voice
    put_bot_in_voice(env, 0)
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[1])
    resp = await post(env, "pause")
    assert resp.status == 403  # user in another channel
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[0])
    resp = await post(env, "pause")
    assert resp.status == 200 and player_of(env).pause.called


async def test_snapshot_reports_access(env):
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[1])
    data = await (await env.client.get(f"/api/guilds/{env.guild.id}", headers=env.cookies)).json()
    assert data["can_start"] and not data["can_control"] and data["bot_channel"] is None
    assert data["user_channel"]["name"] == "voice1" and len(data["voice_channels"]) == 2
    put_bot_in_voice(env, 1)
    player = player_of(env)
    player.current_video_info = {"title": "Song"}
    player.requester = env.member
    player.queue.append(QueueItem("next song", 1.25, env.member, None))
    data = await (await env.client.get(f"/api/guilds/{env.guild.id}", headers=env.cookies)).json()
    assert data["can_control"] and not data["can_start"]
    assert data["now_playing"]["requester"] == "Alice" and data["now_playing"]["position"] == 5.0
    assert data["queue"] == [{"query": "next song", "is_url": False, "speed": 1.25, "requester": "Alice",
                              "requester_avatar": None}]


async def test_play_when_idle_joins_the_users_channel(env):
    channel = env.guild.voice_channels[1]
    env.member.voice = SimpleNamespace(channel=channel)
    resp = await post(env, "play", {"query": "never gonna", "speed": 0.75})
    assert resp.status == 200 and (await resp.json())["result"] == "started"
    await asyncio.sleep(0)
    channel.connect.assert_awaited_once()
    item, vc = player_of(env).play.await_args.args
    assert item.query == "never gonna" and item.speed == 0.75
    assert item.requester is env.member and item.channel is env.guild.text[42]
    assert vc is env.guild.voice_client
    assert "from the web by Alice" in env.guild.text[42].send.await_args.args[0]


async def test_play_rules(env):
    resp = await post(env, "play", {"query": "x"})
    assert resp.status == 403 and "Join a voice channel" in (await resp.json())["error"]
    put_bot_in_voice(env, 0)
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[1])
    resp = await post(env, "play", {"query": "x"})
    assert resp.status == 403 and "another voice channel" in (await resp.json())["error"]
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[0])
    for body in ({"query": ""}, {"query": "x" * 301}, {"query": "x", "speed": 2}, {}):
        assert (await post(env, "play", body)).status == 400
    env.bot.config["music_channel_ids"] = []
    assert (await post(env, "play", {"query": "x"})).status == 409


async def test_control_actions_call_the_player(env):
    put_bot_in_voice(env)
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[0])
    player = player_of(env)
    player.current_video_info = {"title": "Song"}
    for action in ("resume", "skip", "stop", "clear", "replay", "like"):
        assert (await post(env, action)).status == 200, action
    player.skip.assert_awaited_once_with(env.member)
    player.like.assert_awaited_once_with(env.member)
    player.replay_current.assert_called_once_with(env.member, env.guild.text[42])
    assert player.stop.awaited and player.clear_queue.called
    assert (await post(env, "nope")).status == 404


async def test_volume_and_speed_validation(env):
    put_bot_in_voice(env)
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[0])
    player = player_of(env)
    for bad in (101, -1, "50", 5.5, True):
        assert (await post(env, "volume", {"volume": bad})).status == 400
    assert (await post(env, "volume", {"volume": 50})).status == 200
    player.set_volume.assert_called_once_with(50)

    assert (await post(env, "speed", {"step": 1})).status == 409  # nothing playing
    player.current_video_info = {"title": "Song"}
    assert (await post(env, "speed", {"step": 2})).status == 400
    resp = await post(env, "speed", {"step": 1})
    assert (await resp.json())["speed"] == 1.25
    player.current_playback_speed = 1.25
    resp = await post(env, "speed", {"step": 1})
    assert resp.status == 409 and "fastest" in (await resp.json())["error"]


async def test_seek(env):
    put_bot_in_voice(env)
    player = player_of(env)
    player.current_video_info = {"title": "Song"}
    assert (await post(env, "seek", {"position": 42})).status == 403  # not in the bot's channel
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[0])
    for bad in (-1, "42", True, None, float("nan"), float("inf")):
        assert (await post(env, "seek", {"position": bad})).status == 400, bad
    resp = await post(env, "seek", {"position": 41.5})
    assert resp.status == 200 and (await resp.json())["position"] == 42.0
    player.seek.assert_awaited_once_with(41.5)
    player.seek.return_value = None
    assert (await post(env, "seek", {"position": 10})).status == 409  # busy or nothing there
    player.current_video_info = None
    assert (await post(env, "seek", {"position": 10})).status == 409  # nothing playing


async def test_rate_limit(env, monkeypatch):
    monkeypatch.setattr(web_server, "RATE_LIMIT", (3, 60.0))
    put_bot_in_voice(env)
    env.member.voice = SimpleNamespace(channel=env.guild.voice_channels[0])
    statuses = [(await post(env, "pause")).status for _ in range(4)]
    assert statuses == [200, 200, 200, 429]


# --------------------------------------------------------------- live updates
async def test_websocket_pushes_state_on_player_events(env):
    ws = await env.client.ws_connect(f"/api/guilds/{env.guild.id}/ws", headers=env.cookies)
    first = await ws.receive_json(timeout=2)
    assert first["type"] == "state" and first["state"]["now_playing"] is None
    player = player_of(env)
    player.current_video_info = {"title": "Song"}
    player.requester = env.member
    player.emit("track_start")
    player.emit("queue_change")  # coalesced with the first
    second = await ws.receive_json(timeout=2)
    assert second["state"]["now_playing"]["title"] == "Song"
    with pytest.raises(asyncio.TimeoutError):
        await ws.receive_json(timeout=0.3)
    await ws.close()


async def test_websocket_rejects_strangers(env):
    resp = await env.client.get(f"/api/guilds/{env.guild.id}/ws")
    assert resp.status == 401
    resp = await env.client.get(f"/api/guilds/{env.guild.id}/ws",
                                headers={**env.cookies, "Origin": "https://evil.example"})
    assert resp.status == 403


async def test_index_without_build_and_security_headers(env):
    resp = await env.client.get("/")
    assert "npm run build" in await resp.text()
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in resp.headers["Content-Security-Policy"]


# ------------------------------------------------------------------- the cog
async def test_cog_stays_off_unless_enabled_and_configured(bot, monkeypatch):
    cog = web_cog.WebCog(bot)
    await cog.cog_load()
    assert cog.runner is None  # web_enabled missing
    bot.config["web_enabled"] = True
    monkeypatch.delenv("DISCORD_CLIENT_SECRET", raising=False)
    await cog.cog_load()
    assert cog.runner is None


async def test_cog_serves_and_shuts_down(bot, monkeypatch, unused_tcp_port):
    bot.config.update(web_enabled=True, web_port=unused_tcp_port)
    bot.application_id = 555
    bot.get_cog = lambda name: None
    monkeypatch.setenv("DISCORD_CLIENT_SECRET", "s")
    cog = web_cog.WebCog(bot)
    await cog.cog_load()
    try:
        assert cog.runner is not None
        reader, writer = await asyncio.open_connection("127.0.0.1", unused_tcp_port)
        writer.write(b"GET /api/me HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        assert b"401" in (await reader.readline())
        writer.close()
    finally:
        await cog.cog_unload()
    assert cog.runner is None


# ------------------------------------------------------------ history / stats
async def seed(env, plays=3):
    bob = SimpleNamespace(id=8, display_name="Bob (old name)")
    env.guild.members[8] = SimpleNamespace(id=8, display_name="Bob", voice=None,
                                           display_avatar=SimpleNamespace(url="https://cdn/bob.png"))
    for i in range(plays):
        await env.stats.record(env.guild.id, env.member, {"title": f"Song {i}", "webpage_url": f"u{i}", "duration": 120},
                               1.0, "request")
    await env.stats.record(env.guild.id, bob, {"title": "Slow one", "webpage_url": "slow", "duration": 90}, 0.75, "request")
    await env.stats.record(env.guild.id, bob, {"title": "Song 0", "webpage_url": "u0", "duration": 120}, 1.0, "like")
    await env.stats.record(env.guild.id, env.member, {"title": "Other server", "webpage_url": "x"}, 1.0, "request")
    env.bot.db.execute("UPDATE music_actions SET guild_id = 2 WHERE media_url = 'x'")


async def test_history_pages_and_filters(env, monkeypatch):
    await seed(env)
    monkeypatch.setattr(web_server, "HISTORY_PAGE", 2)
    url = f"/api/guilds/{env.guild.id}/history"
    page = await (await env.client.get(url, headers=env.cookies)).json()
    assert [i["title"] for i in page["items"]] == ["Slow one", "Song 2"] and page["more"]
    first = page["items"][0]
    assert first["speed"] == 0.75 and first["played_at"].endswith("Z")
    assert first["requester"] == {"id": "8", "name": "Bob", "avatar": "https://cdn/bob.png"}
    page = await (await env.client.get(f"{url}?before={page['items'][-1]['id']}", headers=env.cookies)).json()
    assert [i["title"] for i in page["items"]] == ["Song 1", "Song 0"] and not page["more"]
    mine = await (await env.client.get(f"{url}?mine=1", headers=env.cookies)).json()
    assert all(i["requester"]["name"] == "Alice" for i in mine["items"])
    assert (await env.client.get(f"{url}?before=abc", headers=env.cookies)).status == 400
    assert (await env.client.get(url)).status == 401
    assert (await env.client.get(f"/api/guilds/{env.other.id}/history", headers=env.cookies)).status == 404


async def test_history_search(env):
    await seed(env)
    await env.stats.record(env.guild.id, env.member, {"title": "100% Pure_Lofi", "webpage_url": "p"}, 1.0, "request")
    url = f"/api/guilds/{env.guild.id}/history"

    async def titles(query: str) -> list[str]:
        page = await (await env.client.get(url, params={"q": query}, headers=env.cookies)).json()
        return [i["title"] for i in page["items"]]

    assert await titles("song") == ["Song 2", "Song 1", "Song 0"]  # case doesn't matter
    assert await titles("  one   SLOW ") == ["Slow one"]  # every word, any order
    assert await titles("100%") == ["100% Pure_Lofi"] and await titles("%") == ["100% Pure_Lofi"]
    assert await titles("g_0") == [] and await titles("pure_lofi") == ["100% Pure_Lofi"]  # _ isn't a wildcard
    assert await titles("other server") == []  # another guild's songs stay out
    assert await titles("") == ["100% Pure_Lofi", "Slow one", "Song 2", "Song 1", "Song 0"]
    mine = await (await env.client.get(url, params={"q": "o", "mine": "1"}, headers=env.cookies)).json()
    assert [i["title"] for i in mine["items"]] == ["100% Pure_Lofi", "Song 2", "Song 1", "Song 0"]


async def test_stats(env):
    await seed(env)
    url = f"/api/guilds/{env.guild.id}/stats"
    data = await (await env.client.get(f"{url}?timeframe=all", headers=env.cookies)).json()
    assert data["summary"] == {"plays": 4, "listening_seconds": 480, "songs": 4, "listeners": 2,
                               "likes": 1, "skips": 0}
    assert data["most_liked"] == [{"title": "Song 0", "url": "u0", "count": 1}]
    assert [(p["name"], p["count"]) for p in data["top_listeners"]] == [("Alice", 3), ("Bob", 1)]
    assert sum(cell[2] for cell in data["activity_utc"]) == 4
    mine = await (await env.client.get(f"{url}?timeframe=week&mine=1", headers=env.cookies)).json()
    assert mine["summary"]["plays"] == 3 and mine["top_listeners"] == []
    assert (await env.client.get(f"{url}?timeframe=today", headers=env.cookies)).status == 400


async def test_history_like_toggles(env):
    await seed(env)
    url = f"/api/guilds/{env.guild.id}/history"
    items = (await (await env.client.get(url, headers=env.cookies)).json())["items"]
    song0 = next(i for i in items if i["title"] == "Song 0")
    assert song0["liked"] is False  # Bob liked it, not Alice
    like = f"{url}/{song0['id']}/like"
    resp = await env.client.post(like, headers={**env.cookies, **CSRF})
    assert (await resp.json())["liked"] is True
    items = (await (await env.client.get(url, headers=env.cookies)).json())["items"]
    assert next(i for i in items if i["title"] == "Song 0")["liked"] is True
    stats = await (await env.client.get(f"/api/guilds/{env.guild.id}/stats?timeframe=all", headers=env.cookies)).json()
    assert stats["summary"]["likes"] == 2
    resp = await env.client.post(like, headers={**env.cookies, **CSRF})
    assert (await resp.json())["liked"] is False
    stats = await (await env.client.get(f"/api/guilds/{env.guild.id}/stats?timeframe=all", headers=env.cookies)).json()
    assert stats["summary"]["likes"] == 1  # Bob's like stays
    assert (await env.client.post(f"{url}/99999/like", headers={**env.cookies, **CSRF})).status == 404
    assert (await env.client.post(like, headers=env.cookies)).status == 403  # no CSRF header


async def test_serves_built_files(bot, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>x</title>")
    (dist / "yobot.png").write_bytes(b"png")
    (dist / "assets" / "app.js").write_text("js")
    app = web_server.create_app(bot, DiscordOAuth(lambda: 1, "s", PUBLIC), SessionStore(), lambda: None, dist)
    async with TestClient(TestServer(app)) as client:
        assert "<title>x</title>" in await (await client.get("/")).text()
        assert await (await client.get("/yobot.png")).read() == b"png"
        assert await (await client.get("/assets/app.js")).text() == "js"
        assert (await client.get("/index.html")).status == 404


async def test_web_command_replies_with_the_link(bot):
    cog = web_cog.WebCog(bot)
    ctx = SimpleNamespace(send=AsyncMock())
    await cog.web_link.callback(cog, ctx)  # server not running
    assert "isn't turned on" in ctx.send.await_args.args[0]
    assert ctx.send.await_args.kwargs["ephemeral"] is True

    cog.runner, cog.public_url = object(), PUBLIC
    await cog.web_link.callback(cog, ctx)
    kwargs = ctx.send.await_args.kwargs
    assert kwargs["ephemeral"] is True
    assert kwargs["embed"].url == PUBLIC
    assert kwargs["embed"].thumbnail.url == f"{PUBLIC}/yobot.png"
    [button] = kwargs["view"].children
    assert button.url == PUBLIC


# ------------------------------------------------------------ browser player
YT = "https://www.youtube.com/watch?v=abc"


def song_info(url=YT, title="Web Song", duration=60):
    return {"webpage_url": url, "title": title, "duration": duration, "thumbnail": "https://i/t.jpg",
            "url": "https://stream"}


@pytest.fixture
def lookups(env, monkeypatch):
    """Fakes the YouTube lookup: queries map to info dicts (None = no results)."""
    results = {"web song": song_info(), YT: song_info()}

    async def fake_resolve(cache, query, cookie_file, max_duration):
        info = results.get(query)
        if info is None:
            raise web_server.SongError(f"No results found for: {query}")
        if info["duration"] > max_duration:
            raise web_server.SongError("That song is longer than this bot allows.")
        cache.put(info)
        return info

    monkeypatch.setattr(web_server, "resolve_song", fake_resolve)
    return results


async def test_find_song_and_record_web_play(env, lookups):
    url = f"/api/guilds/{env.guild.id}"
    resp = await env.client.post(f"{url}/songs", json={"query": "web song"}, headers={**env.cookies, **CSRF})
    assert resp.status == 200
    assert await resp.json() == {"title": "Web Song", "url": YT, "duration": 60, "thumbnail": "https://i/t.jpg"}
    for body, status in (({"query": ""}, 400), ({"query": "nothing"}, 422)):
        resp = await env.client.post(f"{url}/songs", json=body, headers={**env.cookies, **CSRF})
        assert resp.status == status
    assert (await env.client.post(f"{url}/songs", json={"query": "x"}, headers=CSRF)).status == 401

    # Anyone in the server may use the browser player: Alice isn't in voice.
    assert env.member.voice is None
    resp = await env.client.post(f"{url}/web-plays", json={"url": YT, "speed": 1.25}, headers={**env.cookies, **CSRF})
    entry_id = (await resp.json())["id"]
    # The history leaves browser plays out unless asked for them.
    page = await (await env.client.get(f"{url}/history", headers=env.cookies)).json()
    assert all(i["id"] != entry_id for i in page["items"])
    page = await (await env.client.get(f"{url}/history?browser=1", headers=env.cookies)).json()
    assert page["items"][0]["id"] == entry_id
    assert (page["items"][0]["source"], page["items"][0]["speed"], page["items"][0]["title"]) == ("web", 1.25, "Web Song")
    for body, status in (({"url": "https://www.youtube.com/watch?v=never"}, 409), ({"url": YT, "speed": 3}, 400)):
        resp = await env.client.post(f"{url}/web-plays", json=body, headers={**env.cookies, **CSRF})
        assert resp.status == status


def test_existing_databases_get_the_source_column(bot):
    bot.db.execute("CREATE TABLE music_actions (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, "
                   "user_id INTEGER NOT NULL, user_name TEXT NOT NULL, media_title TEXT NOT NULL, "
                   "media_url TEXT NOT NULL, genre TEXT DEFAULT Unknown, playback_speed REAL, duration REAL, "
                   "action TEXT NOT NULL, timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)")
    bot.db.execute("INSERT INTO music_actions (guild_id, user_id, user_name, media_title, media_url, action) "
                   "VALUES (1, 7, 'Alice', 'Old', 'u', 'request')")
    MusicStats(bot.db)
    MusicStats(bot.db)  # a second start leaves it alone
    assert bot.db.fetchall("SELECT media_title, source FROM music_actions") == [("Old", "discord")]


FEED = "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read())"


async def streams_closed(state):
    """Waits for the server to close its processes, which it does just after the last byte."""
    for _ in range(100):
        if state.streams_total == 0:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("streams stayed open")


@pytest.fixture(scope="module")
def tone_file(tmp_path_factory):
    import shutil
    import subprocess
    if shutil.which("ffmpeg") is None:
        pytest.skip("needs FFmpeg")
    path = tmp_path_factory.mktemp("web-audio") / "song.webm"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=60", "-c:a", "libopus", str(path)],
                   check=True)
    return path


@pytest.mark.slow
async def test_listen_streams_mp3(env, lookups, tone_file, monkeypatch):
    import sys
    monkeypatch.setattr(web_server.Mp3Stream, "download_command",
                        lambda self, info_file: [sys.executable, "-c", FEED, str(tone_file)])
    state = env.app[web_server.KEY_WEB]
    url = f"/api/guilds/{env.guild.id}/listen"
    assert (await env.client.get(url, params={"url": YT})).status == 401
    for params in ({"url": "https://evil.example/song"}, {"url": YT, "t": "-1"}, {"url": YT, "t": "abc"}):
        assert (await env.client.get(url, params=params, headers=env.cookies)).status == 400

    resp = await env.client.get(url, params={"url": YT}, headers=env.cookies)  # looked up on demand
    assert resp.status == 200 and resp.headers["Content-Type"] == "audio/mpeg"
    whole = await resp.read()
    assert whole[:3] == b"ID3" or whole[:2] in (b"\xff\xfb", b"\xff\xf3")
    assert 60 * 160_000 / 8 * 0.8 < len(whole) < 60 * 160_000 / 8 * 1.2   # ~60 s at 160 kbit/s
    tail = await (await env.client.get(url, params={"url": YT, "t": "45"}, headers=env.cookies)).read()
    assert len(tail) < len(whole) * 0.35                                     # only the last ~15 s
    await streams_closed(state)
    assert state.streams[env.member.id] == 0                                 # all closed again

    # Listen along: the bot's current song streams from the player's own lookup.
    player = player_of(env)
    player.current_video_info = song_info("https://youtu.be/live", "On Discord")
    player.current_stream_info = {"webpage_url": "https://youtu.be/live", "duration": 60}
    resp = await env.client.get(url, params={"url": "https://youtu.be/live", "t": "50"}, headers=env.cookies)
    assert resp.status == 200 and len(await resp.read()) > 0

    await streams_closed(state)
    state.streams_total = web_server.MAX_STREAMS
    assert (await env.client.get(url, params={"url": YT}, headers=env.cookies)).status == 429
    state.streams_total = 0
