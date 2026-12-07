"""The owner-only admin API: access, history manager + trash, stats manager, backups, settings, restart."""
import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cogs.Backup.backup import list_backups, make_backup
from cogs.Backup.backup_cog import BackupCog
from cogs.Core.core_cog import SCHEMA as CORE_SCHEMA
from cogs.Web import admin as admin_mod
from cogs.Web.auth import SESSION_COOKIE, WebUser
from test_web import CSRF, add_member, env  # noqa: F401  (env is a fixture)

OWNER = 7  # the logged-in member of the `env` fixture


@pytest.fixture
def admin(env):
    env.bot.config.update(owner_id=OWNER, backup_remote="", backup_keep=28)
    env.bot.db.executescript(CORE_SCHEMA)
    music_cog = SimpleNamespace(music_manager=env.manager, stats=env.stats, music_channel_ids=[42])
    env.backup = BackupCog(env.bot)
    env.core = SimpleNamespace(guild_whitelist=[1])
    cogs = {"MusicCog": music_cog, "BackupCog": env.backup, "CoreCog": env.core}
    env.bot.get_cog = cogs.get
    env.bot.get_channel = lambda i: None
    env.bot.change_presence = AsyncMock()
    env.music_cog = music_cog
    return env


async def get(env, path, cookies=None):
    return await env.client.get(path, headers=cookies or env.cookies)


async def post(env, path, body=None, cookies=None):
    return await env.client.post(path, json=body, headers={**(cookies or env.cookies), **CSRF})


def g(env, rest):
    return f"/api/admin/guilds/{env.guild.id}/{rest}"


def user(user_id, name):
    return SimpleNamespace(id=user_id, display_name=name)


async def play(env, title, who=OWNER, action="request"):
    info = {"title": title, "webpage_url": f"https://youtu.be/{title}", "duration": 60}
    return await env.stats.record(env.guild.id, user(who, f"user{who}"), info, 1.0, action)


def rows(env):
    return [r[0] for r in env.bot.db.fetchall("SELECT id FROM music_actions ORDER BY id")]


# ------------------------------------------------------------------- access
async def test_only_the_owner_gets_in(admin):
    me = await (await get(admin, "/api/me")).json()
    assert me["is_owner"] is True
    stranger = add_member(admin.guild, 8, "Bob")
    sid = admin.sessions.create(WebUser(id=stranger.id, name="Bob", avatar=None))
    other = {"Cookie": f"{SESSION_COOKIE}={sid}"}
    assert (await (await get(admin, "/api/me", other)).json())["is_owner"] is False
    for path in ("/api/admin/settings", "/api/admin/backups", g(admin, "plays"), g(admin, "export/music.csv")):
        assert (await get(admin, path, other)).status == 403, path
        assert (await admin.client.get(path)).status == 401, path
    assert (await post(admin, "/api/admin/restart", {"confirm": True}, other)).status == 403
    # Without the CSRF header, even the owner is refused.
    resp = await admin.client.post("/api/admin/restart", json={"confirm": True}, headers=admin.cookies)
    assert resp.status == 403 and not getattr(admin.bot, "restart_requested", False)


def login(env, user_id, name):
    member = add_member(env.guild, user_id, name)
    sid = env.sessions.create(WebUser(id=member.id, name=name, avatar=None))
    return {"Cookie": f"{SESSION_COOKIE}={sid}"}


ADMIN = 123456789012345678  # a Discord-length id


