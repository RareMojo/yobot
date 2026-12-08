# Music web UI

[← Back to the README](../README.md)

A web page for the music player in each server. It updates live and stays in sync with the buttons and commands in Discord, and it works on phones too. It can also play the music itself, right in your browser.

- [Using it](#using-it)
- [Who can do what](#who-can-do-what)
- [Set it up](#set-it-up)
- [Reaching it from the internet](#reaching-it-from-the-internet)
- [Admin page](#admin-page)

## Using it

- **Play in: Discord / Browser** (at the top of the player page):
  - **Discord** controls the bot in your voice channel.
  - **Browser** is your own player on the page: request songs, queue them, skip, pause, jump around and change speed, all just for you. The bot streams each song to your browser (it downloads and converts it, like it does for Discord). These plays show up in the history and stats with a **Browser** badge. The song, where you were in it, its speed and your queue are kept in this browser for each server (for up to a week), so reloading or reopening the page brings them back, paused: press play to carry on. **Stop** forgets them.
  - **Listen along to Discord** (in Browser mode, while the bot is playing) plays what the bot is playing in Discord, in step with it, so you can listen without joining voice. Pauses, skips, jumps and speed changes follow the bot; the volume is your own.
  - If you aren't in a voice channel, the page starts in Browser mode (Discord needs you in voice). Otherwise it starts in Discord mode, and you can switch any time.
- **Player:** the current song with its artwork, requester, progress and speed, plus the same controls as the player buttons: pause/resume, skip, stop, replay, like, 🐢/🐇 and volume. Click or drag anywhere on the progress bar to jump to that time in the song (or focus it and use the arrow keys for 5-second steps); it works while paused too.
- **Request a song:** search or paste a URL, and pick slow, normal or fast.
- **Up next:** what's coming up and who asked for it. A long queue scrolls inside the box.
- **Play history:** every song ever requested, newest first, grouped by day, loading more as you scroll. Filter it to just your requests, or search it by song title (every word you type must appear, in any order). Each song has small icon buttons (on desktop they appear when you point at the row):
  - ▶ plays it again at the speed it was played,
  - **1×** plays it again at normal speed (on songs that were played slow or fast),
  - ♡ likes it; press again to take the like back. A liked heart stays visible.
- **Stats tab:** songs played, listening time, different songs, listeners, likes and skips; most played, top listeners, most liked and most skipped; and a day-by-hour chart of when the server listens, in your time zone. For the last 7 days, 30 days, year or all time, and for everyone or just you.

## Who can do what
- You log in with your Discord account and see the servers you share with the bot.
- Only people **in the bot's voice channel** can use the controls; everyone else can watch.
- When the bot isn't in voice, anyone **in a voice channel** can request a song, and the bot joins **their** channel (like `/play`). The player message goes to the first configured music channel.
- **Anyone** who shares the server can see its history and stats, like songs from the history, use the browser player and listen along. The bot streams at most 6 songs to browsers at once (2 per person), so its own Discord playback stays smooth.

## Set it up
1. In the [Developer Portal](https://discord.com/developers/applications), open your application → **OAuth2**:
   - copy the **Client Secret** and add it to `.env` as `DISCORD_CLIENT_SECRET=...`,
   - under **Redirects**, add `<web_public_url>/auth/callback` (for a first local test: `http://localhost:8080/auth/callback`).
2. In `configs/config.json` set `"web_enabled": true` and `web_public_url` (see [Configuration](configuration.md)), then restart the bot. The log shows `Web UI listening on ...`.
3. Open `web_public_url` and log in. In Discord, `/web` gives anyone a button that opens it.

Sessions are kept in memory, so restarting the bot logs everyone out. The built page (`web/dist`) is committed, so running the bot doesn't need Node.js.

## Reaching it from the internet
Keep `web_host` at `127.0.0.1` and run a tunnel that gives you a fixed HTTPS address pointing at `http://localhost:8080`, for example a [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) on your own domain or an [ngrok](https://ngrok.com/) static domain. Set `web_public_url` to that `https://` address and register its `/auth/callback` redirect. Don't open the port on your router directly: the tunnel provides HTTPS, and login cookies are only marked secure on an `https://` URL.

With a Cloudflare Tunnel, point the route's service at **`http://127.0.0.1:8080`**. Use `http`, not `https`: the bot speaks plain HTTP and the tunnel adds HTTPS, so an `https` service gives a 502 error. Use `127.0.0.1`, not `localhost`, which can resolve to the IPv6 address the bot doesn't listen on. A free Cloudflare rate-limiting rule on the `/api/` and `/auth/` paths (for example 40 requests per 10 seconds per IP, then block) stops floods before they reach the bot without getting in the way of normal use.

## Admin page

The bot's owner (`owner_id` in `configs/config.json`) and the admins they approve get an **Admin** tab in the web UI. Nobody else sees it, and the server refuses its requests from anyone else. **Stats** and **History** act on the server picked in the top bar; the other sections are for the whole bot. **Restart bot** (top right) restarts it.

- **Stats:** download the music plays/likes/skips or the command uses as CSV files; delete everything recorded between two days (count first, then delete); erase one person's data in that server; reset the counts of one command or all of them. These deletions are permanent, so make a backup first if you might want the data back.
- **History:** filter the plays by title words, who requested them and days, then delete single plays, the ones you tick (up to 500 at a time) or every match. The likes and skips made while a deleted song played go with it. Deleted plays stay under **Recently deleted** for 7 days, where **Restore** puts them back.
- **Backups:** when the next scheduled backup runs and how the last one went, **Back up now**, and the copies on the bot's machine (download, restore, delete). With `backup_remote` set, **Show** lists the copies there too (restore, delete). A restore first checks the copy (it must open, pass SQLite's integrity check and hold the stats), shows what it holds, and asks you to type `restore`. It then backs up the current stats and copies the backup into the live database, so the bot keeps running and you can undo it by restoring that new backup. Only the owner can delete backups.
- **Permissions:** who can use the page. The owner adds an admin by their Discord user ID (Developer Mode → right-click them → Copy User ID) and can remove them again; the list is saved as `admin_ids` in `configs/config.json`, so it can also be edited there (restart after editing the file). Admins see the list read-only.
- **Settings** (owner only): every option in `configs/config.json` except `owner_id` (change that in the file) and `admin_ids` (see Permissions). **Live** ones take effect when you save; **After restart** ones the next time the bot starts. Server and channel ID lists are chips: paste an ID and press Enter to add it (repeat for more), × removes one. **Restart bot** stops the bot and starts it again (it warns you if music is playing); the page reloads when it's back, and everyone has to log in again. The restart needs no `sudo`: the bot starts itself again in the same process, so systemd keeps it running.
- **Server console** (owner only): what the bot prints to its console (the terminal, or the journal under systemd), live and read-only, with a filter and pause. It holds the last 2,000 lines since the bot started; colour codes are removed.
- **Audit log** (owner only): every change made on the page, by whom and when (settings show old → new values), and every refused attempt: an admin trying something owner-only, or someone who isn't an admin opening the page (at most once per person every 10 minutes). Entries are kept for a year in `data/admin_audit.db`, apart from the stats database, so restoring a backup or erasing someone's stats doesn't touch it.

**What admins can't do** (only the owner can): open Settings, the Server console or the Audit log, add or remove admins, delete backups, or restart the bot more than once every 30 minutes.

`backup_remote` must be a remote from `rclone config` and a folder (like `gdrive:YoBot/backups`). Inline backends such as `:sftp,host=...:`, rclone options and `..` are refused, and backups aren't uploaded to a remote that doesn't fit. CSV exports put a `'` before cells starting with `=`, `+`, `-` or `@`, so song titles or names can't run as formulas in a spreadsheet.
