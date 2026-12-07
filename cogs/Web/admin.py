"""The admin page's API: stats, history, backups, settings and permissions.

The owner (`owner_id`) and the admins they approve (`admin_ids`) can use it. Only the owner can
add or remove admins, read the audit log and the server console, delete backups and see or change
the settings;
admins can restart the bot once every ADMIN_RESTART_MINUTES. Every change, and every refused
attempt, goes to the audit log (audit.py). State-changing routes are POSTs, so the CSRF/origin
guard covers them.
"""
import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import discord
from aiohttp import web

from cogs.Backup.backup import (NAME_RE, BackupError, check_backup, delete_remote, fetch_remote, list_backups,
                                list_remote, make_backup, restore_backup, valid_remote)
from cogs.Web.admin_data import PLAYS_PAGE, TABLES, AdminData, ensure_all_schemas
from cogs.Web.audit import PAGE as AUDIT_PAGE, AuditLog
from cogs.Web.web_server import KEY_WEB, MAX_SEARCH_LENGTH, ApiError, _body, _person, _utc_iso, current_user
from utils.config import update_config
from utils.console import CONSOLE
from utils.logger import log_info, log_warning

KEY_ADMIN = web.AppKey("admin", object)
KEY_AUDIT = web.AppKey("audit", object)
MAX_IDS = 500  # plays one delete-by-id request may name (the request body is capped at 16 KB)
MAX_ADMINS = 25
ADMIN_RESTART_MINUTES = 30  # admins may restart the bot at most this often (the owner any time)
STRANGER_LOG_SECONDS = 600  # refused visits by non-admins: at most one audit entry per person per 10 min


def is_owner(bot, user) -> bool:
    try:
        return int(bot.config.get("owner_id") or 0) == user.id
    except (TypeError, ValueError):
        return False


def admin_ids(bot) -> list[int]:
    """The approved admins from config.json (bad entries are ignored)."""
    ids = []
    for value in bot.config.get("admin_ids") or []:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            pass
    return ids


def is_admin(bot, user) -> bool:
    """The owner, or an admin the owner approved."""
    return is_owner(bot, user) or user.id in admin_ids(bot)


def _owner(request: web.Request):
    """The logged-in owner or an approved admin, else 401/403 (and an audit entry for the attempt)."""
    user = current_user(request)
    if not is_admin(request.app[KEY_WEB].bot, user):
        now = time.monotonic()
        seen = request.app[KEY_AUDIT].strangers_seen
        if now - seen.get(user.id, -STRANGER_LOG_SECONDS) >= STRANGER_LOG_SECONDS:
            seen[user.id] = now
            state = request.app[KEY_WEB]
            task = asyncio.ensure_future(_safe_record(request, user, "Tried the admin page",
                                                     f"{request.method} {request.path}", None, True))
            state._tasks.add(task)
            task.add_done_callback(state._tasks.discard)
        raise ApiError(403, "Only the bot's owner and admins can use the admin page.")
    return user


async def _safe_record(request, user, action, details, guild, denied) -> None:
    try:
        await request.app[KEY_AUDIT].record(user, action, details, guild, denied)
    except Exception as e:  # the audit database is unwritable: say so, but don't fail the action
        log_warning(request.app[KEY_WEB].bot, f"Couldn't write the admin audit log: {e}")


async def _audit(request: web.Request, action: str, details: str = "", guild=None, denied: bool = False) -> None:
    """Records what the logged-in user did (or tried to do, when `denied`)."""
    await _safe_record(request, current_user(request), action, details, guild, denied)


async def _require_owner(request: web.Request, action: str, details: str = "", guild=None):
    """The logged-in owner; an admin is refused (and the attempt audited)."""
    user = _owner(request)
    if not is_owner(_bot(request), user):
        await _audit(request, action, details, guild, denied=True)
        raise ApiError(403, "Only the bot's owner can do that.")
    return user


def _bot(request: web.Request):
    return request.app[KEY_WEB].bot


def _data(request: web.Request) -> AdminData:
    return request.app[KEY_ADMIN]


def _guild(request: web.Request):
    _owner(request)
    try:
        guild = _bot(request).get_guild(int(request.match_info["guild_id"]))
    except ValueError:
        guild = None
    if guild is None:
        raise ApiError(404, "Server not found.")
    return guild


def _when(value: Any, name: str) -> Optional[datetime]:
    """An ISO time with a timezone (the page sends UTC), or None."""
    if value in (None, ""):
        return None
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        raise ApiError(400, f"Bad {name} time.")
    if when.tzinfo is None:
        raise ApiError(400, f"The {name} time needs a timezone.")
    return when