async def test_owner_approves_an_admin_who_gets_everything_but_permissions(admin):
    admin.bot.get_user = lambda i: None
    cookies = login(admin, ADMIN, "Ann")
    me = await (await get(admin, "/api/me", cookies)).json()
    assert me["is_admin"] is False and me["is_owner"] is False
    assert (await get(admin, "/api/admin/settings", cookies)).status == 403

    resp = await post(admin, "/api/admin/permissions/add", {"user_id": str(ADMIN)})
    assert resp.status == 200 and (await resp.json())["admin"]["name"] == "Ann"
    assert json.loads(admin.bot.config_file.read_text())["admin_ids"] == [ADMIN]
    assert (await post(admin, "/api/admin/permissions/add", {"user_id": str(ADMIN)})).status == 409

    me = await (await get(admin, "/api/me", cookies)).json()
    assert me["is_admin"] is True and me["is_owner"] is False
    for path in ("/api/admin/overview", "/api/admin/backups", g(admin, "plays"), "/api/admin/permissions"):
        assert (await get(admin, path, cookies)).status == 200, path
    listing = await (await get(admin, "/api/admin/permissions", cookies)).json()
    assert listing["can_edit"] is False and [a["id"] for a in listing["admins"]] == [str(ADMIN)]
    assert "admin_ids" not in (await (await get(admin, "/api/admin/settings")).json())["other"]

    # An admin can't add or remove admins, themselves included.
    assert (await post(admin, "/api/admin/permissions/add", {"user_id": "223456789012345678"}, cookies)).status == 403
    assert (await post(admin, f"/api/admin/permissions/{ADMIN}/remove", cookies=cookies)).status == 403

    assert (await post(admin, f"/api/admin/permissions/{ADMIN}/remove")).status == 200
    assert json.loads(admin.bot.config_file.read_text())["admin_ids"] == []
    assert (await get(admin, "/api/admin/overview", cookies)).status == 403
    assert (await post(admin, f"/api/admin/permissions/{ADMIN}/remove")).status == 404


@pytest.mark.parametrize("value", ["", "12", "abc", None, "7"])
async def test_bad_admin_ids_are_refused(admin, value):
    admin.bot.config["owner_id"] = OWNER
    resp = await post(admin, "/api/admin/permissions/add", {"user_id": value})
    assert resp.status == 400


async def test_the_owner_cant_be_added_as_an_admin(admin):
    admin.bot.config["owner_id"] = ADMIN  # long enough to pass the ID check
    me = login(admin, ADMIN, "Owner")
    resp = await post(admin, "/api/admin/permissions/add", {"user_id": str(ADMIN)}, me)
    assert resp.status == 400


# ------------------------------------------------------------ history + trash
async def test_delete_a_play_with_its_likes_and_skips_then_undo(admin):
    a = await play(admin, "a")
    like_a = await play(admin, "a", action="like")
    skip_a = await play(admin, "a", 8, action="skip")
    b = await play(admin, "b")
    later_like = await play(admin, "a", action="like")  # liked later from the history: not part of the play
    before = rows(admin)

    resp = await post(admin, g(admin, "plays/delete"), {"ids": [a]})
    assert (await resp.json())["rows"] == 3
    assert rows(admin) == [b, later_like]
    listing = await (await get(admin, g(admin, "plays"))).json()
    assert [p["id"] for p in listing["items"]] == [b] and listing["total"] == 1

    trash = (await (await get(admin, g(admin, "trash"))).json())["items"]
    assert len(trash) == 1 and trash[0]["plays"] == 1 and trash[0]["rows"] == 3
    resp = await post(admin, g(admin, f"trash/{trash[0]['id']}/restore"))
    assert (await resp.json())["rows"] == 3
    assert rows(admin) == before  # same ids as before
    assert (await (await get(admin, g(admin, "trash"))).json())["items"] == []
    assert like_a and skip_a


async def test_bulk_delete_needs_the_count_it_was_shown(admin):
    for title in ("rock one", "rock two", "jazz"):
        await play(admin, title)
    await play(admin, "rock three", 8)
    listing = await (await get(admin, g(admin, f"plays?q=rock&user={OWNER}"))).json()
    assert listing["total"] == 2
    resp = await post(admin, g(admin, "plays/delete-matching"), {"q": "rock", "user": str(OWNER), "expect": 3})
    assert resp.status == 409
    resp = await post(admin, g(admin, "plays/delete-matching"), {"q": "rock", "user": str(OWNER), "expect": 2})
    assert (await resp.json())["plays"] == 2
    titles = [r[0] for r in admin.bot.db.fetchall("SELECT media_title FROM music_actions")]
    assert sorted(titles) == ["jazz", "rock three"]
    trash = (await (await get(admin, g(admin, "trash"))).json())["items"]
    assert "rock" in trash[0]["description"]


