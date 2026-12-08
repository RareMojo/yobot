# Configuration

[← Back to the README](../README.md)

Settings live in `configs/config.json`. This file is gitignored. The first launch writes it with defaults, and if a later version adds a setting, the next launch asks for it (or fills in its default) without touching the rest. The owner can also change most settings on the web UI's [Admin page](web-ui.md#admin-page).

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
    "admin_ids": [],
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
| `admin_ids` | Discord user IDs that may use the web UI's [Admin page](web-ui.md#admin-page) besides you (default none). Add them on the page's **Permissions** section or here |
| `web_enabled` | Run the music web UI (also needs `DISCORD_CLIENT_SECRET` in `.env`) |
| `web_host`, `web_port` | Where the web UI listens. Keep `127.0.0.1` and let a tunnel reach it |
| `web_public_url` | The address people open, e.g. `https://music.example.com`. Login redirects go to `<web_public_url>/auth/callback` |
| `backup_enabled` | Back up the stats database (`data/server_stats.db`) into `data/backups` |
| `backup_interval_hours`, `backup_keep` | How often to back it up, and how many copies to keep in `data/backups` |
| `backup_remote` | Where to upload each copy with [rclone](https://rclone.org/), e.g. `gdrive:YoBot/backups`. Empty: local copies only. See [Backups](backups.md) |
| `backup_remote_keep_days` | Copies older than this are deleted from `backup_remote` |

To get IDs, turn on **Developer Mode** in Discord (Settings → Advanced), then right-click a user, server, or channel and choose **Copy ID**.

## YouTube cookies (optional)
If YouTube blocks requests ("Sign in to confirm you're not a bot"), export your YouTube cookies in Netscape format to `configs/cookies.txt`. The bot uses the file automatically when it exists, and it is gitignored. Cookies from a YouTube Premium account also skip the wait for pre-roll ads, so songs start faster.

## Terminal commands
Type these into the bot's console window while it is running (there is no console when it runs as a [service](raspberry-pi.md)):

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
