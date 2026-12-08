# Backups

[← Back to the README](../README.md)

The play history, likes and command stats all live in `data/server_stats.db`. The bot copies it into `data/backups` every `backup_interval_hours` (6 by default) and keeps the newest `backup_keep` (28, about a week). The copies are taken with SQLite's backup API, so they are consistent even while the bot is writing, and each one is checked before it is kept. A copy on the same SD card won't survive the card dying, so set `backup_remote` to send every copy to Google Drive (or any other storage [rclone](https://rclone.org/) supports) too. `/backup` (owner only) or **Back up now** on the [Admin page](web-ui.md#admin-page) makes a copy right away and tells you how it went; the log has a line for every backup.

## Sending backups to Google Drive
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

### Your own Google client ID
rclone's guide: [Making your own client_id](https://rclone.org/drive/#making-your-own-client-id). In short:
1. In the [Google Cloud console](https://console.cloud.google.com/), create a project (e.g. "YoBot backups") and enable the **Google Drive API** for it.
2. Under **Google Auth Platform**, set up the consent screen: app name, your email, audience **External**. Add your own Google account as a test user, then press **Publish app**. While the app is only in testing, Google expires its logins after 7 days and backups would stop uploading. The `drive.file` scope needs no verification by Google.
3. Under **Clients**, create a client of type **Desktop app** and copy its client ID and secret.
4. If the `gdrive` remote already exists, give it the new client: `rclone config`, then `e` to edit `gdrive`. Paste the ID and secret, keep the other answers, and answer `y` to refreshing the token. Then authorize again with `rclone authorize` on your computer, as above.

rclone keeps its login in `~/.config/rclone/rclone.conf` of the user the bot runs as. Treat that file like a password. Copies older than `backup_remote_keep_days` (30) are deleted from Drive; the newest copies in `data/backups` are never touched by that.

## Restoring a backup
The [Admin page](web-ui.md#admin-page) restores a backup in a few clicks while the bot runs. To do it by hand (for example when the bot won't start):
1. Pick a copy. Local ones: `ls data/backups`. On Drive: `rclone lsl gdrive:YoBot/backups`, then download one with `rclone copy gdrive:YoBot/backups/server_stats-20261207-120000Z.db .` (the name is the backup time in UTC).
2. Check it: `venv/bin/python -c "import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute('PRAGMA integrity_check').fetchone()[0])" server_stats-20261207-120000Z.db` should print `ok`.
3. Stop the bot: `sudo systemctl stop yobot` (or close it on Windows).
4. Move the current database **and its `-wal` and `-shm` files** out of the way, so leftovers of the old database can't be applied to the restored one:
   `mkdir -p data/replaced && mv data/server_stats.db* data/replaced/`
5. Put the copy in place: `cp server_stats-20261207-120000Z.db data/server_stats.db`
6. Start the bot: `sudo systemctl start yobot`, then check the history in the web UI or with `/musicstats`. Delete `data/replaced` once you're happy.

On Windows use the same steps with `venv\Scripts\python`, `move` and `copy`.