async def test_plays_filter_by_date(admin):
    old = await play(admin, "old")
    admin.bot.db.execute("UPDATE music_actions SET timestamp = '2026-01-01 10:00:00' WHERE id = ?", (old,))
    await play(admin, "new")
    listing = await (await get(admin, g(admin, "plays?end=2026-06-01T00:00:00Z"))).json()
    assert [p["title"] for p in listing["items"]] == ["old"]
    assert (await get(admin, g(admin, "plays?start=2026-06-01"))).status == 400  # needs a timezone


async def test_old_trash_expires(admin):
    a = await play(admin, "a")
    await post(admin, g(admin, "plays/delete"), {"ids": [a]})
    admin.bot.db.execute("UPDATE trash_batches SET deleted_at = datetime('now', '-8 days')")
    assert (await (await get(admin, g(admin, "trash"))).json())["items"] == []
    assert admin.bot.db.fetchone("SELECT COUNT(*) FROM trash_rows")[0] == 0


# --------------------------------------------------------------------- stats
def command(env, who, name, when=None):
    env.bot.db.execute("INSERT INTO command_usage (guild_id, user_id, user_name, command_name, timestamp) "
                       "VALUES (?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))", (env.guild.id, who, f"user{who}", name, when))


async def test_erase_a_person(admin):
    await play(admin, "a", 8)
    gone = await play(admin, "b", 8)
    await play(admin, "c", OWNER)
    command(admin, 8, "play")
    command(admin, OWNER, "play")
    await post(admin, g(admin, "plays/delete"), {"ids": [gone]})  # in the trash: erased too
    people = (await (await get(admin, g(admin, "people"))).json())["items"]
    assert {p["id"]: (p["music"], p["commands"]) for p in people} == {"8": (1, 1), str(OWNER): (1, 1)}
    resp = await post(admin, g(admin, "people/8/erase"))
    assert await resp.json() == {"ok": True, "music": 1, "commands": 1}
    assert admin.bot.db.fetchone("SELECT COUNT(*) FROM music_actions WHERE user_id = 8")[0] == 0
    assert admin.bot.db.fetchone("SELECT COUNT(*) FROM trash_rows")[0] == 0
    assert (await (await get(admin, g(admin, "trash"))).json())["items"] == []


async def test_reset_command_stats(admin):
    for name in ("play", "play", "skip", "quote"):
        command(admin, OWNER, name)
    items = (await (await get(admin, g(admin, "commands"))).json())["items"]
    assert items[0] == {"name": "play", "count": 2}
    assert (await (await post(admin, g(admin, "commands/reset"), {"name": "play"})).json())["deleted"] == 2
    assert (await (await post(admin, g(admin, "commands/reset"), {})).json())["deleted"] == 2
    assert (await (await get(admin, g(admin, "commands"))).json())["items"] == []


async def test_reset_by_time_range(admin):
    old = await play(admin, "old")
    admin.bot.db.execute("UPDATE music_actions SET timestamp = '2026-01-01 10:00:00' WHERE id = ?", (old,))
    await play(admin, "new")
    command(admin, OWNER, "play", "2026-01-02 10:00:00")
    command(admin, OWNER, "play")
    body = {"tables": ["music", "commands"], "end": "2026-06-01T00:00:00Z"}
    counts = (await (await post(admin, g(admin, "range/count"), body)).json())["counts"]
    assert counts == {"music": 1, "commands": 1}
    assert (await post(admin, g(admin, "range/delete"), {**body, "expect": {"music": 5, "commands": 1}})).status == 409
    resp = await post(admin, g(admin, "range/delete"), {**body, "expect": counts})
    assert (await resp.json())["deleted"] == {"music": 1, "commands": 1}
    assert [r[0] for r in admin.bot.db.fetchall("SELECT media_title FROM music_actions")] == ["new"]
    assert (await post(admin, g(admin, "range/count"), {"tables": ["music"]})).status == 400  # no dates
    assert (await post(admin, g(admin, "range/count"), {"tables": ["quotes"], "end": body["end"]})).status == 400