def _user_id(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(400, "Bad member.")


def _play_filters(source: dict) -> dict:
    start, end = _when(source.get("start"), "start"), _when(source.get("end"), "end")
    if start and end and start >= end:
        raise ApiError(400, "The start must be before the end.")
    return {"search": str(source.get("q") or "")[:MAX_SEARCH_LENGTH] or None,
            "user_id": _user_id(source.get("user")), "start": start, "end": end}


def _describe(filters: dict, guild) -> str:
    parts = []
    if filters["search"]:
        parts.append(f"matching “{filters['search']}”")
    if filters["user_id"] is not None:
        member = guild.get_member(filters["user_id"])
        parts.append(f"by {member.display_name if member else filters['user_id']}")
    if filters["start"]:
        parts.append(f"from {filters['start']:%Y-%m-%d %H:%M} UTC")
    if filters["end"]:
        parts.append(f"until {filters['end']:%Y-%m-%d %H:%M} UTC")
    return "Plays " + (", ".join(parts) if parts else "(all)")


# ----------------------------------------------------------------- overview
def _playing(bot) -> list[str]:
    """Servers where the bot is playing music in Discord right now."""
    cog = bot.get_cog("MusicCog")
    players = getattr(getattr(cog, "music_manager", None), "players", {}) or {}
    return [p.guild.name for p in players.values() if p.now_playing() is not None]


async def overview(request: web.Request):
    user = _owner(request)
    bot = _bot(request)
    return web.json_response({"playing": _playing(bot), "is_owner": is_owner(bot, user),
                              "admin_restart_minutes": ADMIN_RESTART_MINUTES})


# --------------------------------------------------------------------- plays
def _play_json(guild, row: dict) -> dict:
    return {"id": row["id"], "title": row["title"], "url": row["url"], "speed": row["speed"] or 1.0,
            "duration": row["duration"], "played_at": _utc_iso(row["timestamp"]), "source": row["source"],
            "requester": _person(guild, row["user_id"], row["user_name"])}


async def plays(request: web.Request):
    guild = _guild(request)
    filters = _play_filters(request.query)
    try:
        before = int(request.query["before"]) if "before" in request.query else None
    except ValueError:
        raise ApiError(400, "Bad page.")
    rows, total = await _data(request).plays(guild.id, **filters, before_id=before, limit=PLAYS_PAGE + 1)
    return web.json_response({"items": [_play_json(guild, r) for r in rows[:PLAYS_PAGE]],
                              "more": len(rows) > PLAYS_PAGE, "total": total})


async def delete_plays(request: web.Request):
    """{ids: [...]}: deletes those plays (to the trash)."""
    guild = _guild(request)
    body = await _body(request)
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > MAX_IDS or not all(isinstance(i, int) for i in ids):
        raise ApiError(400, f"Expected a list of up to {MAX_IDS} play ids.")
    description = f"Deleted {len(ids)} plays"
    if len(ids) == 1:
        row = await _data(request).db.afetchone(
            "SELECT media_title FROM music_actions WHERE id = ? AND guild_id = ?", (ids[0], guild.id))
        description = f"Deleted “{row[0]}”" if row else "Deleted 1 play"
    result = await _data(request).delete_plays(guild.id, ids, description)
    if not result["plays"]:
        raise ApiError(404, "Those plays are already gone.")
    await _audit(request, "Deleted plays", f"{description} ({result['rows']} rows, to the trash)", guild)
    log_info(_bot(request), f"Admin: deleted {result['plays']} plays ({result['rows']} rows) in {guild.name}.")
    return web.json_response({"ok": True, **result})


async def delete_matching(request: web.Request):
    """{q, user, start, end, expect}: deletes every play matching the filters, if `expect` still matches."""
    guild = _guild(request)
    body = await _body(request)
    filters = _play_filters(body)
    expect = body.get("expect")
    if not isinstance(expect, int):
        raise ApiError(400, "Say how many plays you expect to delete.")
    try:
        result = await _data(request).delete_matching(guild.id, filters, expect, _describe(filters, guild))
    except ValueError as e:
        raise ApiError(409, str(e))
    await _audit(request, "Deleted plays", f"{_describe(filters, guild)}: {result['plays']} plays "
                                           f"({result['rows']} rows, to the trash)", guild)
    log_info(_bot(request), f"Admin: deleted {result['plays']} plays ({result['rows']} rows) in {guild.name}.")
    return web.json_response({"ok": True, **result})


async def trash(request: web.Request):
    guild = _guild(request)
    batches = await _data(request).trash(guild.id)
    return web.json_response({"items": [{**b, "deleted_at": _utc_iso(b["deleted_at"])} for b in batches]})


async def restore_trash(request: web.Request):
    guild = _guild(request)
    try:
        batch = int(request.match_info["batch_id"])
    except ValueError:
        raise ApiError(404, "Nothing to restore.")
    restored = await _data(request).restore(guild.id, batch)
    if restored is None:
        raise ApiError(404, "Nothing to restore: it may have expired.")
    await _audit(request, "Restored from the trash", f"{restored} rows", guild)
    log_info(_bot(request), f"Admin: restored {restored} rows from the trash in {guild.name}.")
    return web.json_response({"ok": True, "rows": restored})


# --------------------------------------------------------------------- stats
async def people(request: web.Request):
    guild = _guild(request)
    rows = await _data(request).people(guild.id)
    return web.json_response({"items": [{**_person(guild, r["user_id"], r["user_name"]),
                                         "music": r["music"], "commands": r["commands"]} for r in rows]})


async def erase_person(request: web.Request):
    guild = _guild(request)
    user_id = _user_id(request.match_info["user_id"])
    result = await _data(request).erase_person(guild.id, user_id)
    who = _person(guild, user_id, str(user_id))["name"]
    await _audit(request, "Erased a person's stats", f"{who} ({user_id}): {result['music']} music rows, "
                                                     f"{result['commands']} command uses", guild)
    log_info(_bot(request), f"Admin: erased {result} records of user {user_id} in {guild.name}.")
    return web.json_response({"ok": True, **result})


async def commands(request: web.Request):
    guild = _guild(request)
    return web.json_response({"items": await _data(request).commands(guild.id)})


async def reset_commands(request: web.Request):
    """{name?}: resets one command's counts, or all of them."""
    guild = _guild(request)
    body = await _body(request)
    name = body.get("name")
    if name is not None and not isinstance(name, str):
        raise ApiError(400, "Bad command name.")
    deleted = await _data(request).reset_commands(guild.id, name)
    await _audit(request, "Reset command stats", f"{'/' + name if name else 'All commands'}: {deleted} uses", guild)
    log_info(_bot(request), f"Admin: reset {deleted} command records ({name or 'all'}) in {guild.name}.")
    return web.json_response({"ok": True, "deleted": deleted})


def _range_body(body: dict) -> tuple[list[str], Optional[datetime], Optional[datetime]]:
    tables = body.get("tables")
    if not isinstance(tables, list) or not tables or not set(tables) <= set(TABLES):
        raise ApiError(400, "Pick music and/or commands.")
    start, end = _when(body.get("start"), "start"), _when(body.get("end"), "end")
    if start is None and end is None:
        raise ApiError(400, "Pick a start or an end date.")
    if start and end and start >= end:
        raise ApiError(400, "The start must be before the end.")
    return tables, start, end


async def count_range(request: web.Request):
    guild = _guild(request)
    tables, start, end = _range_body(await _body(request))
    return web.json_response({"counts": await _data(request).count_range(guild.id, tables, start, end)})


async def delete_range(request: web.Request):
    """{tables, start, end, expect: {table: count}}: deletes records in the range, for good."""
    guild = _guild(request)
    body = await _body(request)
    tables, start, end = _range_body(body)
    data = _data(request)
    if await data.count_range(guild.id, tables, start, end) != body.get("expect"):
        raise ApiError(409, "The number of records changed. Count them again.")
    deleted = await data.delete_range(guild.id, tables, start, end)
    span = f"{start:%Y-%m-%d %H:%M} UTC" if start else "the start"
    until = f"{end:%Y-%m-%d %H:%M} UTC" if end else "now"
    await _audit(request, "Deleted stats by date", f"From {span} until {until}: "
                 + ", ".join(f"{n} {t} rows" for t, n in deleted.items()), guild)
    log_info(_bot(request), f"Admin: deleted {deleted} records between {start} and {end} in {guild.name}.")
    return web.json_response({"ok": True, "deleted": deleted})


async def export_csv(request: web.Request):
    guild = _guild(request)
    table = request.match_info["table"]
    if table not in TABLES:
        raise ApiError(404, "No such table.")
    text = await _data(request).export_csv(guild.id, table)
    await _audit(request, "Exported stats", f"{table} as CSV", guild)
    name = f"yobot-{table}-{guild.id}-{datetime.now(timezone.utc):%Y%m%d}.csv"
    return web.Response(text=text, content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------- backups
def _backups(request: web.Request):
    _owner(request)
    cog = _bot(request).get_cog("BackupCog")
    if cog is None:
        raise ApiError(503, "The backup module isn't loaded.")
    return cog


def _iso(when: Optional[datetime]) -> Optional[str]:
    return when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if when else None


async def backups(request: web.Request):
    cog = _backups(request)
    config = _bot(request).config
    local = [{"name": p.name, "size": p.stat().st_size, "time": _iso(datetime.strptime(
        p.name[len("server_stats-"):-len("Z.db")], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc))}
        for p in list_backups(cog.backup_dir)]
    last = cog.last_result
    return web.json_response({
        "local": local[::-1], "remote": cog.remote or None, "rclone": cog.rclone() is not None,
        "enabled": bool(config.get("backup_enabled", True)), "interval_hours": config.get("backup_interval_hours", 6),
        "keep": config.get("backup_keep", 28), "remote_keep_days": config.get("backup_remote_keep_days", 30),
        "next_run": _iso(cog.next_run),
        "last": {"time": _iso(last[0]), "ok": last[1], "message": last[2]} if last else None,
    })


def _rclone_remote(cog) -> tuple[str, str]:
    rclone = cog.rclone()
    if not cog.remote:
        raise ApiError(409, "No backup_remote is set.")
    if not valid_remote(cog.remote):
        raise ApiError(409, "backup_remote isn't a plain rclone remote (name:path).")
    if rclone is None:
        raise ApiError(409, "rclone isn't installed on the bot's machine.")
    return rclone, cog.remote


async def remote_backups(request: web.Request):
    cog = _backups(request)
    rclone, remote = _rclone_remote(cog)
    try:
        items = await list_remote(rclone, remote)
    except BackupError as e:
        raise ApiError(502, str(e))
    return web.json_response({"items": items[::-1]})


async def run_backup(request: web.Request):
    cog = _backups(request)
    message = await cog.run_backup()
    await _audit(request, "Backed up now", message)
    return web.json_response({"ok": cog.last_result[1] if cog.last_result else False, "message": message})


def _backup_name(request: web.Request) -> str:
    name = request.match_info["name"]
    if not NAME_RE.match(name):
        raise ApiError(404, "No such backup.")
    return name


def _local_backup(cog, name: str):
    path = cog.backup_dir / name
    if not path.is_file():
        raise ApiError(404, "That backup isn't on the bot's machine.")
    return path


async def download_backup(request: web.Request):
    cog = _backups(request)
    path = _local_backup(cog, _backup_name(request))
    await _audit(request, "Downloaded a backup", path.name)
    return web.FileResponse(path, headers={"Content-Disposition": f'attachment; filename="{path.name}"',
                                           "Content-Type": "application/vnd.sqlite3", "Cache-Control": "no-store"})


def _where(body: dict) -> str:
    where = body.get("where", "local")
    if where not in ("local", "remote"):
        raise ApiError(400, "Say where: local or remote.")
    return where


async def _source(cog, name: str, where: str):
    """The backup as a local file: (path, is_temporary)."""
    if where == "local":
        return _local_backup(cog, name), False
    rclone, remote = _rclone_remote(cog)
    temp = cog.backup_dir / f".download-{name}"
    try:
        await fetch_remote(rclone, remote, name, temp)
    except BackupError as e:
        temp.unlink(missing_ok=True)
        raise ApiError(502, str(e))
    return temp, True


async def check(request: web.Request):
    """{where}: checks a backup and counts its rows, before a restore."""
    cog = _backups(request)
    name = _backup_name(request)
    path, temporary = await _source(cog, name, _where(await _body(request)))
    try:
        counts = await asyncio.to_thread(check_backup, path)
    except BackupError as e:
        raise ApiError(422, str(e))
    finally:
        if temporary:
            path.unlink(missing_ok=True)
    return web.json_response({"ok": True, "counts": counts})


async def restore(request: web.Request):
    """{where, confirm: name}: replaces the live database with a backup, after a safety backup."""
    cog = _backups(request)
    name = _backup_name(request)
    body = await _body(request)
    if body.get("confirm") != name:
        raise ApiError(400, "Type the backup's name to confirm.")
    bot = _bot(request)
    path, temporary = await _source(cog, name, _where(body))
    try:
        async with cog.lock:
            try:
                counts = await asyncio.to_thread(check_backup, path)
                safety = await asyncio.to_thread(make_backup, cog.db_path, cog.backup_dir)
                await asyncio.to_thread(restore_backup, path, cog.db_path)
                await asyncio.to_thread(ensure_all_schemas, bot.db)
            except BackupError as e:
                raise ApiError(422, str(e))
    finally:
        if temporary:
            path.unlink(missing_ok=True)
    origin = "the remote" if body.get("where") == "remote" else "a local copy"
    await _audit(request, "Restored a backup", f"{name} ({origin}); the stats before it are in {safety.name}")
    log_warning(bot, f"Admin: restored the stats database from {name} ({origin}); "
                     f"the data from before is in {safety.name}.")
    return web.json_response({"ok": True, "safety": safety.name, "counts": counts})


async def delete_backup(request: web.Request):
    """{where}: deletes a backup on the bot's machine or the remote."""
    cog = _backups(request)
    name = _backup_name(request)
    where = _where(await _body(request))
    await _require_owner(request, "Delete a backup", f"{name} ({where})")
    if where == "local":
        _local_backup(cog, name).unlink()
    else:
        rclone, remote = _rclone_remote(cog)
        try:
            await delete_remote(rclone, remote, name)
        except BackupError as e:
            raise ApiError(502, str(e))
    await _audit(request, "Deleted a backup", f"{name} ({'the remote' if where == 'remote' else 'local'})")
    log_info(_bot(request), f"Admin: deleted backup {name} ({where}).")
    return web.json_response({"ok": True})


# ------------------------------------------------------------------- settings
# key: (label, kind, applies, help). kind: text, bool, int:min:max, choice:a|b, ids.
# applies: live (takes effect at once), restart (after a restart), readonly.
SETTINGS: dict[str, tuple[str, str, str, str]] = {
    "owner_name": ("Owner name", "text", "live", "Your name in the bot's console and welcome message."),
    "owner_id": ("Owner ID", "readonly", "readonly",
                 "Always has the admin page, and is the only one who can add admins. Change it in configs/config.json."),
    "bot_name": ("Bot name", "text", "restart", "Set on Discord at the next start when “Update profile at start” is on."),
    "presence": ("Presence", "text", "live", "Shown as “Watching …” under the bot's name. Empty for none."),
    "update_bot": ("Update profile at start", "bool", "restart",
                   "At the next start, push the bot name, avatar and presence to Discord (then it turns itself off)."),
    "prefix": ("Command prefix", "text", "restart", "For prefix commands (slash commands don't use it)."),
    "log_level": ("Log level", "choice:INFO|DEBUG", "live", "DEBUG logs a lot more detail."),
    "inactivity_duration": ("Idle timeout", "int:10:86400", "live",
                            "Seconds without music before the bot leaves the voice channel."),
    "max_media_duration": ("Longest song", "int:30:86400", "live", "Seconds. Longer songs are refused."),
    "media_volume": ("Volume", "int:0:100", "live", "The players' volume, 0–100 (also set by /volume)."),
    "music_channel_ids": ("Music channels", "ids", "live", "Text channel IDs where music commands work."),
    "guild_whitelist": ("Allowed servers", "ids", "live",
                        "Server IDs the bot may stay in; it leaves other servers it's added to."),
    "web_enabled": ("Web UI on", "bool", "restart", "Turning this off also turns off this page."),
    "web_host": ("Web UI address", "text", "restart", "Keep 127.0.0.1 behind a tunnel."),
    "web_port": ("Web UI port", "int:1:65535", "restart", "The tunnel must point at this port."),
    "web_public_url": ("Web UI public URL", "text", "restart",
                       "The address people open; Discord's login redirect must match it."),
    "backup_enabled": ("Backups on", "bool", "live", "Back up the stats database on a schedule."),
    "backup_interval_hours": ("Backup every (hours)", "int:1:168", "live", "Hours between scheduled backups."),
    "backup_keep": ("Backups kept", "int:1:1000", "live", "How many copies stay on the bot's machine."),
    "backup_remote": ("Backup remote", "text", "live", "rclone remote for uploads, e.g. gdrive:YoBot/backups. Empty: none."),
    "backup_remote_keep_days": ("Remote kept (days)", "int:1:3650", "live", "Older copies are deleted from the remote."),
}

GROUPS = [
    ("Bot", ["owner_name", "owner_id", "bot_name", "presence", "update_bot", "prefix", "log_level"]),
    ("Music", ["media_volume", "inactivity_duration", "max_media_duration", "music_channel_ids"]),
    ("Servers", ["guild_whitelist"]),
    ("Web UI", ["web_enabled", "web_host", "web_port", "web_public_url"]),
    ("Backups", ["backup_enabled", "backup_interval_hours", "backup_keep", "backup_remote", "backup_remote_keep_days"]),
]


def _names(bot, key: str, value) -> dict:
    """Display names for ID lists: channels or servers."""
    if key == "music_channel_ids":
        return {str(i): f"#{c.name}" + (f" ({c.guild.name})" if c else "")
                for i in value if (c := bot.get_channel(i)) is not None}
    if key == "guild_whitelist":
        return {str(i): g.name for i in value if (g := bot.get_guild(i)) is not None}
    return {}


async def settings(request: web.Request):
    """Every setting, grouped. Owner only: they include where the web UI listens and the backup remote."""
    await _require_owner(request, "Open the settings")
    bot = _bot(request)
    config = bot.config
    groups = []
    for title, keys in GROUPS:
        items = []
        for key in keys:
            label, kind, applies, help_text = SETTINGS[key]
            value = config.get(key)
            if kind == "ids":
                value = [str(v) for v in (value or [])]
            elif kind == "readonly":
                value = str(value)
            items.append({"key": key, "label": label, "kind": kind, "applies": applies, "help": help_text,
                          "value": value, "names": _names(bot, key, config.get(key) or []) if kind == "ids" else {},
                          "locked": applies == "readonly"})
        groups.append({"title": title, "items": items})
    other = sorted(k for k in config if k not in SETTINGS and k != "admin_ids")
    return web.json_response({"groups": groups, "other": {k: config[k] for k in other},
                              "playing": _playing(bot), "admin_restart_minutes": ADMIN_RESTART_MINUTES})


def _validate(key: str, value):
    if key not in SETTINGS:
        raise ApiError(400, f"{key} can't be changed here.")
    label, kind, applies, _ = SETTINGS[key]
    if applies == "readonly":
        raise ApiError(400, f"{label} can't be changed here.")
    if kind == "text":
        if not isinstance(value, str) or len(value) > 200:
            raise ApiError(400, f"{label}: expected text (up to 200 characters).")
        if key == "backup_remote" and not valid_remote(value.strip()):
            raise ApiError(400, f"{label}: expected a remote from rclone config and a folder, like gdrive:YoBot/backups.")
        return value.strip()
    if kind == "bool":
        if not isinstance(value, bool):
            raise ApiError(400, f"{label}: expected on or off.")
        return value
    if kind.startswith("int:"):
        low, high = map(int, kind.split(":")[1:])
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ApiError(400, f"{label}: expected a whole number from {low} to {high}.")
        return value
    if kind.startswith("choice:"):
        choices = kind.split(":", 1)[1].split("|")
        if value not in choices:
            raise ApiError(400, f"{label}: expected one of {', '.join(choices)}.")
        return value
    if kind == "ids":
        if not isinstance(value, list) or len(value) > 50 or not all(re.fullmatch(r"\d{15,21}", str(v)) for v in value):
            raise ApiError(400, f"{label}: expected Discord IDs (long numbers).")
        ids = list(dict.fromkeys(int(v) for v in value))
        if not ids:
            raise ApiError(400, f"{label}: keep at least one.")
        return ids
    raise ApiError(400, f"{label} can't be changed here.")


async def _apply(bot, changes: dict) -> None:
    """Makes live settings take effect now."""
    if "presence" in changes:
        presence = changes["presence"]
        activity = discord.Activity(type=discord.ActivityType.watching, name=presence) if presence else None
        try:
            await bot.change_presence(activity=activity)
        except Exception as e:  # not connected yet, rate limited
            log_warning(bot, f"Couldn't update the presence: {e}")
    if "log_level" in changes:
        bot.log.setLevel(logging.DEBUG if changes["log_level"] == "DEBUG" else logging.INFO)
    music = bot.get_cog("MusicCog")
    if music is not None:
        if "music_channel_ids" in changes:
            music.music_channel_ids = changes["music_channel_ids"]
        for player in getattr(getattr(music, "music_manager", None), "players", {}).values():
            if "inactivity_duration" in changes:
                player.inactivity_duration = changes["inactivity_duration"]
            if "max_media_duration" in changes:
                player.max_media_duration = changes["max_media_duration"]
            if "media_volume" in changes:
                player.set_volume(changes["media_volume"])
    core = bot.get_cog("CoreCog")
    if core is not None and "guild_whitelist" in changes:
        core.guild_whitelist = changes["guild_whitelist"]
    backup = bot.get_cog("BackupCog")
    if backup is not None and {"backup_enabled", "backup_interval_hours"} & set(changes):
        backup.reschedule()


def _shown(value) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 120 else text[:117] + "..."


async def save_settings(request: web.Request):
    """{changes: {key: value}}: validates, saves to config.json and applies live settings."""
    bot = _bot(request)
    body = await _body(request)
    raw = body.get("changes")
    await _require_owner(request, "Change settings",
                         ", ".join(sorted(str(k)[:40] for k in raw)[:20]) if isinstance(raw, dict) else "")
    if not isinstance(raw, dict) or not raw:
        raise ApiError(400, "Nothing to save.")
    changes = {key: _validate(key, value) for key, value in raw.items()}
    changes = {k: v for k, v in changes.items() if bot.config.get(k) != v}
    if changes:
        before = {k: bot.config.get(k) for k in changes}
        await asyncio.to_thread(update_config, bot.config_file, changes)
        bot.config.update(changes)
        await _apply(bot, changes)
        await _audit(request, "Changed settings", "; ".join(
            f"{SETTINGS[k][0]}: {_shown(before[k])} → {_shown(v)}" for k, v in sorted(changes.items())))
        log_info(bot, f"Admin: changed settings {', '.join(sorted(changes))}.")
    restart = sorted(k for k in changes if SETTINGS[k][2] == "restart")
    return web.json_response({"ok": True, "changed": sorted(changes), "restart_needed": restart})


async def restart(request: web.Request):
    """{confirm: true}: restarts the bot process (it starts itself again; see main.py)."""
    user = _owner(request)
    bot = _bot(request)
    body = await _body(request)
    if body.get("confirm") is not True:
        raise ApiError(400, "Confirm the restart.")
    if not is_owner(bot, user):
        last = await request.app[KEY_AUDIT].last("Restarted the bot")
        wait = last + timedelta(minutes=ADMIN_RESTART_MINUTES) - datetime.now(timezone.utc) if last else None
        if wait and wait.total_seconds() > 0:
            await _audit(request, "Restart the bot", "Too soon after the last restart", denied=True)
            minutes = max(1, round(wait.total_seconds() / 60))
            raise ApiError(429, f"The bot was restarted less than {ADMIN_RESTART_MINUTES} minutes ago. "
                                f"Admins can restart it again in about {minutes} min.")
    await _audit(request, "Restarted the bot")
    log_warning(bot, "Admin: restarting the bot from the web UI.")
    bot.restart_requested = True

    async def stop_soon():
        await asyncio.sleep(1)  # let this response go out first
        await bot.stop_bot()

    task = asyncio.ensure_future(stop_soon())
    request.app[KEY_WEB]._tasks.add(task)
    task.add_done_callback(request.app[KEY_WEB]._tasks.discard)
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- permissions
def _user_json(bot, user_id: int) -> dict:
    """An admin as the page shows them: their Discord name and avatar when the bot can see them."""
    user = bot.get_user(user_id) if hasattr(bot, "get_user") else None
    if user is None:
        for guild in getattr(bot, "guilds", []):
            if (user := guild.get_member(user_id)) is not None:
                break
    avatar = getattr(getattr(user, "display_avatar", None), "url", None) if user else None
    return {"id": str(user_id), "name": (getattr(user, "global_name", None) or getattr(user, "display_name", None)
                                         or getattr(user, "name", None)) if user else None, "avatar": avatar}


async def permissions(request: web.Request):
    _owner(request)
    bot = _bot(request)
    return web.json_response({"owner": _user_json(bot, int(bot.config.get("owner_id") or 0)),
                              "admins": [_user_json(bot, i) for i in admin_ids(bot)],
                              "can_edit": is_owner(bot, current_user(request))})


async def _save_admins(request: web.Request, ids: list[int]):
    bot = _bot(request)
    await asyncio.to_thread(update_config, bot.config_file, {"admin_ids": ids})
    bot.config["admin_ids"] = ids


async def add_admin(request: web.Request):
    """{user_id}: approves a Discord account as an admin. Owner only."""
    bot = _bot(request)
    body = await _body(request)
    value = str(body.get("user_id") or "").strip()[:40]
    await _require_owner(request, "Add an admin", value)
    if not re.fullmatch(r"\d{15,21}", value):
        raise ApiError(400, "Expected a Discord user ID (a long number).")
    user_id = int(value)
    if user_id == int(bot.config.get("owner_id") or 0):
        raise ApiError(400, "That's you: the owner can always use this page.")
    ids = admin_ids(bot)
    if user_id in ids:
        raise ApiError(409, "That account is already an admin.")
    if len(ids) >= MAX_ADMINS:
        raise ApiError(400, f"At most {MAX_ADMINS} admins.")
    await _save_admins(request, ids + [user_id])
    added = _user_json(bot, user_id)
    await _audit(request, "Added an admin", f"{added['name'] or 'Unknown account'} ({user_id})")
    log_info(bot, f"Admin: approved {user_id} as an admin.")
    return web.json_response({"ok": True, "admin": _user_json(bot, user_id)})


async def remove_admin(request: web.Request):
    """Takes admin access away from a Discord account. Owner only."""
    await _require_owner(request, "Remove an admin", request.match_info["user_id"][:40])
    bot = _bot(request)
    try:
        user_id = int(request.match_info["user_id"])
    except ValueError:
        raise ApiError(400, "Bad user ID.")
    ids = admin_ids(bot)
    if user_id not in ids:
        raise ApiError(404, "That account isn't an admin.")
    await _save_admins(request, [i for i in ids if i != user_id])
    await _audit(request, "Removed an admin", f"{_user_json(bot, user_id)['name'] or 'Unknown account'} ({user_id})")
    log_info(bot, f"Admin: removed {user_id} from the admins.")
    return web.json_response({"ok": True})


# -------------------------------------------------------------------- console
async def console(request: web.Request):
    """The console's newest lines, read-only: ?after=<n> returns only lines after line n. Owner only."""
    await _require_owner(request, "Open the server console")
    try:
        after = int(request.query.get("after", 0))
    except ValueError:
        raise ApiError(400, "Bad position.")
    lines, last = CONSOLE.after(after)
    return web.json_response({"lines": [{"n": n, "text": t} for n, t in lines], "last": last},
                             headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------- audit
async def audit(request: web.Request):
    """The audit log, newest first: ?before=<id> pages, ?denied=1 keeps refused attempts. Owner only."""
    await _require_owner(request, "Read the audit log")
    try:
        before = int(request.query["before"]) if "before" in request.query else None
    except ValueError:
        raise ApiError(400, "Bad page.")
    rows = await request.app[KEY_AUDIT].entries(before, request.query.get("denied") == "1", AUDIT_PAGE + 1)
    items = [{**r, "at": _utc_iso(r["at"]), "user_id": str(r["user_id"]), "denied": bool(r["denied"]),
              "guild_id": str(r["guild_id"]) if r["guild_id"] is not None else None} for r in rows[:AUDIT_PAGE]]
    return web.json_response({"items": items, "more": len(rows) > AUDIT_PAGE})


def add_admin_routes(app: web.Application, bot) -> None:
    app[KEY_ADMIN] = AdminData(bot.db)
    app[KEY_AUDIT] = AuditLog(bot.data_dir / "admin_audit.db")
    r = app.router
    r.add_get("/api/admin/overview", overview)
    r.add_get("/api/admin/settings", settings)
    r.add_post("/api/admin/settings", save_settings)
    r.add_post("/api/admin/restart", restart)
    r.add_get("/api/admin/permissions", permissions)
    r.add_post("/api/admin/permissions/add", add_admin)
    r.add_post("/api/admin/permissions/{user_id}/remove", remove_admin)
    r.add_get("/api/admin/audit", audit)
    r.add_get("/api/admin/console", console)
    r.add_get("/api/admin/backups", backups)
    r.add_get("/api/admin/backups/remote", remote_backups)
    r.add_post("/api/admin/backups/run", run_backup)
    r.add_get("/api/admin/backups/{name}/download", download_backup)
    r.add_post("/api/admin/backups/{name}/check", check)
    r.add_post("/api/admin/backups/{name}/restore", restore)
    r.add_post("/api/admin/backups/{name}/delete", delete_backup)
    g = "/api/admin/guilds/{guild_id}"
    r.add_get(f"{g}/plays", plays)
    r.add_post(f"{g}/plays/delete", delete_plays)
    r.add_post(f"{g}/plays/delete-matching", delete_matching)
    r.add_get(f"{g}/trash", trash)
    r.add_post(f"{g}/trash/{{batch_id}}/restore", restore_trash)
    r.add_get(f"{g}/people", people)
    r.add_post(f"{g}/people/{{user_id}}/erase", erase_person)
    r.add_get(f"{g}/commands", commands)
    r.add_post(f"{g}/commands/reset", reset_commands)
    r.add_post(f"{g}/range/count", count_range)
    r.add_post(f"{g}/range/delete", delete_range)
    r.add_get(f"{g}/export/{{table}}.csv", export_csv)
