<br/>
<p align="center">

  <img align="center" width="250" height="250" src="https://i.imgur.com/yPfALyd.png">

  <h3 align="center">YoBot</h3>

  <p align="center">
    Customization Made Simple, YoBot, yo style!
    <br/>
  </p>
</p>

<br>

## Features

### Accessibility
YoBot is meant to be deployed without any knowledge of Python, Discord.py, or programming.

The base bot has some basic functionality and can be used as is.

You can even try to create your own extensions without touching <i>ANY</i> of the source code. Creating a [Cog](https://discordpy.readthedocs.io/en/stable/ext/commands/cogs.html) extension is a great way to learn Python and Discord.py without having to worry about the rest of the bot.

### Included cogs

| Cog | Commands |
|---|---|
| **Core** | `/helpyobot`, `/prune`, `/commandstats`, `/chickensandwich` |
| **Music** | `/play`, `/slowplay`, `/fastplay`, `/replay`, `/stop`, `/skip`, `/queue`, `/clear`, `/volume`, `/musicstats` |
| **Quotes** | `/quote`, `/getquote`, `/addquote`, `/delquote`, `/listquotes` |
| **Web** | `/web` (a link to the music web UI, see [Music web UI](#music-web-ui)) |
| **Backup** | `/backup` (owner only: back up the stats database now, see [Backups](#backups)) |

The music player is controlled with reaction buttons on the "Now Playing" message: ⏮️ replay, ▶️ resume, ⏸️ pause, ⏹️ stop, ⏭️ skip, 🐢 slower, 🐇 faster, ❤️ like.

🐢 and 🐇 step the current song between slow (0.75x), normal and fast (1.25x) without restarting it. The bot removes your reaction after each press so you can press again; that needs the **Manage Messages** permission in the music channel.

`/prune <amount>` deletes the bot's own messages but leaves song requests and the player alone.

### Logging & Terminal Commands
YoBot uses a custom logging module to handle the terminal log, log files, and terminal commands.

Type these into the bot's console window while it is running:

| Command | Description |
|---|---|
| `help` | Lists terminal commands |
| `reload` | Syncs slash commands with Discord. The bot also does this by itself at startup whenever its commands have changed |
| `setbotname`, `setavatar`, `setpresence`, `setowner` | Change the bot's profile and owner |
| `debug` | Toggles debug logging |
| `ping` | Pongs |
| `wipebot` | Wipes the bot's configuration (asked again on next launch) |
| `exit` | Shuts the bot down cleanly |

Type `aliases` for the short forms. To add a terminal command, write an async function in `utils/terminal_cmds.py` and add it to the `COMMANDS` table there.

> :warning: *Please follow security guidelines!*

<br>

## Installation (Windows)

### 1. Prerequisites

| Requirement | Why | Install |
|---|---|---|
| **Python 3.14** | The bot runs on 3.14 (see [Why Python 3.14?](#why-python-314)) | `py install 3.14` with the [Python install manager](https://www.python.org/downloads/windows/) |
| **FFmpeg** | Decodes audio for the music player | `winget install Gyan.FFmpeg` |
| **Deno** | Lets yt-dlp solve YouTube's JavaScript challenges | `winget install DenoLand.Deno` |
| **Git** | To clone and update the bot | `winget install Git.Git` |

Open a **new** terminal after installing so FFmpeg and Deno are on your `PATH`.

### 2. Create the Discord application
1. Create an application and bot in the [Discord Developer Portal](https://discord.com/developers/applications).
2. Under **Bot → Privileged Gateway Intents**, enable **Server Members** and **Message Content**. The bot will not log in without them. (**Presence** is not needed.)
3. Invite the bot to your server with the `bot` and `applications.commands` scopes.

### 3. Get the code and add your token
```powershell
git clone https://github.com/RareMojo/yobot.git
cd yobot
```

Create a file named `.env` in the project folder:
```
DISCORD_TOKEN=your_bot_token
```
`start.bat` creates a placeholder `.env` on the first run if one is missing. `DISCORD_TOKEN` is the only required value; the optional web UI also reads `DISCORD_CLIENT_SECRET` (see [Music web UI](#music-web-ui)).

### 4. First launch
Run `start.bat`. It will:
- create a `venv` with Python 3.14 (or rebuild it if it was made with another Python version)
- install `requirements.txt`
- start the bot

On the very first launch, the console asks for:
- your name and Discord user ID
- the bot's name
- the music text channel ID(s)
- the server ID(s) the bot may join (`guild_whitelist`)

It then writes `configs/config.json` with defaults for everything else. If a later version adds a setting, the next launch asks for it (or fills in its default) without touching the rest of your config.

<br>

## Configuration

Settings live in `configs/config.json`. This file is gitignored.

```json
{
    "owner_name": "YourName",
    "owner_id": 123456789012345678,
    "prefix": "/",
    "bot_name": "yobot",
    "presence": "",
    "log_level": "INFO",
    "update_bot": true,
    "inactivity_duration": 300,
    "max_media_duration": 3600,
    "media_volume": 10,
    "music_channel_ids": [123456789012345678],
    "guild_whitelist": [123456789012345678],
    "web_enabled": false,
    "web_host": "127.0.0.1",
    "web_port": 8080,
    "web_public_url": "http://localhost:8080",
    "backup_enabled": true,
    "backup_interval_hours": 6,
    "backup_keep": 28,
    "backup_remote": "",
    "backup_remote_keep_days": 30
}
```

| Key | Meaning |
|---|---|
| `owner_id` | Your Discord user ID |
| `log_level` | `INFO` or `DEBUG` |
| `update_bot` | Push the bot's name, avatar, and presence to Discord on the next start |
| `inactivity_duration` | Seconds of silence before the bot leaves voice |
| `max_media_duration` | Longest song allowed, in seconds |
| `media_volume` | Default volume, 0–100 (also set by `/volume`) |
| `music_channel_ids` | Text channels where music commands are allowed |
| `guild_whitelist` | Servers the bot may stay in. It leaves any other server it is added to |
| `admin_ids` | Discord user IDs that may use the web UI's [Admin page](#admin-page) besides you (default none). Add them on the page's **Permissions** section or here |
| `web_enabled` | Run the music web UI (also needs `DISCORD_CLIENT_SECRET` in `.env`) |
| `web_host`, `web_port` | Where the web UI listens. Keep `127.0.0.1` and let a tunnel reach it |
| `web_public_url` | The address people open, e.g. `https://music.example.com`. Login redirects go to `<web_public_url>/auth/callback` |
| `backup_enabled` | Back up the stats database (`data/server_stats.db`) into `data/backups` |
| `backup_interval_hours`, `backup_keep` | How often to back it up, and how many copies to keep in `data/backups` |
| `backup_remote` | Where to upload each copy with [rclone](https://rclone.org/), e.g. `gdrive:YoBot/backups`. Empty: local copies only |
| `backup_remote_keep_days` | Copies older than this are deleted from `backup_remote` |

To get IDs, turn on **Developer Mode** in Discord (Settings → Advanced), then right-click a user, server, or channel and choose **Copy ID**.

### YouTube cookies (optional)
If YouTube blocks requests ("Sign in to confirm you're not a bot"), export your YouTube cookies in Netscape format to `configs/cookies.txt`. The bot uses the file automatically when it exists, and it is gitignored. Cookies from a YouTube Premium account also skip the wait for pre-roll ads, so songs start faster.

## Music web UI

A web page for the music player in each server. It updates live and stays in sync with the buttons and commands in Discord, and it works on phones too. It can also play the music itself, right in your browser.

- **Play in: Discord / Browser** (at the top of the player page):
  - **Discord** controls the bot in your voice channel, as described below.
  - **Browser** is your own player on the page: request songs, queue them, skip, pause, jump around and change speed, all just for you. The bot streams each song to your browser (it downloads and converts it, like it does for Discord). These plays show up in the history and stats with a **Browser** badge. The song, where you were in it, its speed and your queue are kept in this browser for each server (for up to a week), so reloading or reopening the page brings them back, paused: press play to carry on. **Stop** forgets them.
  - **Listen along to Discord** (in Browser mode, while the bot is playing) plays what the bot is playing in Discord, in step with it, so you can listen without joining voice. Pauses, skips, jumps and speed changes follow the bot; the volume is your own.
  - If you aren't in a voice channel, the page starts in Browser mode (Discord needs you in voice). Otherwise it starts in Discord mode, and you can switch any time.

- **Player:** the current song with its artwork, requester, progress and speed, plus the same controls as the player buttons: pause/resume, skip, stop, replay, like, 🐢/🐇 and volume. Click or drag anywhere on the progress bar to jump to that time in the song (or focus it and use the arrow keys for 5-second steps); it works while paused too.
- **Request a song:** search or paste a URL, and pick slow, normal or fast.
- **Queue:** what's coming up and who asked for it.
- **Play history:** every song ever requested, newest first, grouped by day, loading more as you scroll. Filter it to just your requests, or search it by song title (every word you type must appear, in any order). Each song has small icon buttons (on desktop they appear when you point at the row):
  - ▶ plays it again at the speed it was played,
  - **1×** plays it again at normal speed (on songs that were played slow or fast),
  - ♡ likes it; press again to take the like back. A liked heart stays visible.
- **Stats tab:** songs played, listening time, different songs, listeners, likes and skips; most played, top listeners, most liked and most skipped; and a day-by-hour chart of when the server listens, in your time zone. For the last 7 days, 30 days, year or all time, and for everyone or just you.

Anyone who can see a server's player can see its history and stats, and like songs from the history.

**Who can do what**
- You log in with your Discord account and see the servers you share with the bot.
- Only people **in the bot's voice channel** can use the controls; everyone else can watch.
- When the bot isn't in voice, anyone **in a voice channel** can request a song, and the bot joins **their** channel (like `/play`). The player message goes to the first configured music channel.
- **Anyone** who shares the server can use the browser player and listen along. The bot streams at most 6 songs to browsers at once (2 per person), so its own Discord playback stays smooth.

**Set it up**
1. In the [Developer Portal](https://discord.com/developers/applications), open your application → **OAuth2**:
   - copy the **Client Secret** and add it to `.env` as `DISCORD_CLIENT_SECRET=...`,
   - under **Redirects**, add `<web_public_url>/auth/callback` (for a first local test: `http://localhost:8080/auth/callback`).
2. In `configs/config.json` set `"web_enabled": true` and `web_public_url` (see the table above), then restart the bot. The log shows `Web UI listening on ...`.
3. Open `web_public_url` and log in. In Discord, `/web` gives anyone a button that opens it.

**Reaching it from the internet:** keep `web_host` at `127.0.0.1` and run a tunnel that gives you a fixed HTTPS address pointing at `http://localhost:8080`, for example a [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) on your own domain or an [ngrok](https://ngrok.com/) static domain. Set `web_public_url` to that `https://` address and register its `/auth/callback` redirect. Don't open the port on your router directly: the tunnel provides HTTPS, and login cookies are only marked secure on an `https://` URL.

With a Cloudflare Tunnel, point the route's service at **`http://127.0.0.1:8080`**. Use `http`, not `https`: the bot speaks plain HTTP and the tunnel adds HTTPS, so an `https` service gives a 502 error. Use `127.0.0.1`, not `localhost`, which can resolve to the IPv6 address the bot doesn't listen on. A free Cloudflare rate-limiting rule on the `/api/` and `/auth/` paths (for example 40 requests per 10 seconds per IP, then block) stops floods before they reach the bot without getting in the way of normal use.

Sessions are kept in memory, so restarting the bot logs everyone out. The built page (`web/dist`) is committed, so running the bot doesn't need Node.js.

<br>

## Admin page

The bot's owner (`owner_id` in `configs/config.json`) and the admins they approve get an **Admin** tab in the web UI. Nobody else sees it, and the server refuses its requests from anyone else. **Stats** and **History** act on the server picked in the top bar; the other sections are for the whole bot. **Restart bot** (top right) restarts it.

- **Stats:** download the music plays/likes/skips or the command uses as CSV files; delete everything recorded between two days (count first, then delete); erase one person's data in that server; reset the counts of one command or all of them. These deletions are permanent, so make a backup first if you might want the data back.
- **History:** filter the plays by title words, who requested them and days, then delete single plays, the ones you tick (up to 500 at a time) or every match. The likes and skips made while a deleted song played go with it. Deleted plays stay under **Recently deleted** for 7 days, where **Restore** puts them back.
- **Backups:** when the next scheduled backup runs and how the last one went, **Back up now**, and the copies on the bot's machine (download, restore, delete). With `backup_remote` set, **Show** lists the copies there too (restore, delete). A restore first checks the copy (it must open, pass SQLite's integrity check and hold the stats), shows what it holds, and asks you to type `restore`. It then backs up the current stats and copies the backup into the live database, so the bot keeps running and you can undo it by restoring that new backup. Only the owner can delete backups.
- **Permissions:** who can use the page. The owner adds an admin by their Discord user ID (Developer Mode → right-click them → Copy User ID) and can remove them again; the list is saved as `admin_ids` in `configs/config.json`, so it can also be edited there (restart after editing the file). Admins see the list read-only. See below for what admins can't do.
- **Settings** (owner only): every option in `configs/config.json` except `owner_id` (change that in the file) and `admin_ids` (see Permissions). **Live** ones take effect when you save; **After restart** ones the next time the bot starts. Server and channel ID lists are chips: paste an ID and press Enter to add it (repeat for more), × removes one. **Restart bot** stops the bot and starts it again (it warns you if music is playing); the page reloads when it's back, and everyone has to log in again because sessions don't survive a restart. The restart needs no `sudo`: the bot starts itself again in the same process, so systemd keeps it running.
- **Server console** (owner only): what the bot prints to its console (the terminal, or the journal under systemd), live and read-only, with a filter and pause. It holds the last 2,000 lines since the bot started; colour codes are removed.
- **Audit log** (owner only): every change made on the page, by whom and when (settings show old → new values), and every refused attempt: an admin trying something owner-only, or someone who isn't an admin opening the page (at most once per person every 10 minutes). Entries are kept for a year in `data/admin_audit.db`, apart from the stats database, so restoring a backup or erasing someone's stats doesn't touch it.

**What admins can't do** (only the owner can): open Settings, the Server console or the Audit log, add or remove admins, delete backups, or restart the bot more than once every 30 minutes.

`backup_remote` must be a remote from `rclone config` and a folder (like `gdrive:YoBot/backups`). Inline backends such as `:sftp,host=...:`, rclone options and `..` are refused, and backups aren't uploaded to a remote that doesn't fit. CSV exports put a `'` before cells starting with `=`, `+`, `-` or `@`, so song titles or names can't run as formulas in a spreadsheet.

<br>

## Backups

The play history, likes and command stats all live in `data/server_stats.db`. The bot copies it into `data/backups` every `backup_interval_hours` (6 by default) and keeps the newest `backup_keep` (28, about a week). The copies are taken with SQLite's backup API, so they are consistent even while the bot is writing, and each one is checked before it is kept. A copy on the same SD card won't survive the card dying, so set `backup_remote` to send every copy to Google Drive (or any other storage [rclone](https://rclone.org/) supports) too. `/backup` (owner only) or **Back up now** on the [Admin page](#admin-page) makes a copy right away and tells you how it went; the log has a line for every backup.

### Sending backups to Google Drive
Do this once on the machine that runs the bot (the commands are for a Raspberry Pi with no screen):
1. Install rclone: `sudo apt install rclone`.
2. Run `rclone config` and answer:
   - `n` for a new remote, name it `gdrive`, and pick **Google Drive** (`drive`) as the storage.
   - For `client_id` and `client_secret`, paste your own Google client ID and secret (see [Your own Google client ID](#your-own-google-client-id) below). Left empty, rclone shares one Google project with every other rclone user, which is often rate-limited: uploads still finish, but can take minutes.
   - For the scope pick **`drive.file`**: rclone can then only see the files it creates itself, not the rest of your Drive.
   - Leave `service_account_file` empty, and answer `n` to the advanced config.
   - Answer `n` to "Use web browser to automatically authenticate", since the Pi has no browser. rclone shows an `rclone authorize "drive" "..."` command.
   - On a computer with a browser, install rclone (on Windows: `winget install Rclone.Rclone`), run that command there, sign in to Google and allow access, then paste the token it prints back into the Pi's prompt.
   - Answer `n` to the shared drive question, then `y` to keep the remote.
3. Check it: `rclone mkdir gdrive:YoBot/backups && rclone lsd gdrive:YoBot`.
4. In `configs/config.json` set `"backup_remote": "gdrive:YoBot/backups"` and restart the bot. Then run `/backup` in Discord: the reply ends with `uploaded to gdrive:YoBot/backups/...`, and the file shows up in the YoBot folder on Google Drive.

#### Your own Google client ID
rclone's guide: [Making your own client_id](https://rclone.org/drive/#making-your-own-client-id). In short:
1. In the [Google Cloud console](https://console.cloud.google.com/), create a project (e.g. "YoBot backups") and enable the **Google Drive API** for it.
2. Under **Google Auth Platform**, set up the consent screen: app name, your email, audience **External**. Add your own Google account as a test user, then press **Publish app**. While the app is only in testing, Google expires its logins after 7 days and backups would stop uploading. The `drive.file` scope needs no verification by Google.
3. Under **Clients**, create a client of type **Desktop app** and copy its client ID and secret.
4. If the `gdrive` remote already exists, give it the new client: `rclone config`, then `e` to edit `gdrive`. Paste the ID and secret, keep the other answers, and answer `y` to refreshing the token. Then authorize again with `rclone authorize` on your computer, as above.

rclone keeps its login in `~/.config/rclone/rclone.conf` of the user the bot runs as. Treat that file like a password. Copies older than `backup_remote_keep_days` (30) are deleted from Drive; the newest copies in `data/backups` are never touched by that.

### Restoring a backup
The [Admin page](#admin-page) restores a backup in a few clicks while the bot runs. To do it by hand (for example when the bot won't start):
1. Pick a copy. Local ones: `ls data/backups`. On Drive: `rclone lsl gdrive:YoBot/backups`, then download one with `rclone copy gdrive:YoBot/backups/server_stats-20261207-120000Z.db .` (the name is the backup time in UTC).
2. Check it: `venv/bin/python -c "import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute('PRAGMA integrity_check').fetchone()[0])" server_stats-20261207-120000Z.db` should print `ok`.
3. Stop the bot: `sudo systemctl stop yobot` (or close it on Windows).
4. Move the current database **and its `-wal` and `-shm` files** out of the way, so leftovers of the old database can't be applied to the restored one:
   `mkdir -p data/replaced && mv data/server_stats.db* data/replaced/`
5. Put the copy in place: `cp server_stats-20261207-120000Z.db data/server_stats.db`
6. Start the bot: `sudo systemctl start yobot`, then check the history in the web UI or with `/musicstats`. Delete `data/replaced` once you're happy.

On Windows use the same steps with `venv\Scripts\python`, `move` and `copy`.

<br>

## Troubleshooting

Logs are in `data/logs/`:
- `latest.log`: the bot log, including discord.py's own messages and full tracebacks for command errors
- `stream.log`: output from yt-dlp and FFmpeg for each song

| Problem | Fix |
|---|---|
| `start.bat` says Python 3.14 is not installed | `py install 3.14` |
| "config.json is not valid JSON" at startup | Fix the spot it names (often a trailing comma after the last item in a list), or delete the file to set up again |
| Music commands fail with a YouTube error | Update yt-dlp: `venv\Scripts\python -m pip install -U "yt-dlp[default]"`. YouTube changes often. Then try refreshing `cookies.txt` |
| "No supported JavaScript runtime" | Install Deno and open a new terminal |
| The bot joins voice but nobody hears it | Make sure `davey` is below 0.2 (`venv\Scripts\python -m pip show davey`) |
| New slash commands don't show up | Restart the bot (it syncs changed commands at startup) or type `reload` in the bot console. Discord can take a minute to show them |
| A slash command fails with "Unknown interaction" or 503 | Usually Discord-side. Try again, and check [discordstatus.com](https://discordstatus.com) |

### Why Python 3.14?
Discord requires end-to-end encrypted voice (DAVE). discord.py 2.7.1 handles it through the `davey` package, but `davey` 0.2 changed its API, and with it the bot appears to speak while listeners hear nothing. `requirements.txt` pins `davey<0.2`, and `davey` 0.1.x has no build for Python 3.15.

When a discord.py release supports `davey` 0.2:
1. set `PY_VERSION=3.15` in `start.bat`
2. remove the `davey` line from `requirements.txt`
3. run `start.bat`, which rebuilds the `venv`

<br>

## Linux
`start.sh` does the same as `start.bat`: it uses `python3.14`, rebuilds the `venv` if it was made with another Python version, creates a `.env` with `DISCORD_TOKEN` if there is none, installs `requirements.txt` and starts the bot. Install `ffmpeg` and `deno` first.

### Running it as a service (e.g. on a Raspberry Pi)
To keep the bot running without a terminal and start it at boot, run it under systemd. This is how YoBot runs on a Raspberry Pi 5 with Raspberry Pi OS Lite (64-bit).

1. Install Python 3.14 and Deno for your user (Raspberry Pi OS ships an older Python and no Deno), then build the `venv`:
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ~/.local/bin/uv python install 3.14 --preview
   curl -fsSL https://deno.land/install.sh | sh -s -- -y --no-modify-path
   ln -sf ~/.deno/bin/deno ~/.local/bin/deno
   cd ~/Code/YoBot
   ~/.local/bin/python3.14 -m venv venv
   venv/bin/pip install -r requirements.txt
   ```
2. Copy `.env`, `configs/` (and `data/` to keep your history) from your old install, and run `chmod 600 .env configs/*` so only you can read the secrets.
3. Create `/etc/systemd/system/yobot.service` (change `mojo` and the paths to your user and folder):
   ```ini
   [Unit]
   Description=YoBot Discord bot
   After=network-online.target
   Wants=network-online.target

   [Service]
   User=mojo
   WorkingDirectory=/home/mojo/Code/YoBot
   Environment=PATH=/home/mojo/.local/bin:/usr/local/bin:/usr/bin:/bin
   Environment=PYTHONUNBUFFERED=1
   ExecStart=/home/mojo/Code/YoBot/venv/bin/python main.py
   StandardInput=null
   KillSignal=SIGINT
   TimeoutStopSec=30
   Restart=on-failure
   RestartSec=10

   [Install]
   WantedBy=multi-user.target
   ```
4. `sudo systemctl daemon-reload && sudo systemctl enable --now yobot`

Use `sudo systemctl restart yobot` to restart it and `journalctl -u yobot -f` to follow its log (`data/logs/latest.log` has it too). There is no console under systemd, so terminal commands such as `reload` aren't available; the bot syncs changed slash commands at startup instead. Don't start a second copy (`start.sh` or `start.bat` elsewhere) with the same token while the service runs.

SD cards wear out, and a big system upgrade can be what finishes one off. Keep a copy of `.env`, `configs/` and `data/` somewhere else.

<br>

## Development

### Layout
| Path | What it does |
|---|---|
| `cogs/Music/music_player.py` | `MusicPlayer`: the control API (`play`, `pause`, `resume`, `skip`, `stop`, `replay_current`, `like`, `set_volume`, `change_speed`, `seek`, `queue_snapshot`, `now_playing`), the yt-dlp → FFmpeg stream, and the player message. Commands and buttons both call it. `add_listener` reports state changes (track start/end, pause, resume, stop, queue, volume, speed, seek) |
| `cogs/Music/music_stats.py` | All music SQL (requests, likes, skips, stats queries) |
| `utils/db.py` | SQLite helper (WAL mode; async calls run in a worker thread) |
| `utils/charts.py` | Stats charts, rendered in a worker process so playback never stutters |
| `utils/config.py`, `utils/discord_helpers.py` | Config schema and updates; embeds, formatting, joining voice |
| `utils/terminal_cmds.py` | Console commands (one table, `COMMANDS`) |
| `cogs/Web/` | Web UI server (aiohttp on the bot's event loop): Discord login (`auth.py`), REST + WebSocket API and access rules (`web_server.py`), song lookups and MP3 streams for the browser player (`web_audio.py`), start/stop (`web_cog.py`), and the owner's admin page: its routes and settings (`admin.py`) and its SQL, including the deleted-plays trash (`admin_data.py`) |
| `web/` | The React + TypeScript frontend (Vite). `web/dist` is the built page the bot serves |
| `cogs/Backup/` | Stats database backups: copy, check, rotate and rclone upload (`backup.py`), the schedule and `/backup` (`backup_cog.py`) |

### Tests
```powershell
venv\Scripts\python -m pip install -r requirements-dev.txt
venv\Scripts\python -m pytest
```
The tests use fakes instead of Discord. Tests marked `slow` play real audio through FFmpeg (no network needed) to check timing; skip them with `-m "not slow"`. When Node.js 22.18 or newer is installed, the suite also runs the web page's own tests (`web/tests`); otherwise that test is skipped.

### Web frontend
Needs [Node.js](https://nodejs.org/) LTS. After changing anything in `web/src`, rebuild and commit `web/dist`:
```powershell
cd web
npm install
npm run build
npm test
```
`npm test` runs the page's unit tests in `web/tests` with Node's built-in test runner. `npm run dev` serves the page with live reload on http://localhost:5173 and forwards `/api` and `/auth` to the bot on port 8080 (log in through the bot's own address first, since the login redirect goes to `web_public_url`).

<br>

## Thank You
Thank you for being interested in the YoBot project!

We're dedicated to creating a bot that's easy to customize and use, both for programmers and regular users.

If you have any questions, suggestions, or need more information, feel free to get in touch.

Thanks again for your time and happy coding!

<br>

## License
YoBot is completely open source, licensed under the [GPLv3](https://www.gnu.org/licenses/gpl-3.0.en.html) license.
See [LICENSE.md](LICENSE.md) for more information.

Logo was made with the amazing and fun to use [Stable Diffusion](https://huggingface.co/stabilityai) + [AUTOMATIC1111 Web UI](https://github.com/AUTOMATIC1111/stable-diffusion-webui)