async def test_csv_export(admin):
    await play(admin, 'Song, with "quotes"')
    resp = await get(admin, g(admin, "export/music.csv"))
    assert resp.headers["Content-Disposition"].startswith('attachment; filename="yobot-music-')
    lines = (await resp.text()).splitlines()
    assert lines[0].startswith("id,guild_id,user_id") and '"Song, with ""quotes"""' in lines[1]
    assert (await get(admin, g(admin, "export/quotes.csv"))).status == 404


# ------------------------------------------------------------------- backups
async def test_backup_list_run_download_check_delete(admin):
    await play(admin, "a")
    resp = await post(admin, "/api/admin/backups/run")
    assert (await resp.json())["ok"] is True
    info = await (await get(admin, "/api/admin/backups")).json()
    assert len(info["local"]) == 1 and info["last"]["ok"] is True and info["remote"] is None
    name = info["local"][0]["name"]
    resp = await get(admin, f"/api/admin/backups/{name}/download")
    assert resp.headers["Content-Disposition"] == f'attachment; filename="{name}"'
    assert (await resp.read()).startswith(b"SQLite format 3")
    counts = (await (await post(admin, f"/api/admin/backups/{name}/check", {"where": "local"})).json())["counts"]
    assert counts["music_actions"] == 1
    assert (await get(admin, "/api/admin/backups/..%2Fserver_stats.db/download")).status == 404
    assert (await post(admin, "/api/admin/backups/remote")).status in (404, 405)
    assert (await get(admin, "/api/admin/backups/remote")).status == 409  # no remote set
    assert (await post(admin, f"/api/admin/backups/{name}/delete", {"where": "local"})).status == 200
    assert list_backups(admin.backup.backup_dir) == []


async def test_restore_a_backup_while_running(admin):
    await play(admin, "kept")
    backup = make_backup(admin.backup.db_path, admin.backup.backup_dir,
                         datetime.now(timezone.utc) - timedelta(hours=1))
    await play(admin, "after the backup")
    resp = await post(admin, f"/api/admin/backups/{backup.name}/restore", {"where": "local", "confirm": "nope"})
    assert resp.status == 400
    resp = await post(admin, f"/api/admin/backups/{backup.name}/restore", {"where": "local", "confirm": backup.name})
    result = await resp.json()
    assert [r[0] for r in admin.bot.db.fetchall("SELECT media_title FROM music_actions")] == ["kept"]
    with closing(sqlite3.connect(admin.backup.backup_dir / result["safety"])) as conn:  # the data from before
        assert conn.execute("SELECT COUNT(*) FROM music_actions").fetchone()[0] == 2
    # The bot keeps working on the restored database.
    await play(admin, "new")
    assert admin.bot.db.fetchone("SELECT COUNT(*) FROM music_actions")[0] == 2


async def test_restore_brings_old_backups_up_to_date(admin, tmp_path):
    old = admin.backup.backup_dir / "server_stats-20260101-000000Z.db"
    old.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(old)) as conn:  # an old database, before the `source` column
        conn.executescript("CREATE TABLE music_actions (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, "
                           "user_id INTEGER, user_name TEXT, media_title TEXT, media_url TEXT, genre TEXT, "
                           "playback_speed REAL, duration REAL, action TEXT, timestamp DATETIME);")
    resp = await post(admin, f"/api/admin/backups/{old.name}/restore", {"where": "local", "confirm": old.name})
    assert resp.status == 200
    columns = {r[1] for r in admin.bot.db.fetchall("PRAGMA table_info(music_actions)")}
    assert "source" in columns
    assert admin.bot.db.fetchone("SELECT COUNT(*) FROM trash_batches")[0] == 0  # admin tables exist again


async def test_remote_backups(admin, monkeypatch):
    admin.bot.config["backup_remote"] = "gdrive:YoBot/backups"
    monkeypatch.setattr(BackupCog, "rclone", staticmethod(lambda: "/usr/bin/rclone"))
    listed = [{"name": "server_stats-20261207-120000Z.db", "size": 10, "time": "2026-12-07T12:00:00Z"}]
    monkeypatch.setattr(admin_mod, "list_remote", AsyncMock(return_value=listed))
    deleted = AsyncMock()
    monkeypatch.setattr(admin_mod, "delete_remote", deleted)
    assert (await (await get(admin, "/api/admin/backups/remote")).json())["items"] == listed
    resp = await post(admin, f"/api/admin/backups/{listed[0]['name']}/delete", {"where": "remote"})
    assert resp.status == 200
    deleted.assert_awaited_once_with("/usr/bin/rclone", "gdrive:YoBot/backups", listed[0]["name"])


