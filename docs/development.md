# Development

[← Back to the README](../README.md)

## Layout
| Path | What it does |
|---|---|
| `cogs/Music/music_player.py` | `MusicPlayer`: the control API (`play`, `pause`, `resume`, `skip`, `stop`, `replay_current`, `like`, `set_volume`, `change_speed`, `seek`, `queue_snapshot`, `now_playing`), the yt-dlp → FFmpeg stream, and the player message. Commands and buttons both call it. `add_listener` reports state changes (track start/end, pause, resume, stop, queue, volume, speed, seek) |
| `cogs/Music/music_stats.py` | All music SQL (requests, likes, skips, stats queries) |
| `utils/db.py` | SQLite helper (WAL mode; async calls run in a worker thread) |
| `utils/charts.py` | Stats charts, rendered in a worker process so playback never stutters |
| `utils/config.py`, `utils/discord_helpers.py` | Config schema and updates; embeds, formatting, joining voice |
| `utils/terminal_cmds.py` | Console commands (one table, `COMMANDS`) |
| `cogs/Web/` | Web UI server (aiohttp on the bot's event loop): Discord login (`auth.py`), REST + WebSocket API and access rules (`web_server.py`), song lookups and MP3 streams for the browser player (`web_audio.py`), start/stop (`web_cog.py`), and the admin page: its routes and settings (`admin.py`), its SQL, including the deleted-plays trash (`admin_data.py`), and the audit log (`audit.py`) |
| `web/` | The React + TypeScript frontend (Vite). `web/dist` is the built page the bot serves |
| `cogs/Backup/` | Stats database backups: copy, check, rotate and rclone upload (`backup.py`), the schedule and `/backup` (`backup_cog.py`) |

Creating a [Cog](https://discordpy.readthedocs.io/en/stable/ext/commands/cogs.html) is the easiest way to add your own commands: every `cogs/**/*cog.py` is loaded at startup, and a cog that fails to load is logged and skipped.

## Tests
```powershell
venv\Scripts\python -m pip install -r requirements-dev.txt
venv\Scripts\python -m pytest
```
The tests use fakes instead of Discord. Tests marked `slow` play real audio through FFmpeg (no network needed) to check timing; skip them with `-m "not slow"`. When Node.js 22.18 or newer is installed, the suite also runs the web page's own tests (`web/tests`); otherwise that test is skipped.

## Web frontend
Needs [Node.js](https://nodejs.org/) LTS. After changing anything in `web/src`, rebuild and commit `web/dist`:
```powershell
cd web
npm install
npm run build
npm test
```
`npm test` runs the page's unit tests in `web/tests` with Node's built-in test runner. `npm run dev` serves the page with live reload on http://localhost:5173 and forwards `/api` and `/auth` to the bot on port 8080 (log in through the bot's own address first, since the login redirect goes to `web_public_url`).

## Why Python 3.14?
Discord requires end-to-end encrypted voice (DAVE). discord.py 2.7.1 handles it through the `davey` package, but `davey` 0.2 changed its API, and with it the bot appears to speak while listeners hear nothing. `requirements.txt` pins `davey<0.2`, and `davey` 0.1.x has no build for Python 3.15.

When a discord.py release supports `davey` 0.2:
1. set `PY_VERSION=3.15` in `start.bat` (and `start.sh`)
2. remove the `davey` line from `requirements.txt`
3. run `start.bat`, which rebuilds the `venv`