# ------------------------------------------------------------------ settings
async def test_settings_are_listed_and_saved(admin):
    data = await (await get(admin, "/api/admin/settings")).json()
    keys = [item["key"] for group in data["groups"] for item in group["items"]]
    assert "owner_id" in keys and "backup_remote" in keys
    resp = await post(admin, "/api/admin/settings", {"changes": {
        "presence": "music", "inactivity_duration": 600, "music_channel_ids": ["123456789012345678"],
        "web_port": 8081, "guild_whitelist": ["123456789012345679"]}})
    result = await resp.json()
    assert result["restart_needed"] == ["web_port"]
    saved = json.loads(admin.bot.config_file.read_text())
    assert saved["inactivity_duration"] == 600 and saved["music_channel_ids"] == [123456789012345678]
    assert admin.music_cog.music_channel_ids == [123456789012345678]  # applied live
    assert admin.core.guild_whitelist == [123456789012345679]
    admin.bot.change_presence.assert_awaited_once()


@pytest.mark.parametrize("changes", [
    {"owner_id": "1"}, {"inactivity_duration": "600"}, {"inactivity_duration": 1}, {"log_level": "LOUD"},
    {"music_channel_ids": []}, {"music_channel_ids": ["abc"]}, {"unknown_key": 1}, {"web_enabled": "yes"},
])
async def test_bad_settings_are_refused(admin, changes):
    before = json.loads(admin.bot.config_file.read_text())
    resp = await post(admin, "/api/admin/settings", {"changes": changes})
    assert resp.status == 400
    assert json.loads(admin.bot.config_file.read_text()) == before  # nothing saved


async def test_restart(admin):
    assert (await post(admin, "/api/admin/restart", {})).status == 400
    resp = await post(admin, "/api/admin/restart", {"confirm": True})
    assert resp.status == 200 and admin.bot.restart_requested is True
    await asyncio.sleep(1.2)
    admin.bot.stop_bot.assert_awaited_once()


# --------------------------------------------- owner-only parts and the audit log
async def audit_items(env, query=""):
    return (await (await get(env, f"/api/admin/audit{query}")).json())["items"]


async def as_admin(env):
    """Approves ADMIN and returns their login cookies."""
    env.bot.get_user = lambda i: None
    cookies = login(env, ADMIN, "Ann")
    assert (await post(env, "/api/admin/permissions/add", {"user_id": str(ADMIN)})).status == 200
    return cookies


async def test_the_audit_log_records_who_did_what(admin):
    ann = await as_admin(admin)
    a = await play(admin, "Song A")
    assert (await post(admin, g(admin, "plays/delete"), {"ids": [a]}, ann)).status == 200
    assert (await get(admin, g(admin, "export/music.csv"), ann)).status == 200
    assert (await post(admin, g(admin, "commands/reset"), {}, ann)).status == 200
    assert (await post(admin, "/api/admin/settings", {"changes": {"presence": "hi"}})).status == 200
    items = await audit_items(admin)
    assert [(i["user_name"], i["action"]) for i in items[:4]] == [
        ("Alice", "Changed settings"), ("Ann", "Reset command stats"), ("Ann", "Exported stats"), ("Ann", "Deleted plays")]
    assert '"hi"' in items[0]["details"] and "Song A" in items[3]["details"]
    assert items[2]["guild_name"] == admin.guild.name and items[-1]["action"] == "Added an admin"
    # Only the owner reads it, and an admin's attempt is itself recorded.
    assert (await get(admin, "/api/admin/audit", ann)).status == 403
    denied = await audit_items(admin, "?denied=1")
    assert [(i["user_name"], i["action"]) for i in denied] == [("Ann", "Read the audit log")]


async def test_the_audit_log_survives_restoring_a_backup(admin):
    await play(admin, "a")
    name = (await post(admin, "/api/admin/backups/run")) and list_backups(admin.backup.backup_dir)[-1].name
    assert (await post(admin, f"/api/admin/backups/{name}/restore", {"where": "local", "confirm": name})).status == 200
    actions = [i["action"] for i in await audit_items(admin)]
    assert actions[:2] == ["Restored a backup", "Backed up now"]


async def test_strangers_trying_the_admin_page_are_recorded_once(admin):
    bob = login(admin, 8, "Bob")
    for _ in range(3):
        assert (await get(admin, "/api/admin/settings", bob)).status == 403
    await asyncio.sleep(0.05)
    tries = [i for i in await audit_items(admin, "?denied=1") if i["user_name"] == "Bob"]
    assert len(tries) == 1 and tries[0]["details"] == "GET /api/admin/settings"


async def test_only_the_owner_sees_and_changes_settings(admin):
    ann = await as_admin(admin)
    assert (await get(admin, "/api/admin/settings", ann)).status == 403
    for changes in ({"presence": "x"}, {"web_host": "0.0.0.0"}, {"guild_whitelist": ["123456789012345678"]}):
        assert (await post(admin, "/api/admin/settings", {"changes": changes}, ann)).status == 403, changes
    assert admin.bot.config.get("presence") != "x"
    denied = [i["action"] for i in await audit_items(admin, "?denied=1")]
    assert denied == ["Change settings"] * 3 + ["Open the settings"]
    overview = await (await get(admin, "/api/admin/overview", ann)).json()
    assert overview["is_owner"] is False and overview["admin_restart_minutes"] == 30
    owner_view = await (await get(admin, "/api/admin/settings")).json()
    assert {i["key"] for grp in owner_view["groups"] for i in grp["items"] if i["locked"]} == {"owner_id"}


async def test_only_the_owner_deletes_backups(admin):
    ann = await as_admin(admin)
    name = (await post(admin, "/api/admin/backups/run", cookies=ann)) and list_backups(admin.backup.backup_dir)[-1].name
    resp = await post(admin, f"/api/admin/backups/{name}/delete", {"where": "local"}, ann)
    assert resp.status == 403 and len(list_backups(admin.backup.backup_dir)) == 1
    assert (await post(admin, f"/api/admin/backups/{name}/delete", {"where": "local"})).status == 200


async def test_admins_can_restart_only_every_half_hour(admin):
    ann = await as_admin(admin)
    admin.bot.stop_bot = AsyncMock()
    assert (await post(admin, "/api/admin/restart", {"confirm": True}, ann)).status == 200
    resp = await post(admin, "/api/admin/restart", {"confirm": True}, ann)
    assert resp.status == 429 and "minutes" in (await resp.json())["error"]
    assert (await post(admin, "/api/admin/restart", {"confirm": True})).status == 200  # the owner any time
    # The limit comes from the audit log, so it outlasts the restart itself.
    audit = admin.client.app[admin_mod.KEY_AUDIT]
    await audit.db.aexecute("UPDATE admin_audit SET at = datetime('now', '-31 minutes')")
    assert (await post(admin, "/api/admin/restart", {"confirm": True}, ann)).status == 200
    await asyncio.sleep(1.2)


@pytest.mark.parametrize("remote", [":sftp,host=evil.example:/x", "--config=/tmp/x", "gdrive:../x", "a:b" + chr(10) + "c"])
async def test_backup_remote_must_be_a_plain_rclone_remote(admin, remote):
    resp = await post(admin, "/api/admin/settings", {"changes": {"backup_remote": remote}})
    assert resp.status == 400
    assert (await post(admin, "/api/admin/settings", {"changes": {"backup_remote": "gdrive:YoBot/backups"}})).status == 200


async def test_csv_cells_cant_run_as_formulas(admin):
    await play(admin, "=HYPERLINK(\"http://x\")")
    text = await (await get(admin, g(admin, "export/music.csv"))).text()
    assert "'=HYPERLINK" in text and ",=HYPERLINK" not in text


async def test_backup_names_with_a_newline_are_refused(admin):
    from cogs.Backup.backup import NAME_RE
    assert NAME_RE.match("server_stats-20261207-120000Z.db")
    assert not NAME_RE.match("server_stats-20261207-120000Z.db" + chr(10))

