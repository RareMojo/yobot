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

YoBot is a Discord bot with a YouTube music player, a music web page, quotes, and stats. You can run it without knowing any Python, and add your own commands as [cogs](docs/development.md) when you want to.

## Features

| Cog | Commands |
|---|---|
| **Music** | `/play`, `/slowplay`, `/fastplay`, `/replay`, `/stop`, `/skip`, `/queue`, `/clear`, `/volume`, `/musicstats` |
| **Quotes** | `/quote`, `/getquote`, `/addquote`, `/delquote`, `/listquotes` |
| **Core** | `/helpyobot`, `/prune`, `/commandstats`, `/chickensandwich` |
| **Web** | `/web`: a link to the [music web UI](docs/web-ui.md) |
| **Backup** | `/backup` (owner only): back up the stats now, see [Backups](docs/backups.md) |

- **Player buttons** on the "Now Playing" message: ⏮️ replay, ▶️ resume, ⏸️ pause, ⏹️ stop, ⏭️ skip, 🐢 slower, 🐇 faster, ❤️ like. 🐢 and 🐇 switch the playing song between 0.75×, normal and 1.25× without restarting it (the bot needs **Manage Messages** to reset your reaction).
- **[Music web UI](docs/web-ui.md):** control the player from a browser or phone, play music in the browser itself, and browse the play history and stats. The owner and approved admins also get an [Admin page](docs/web-ui.md#admin-page).
- **[Backups](docs/backups.md)** of the stats database, optionally to Google Drive.

## Quick start (Windows)

1. **Install the prerequisites**, then open a new terminal:
   ```powershell
   py install 3.14
   winget install Gyan.FFmpeg DenoLand.Deno Git.Git
   ```
   Python must be 3.14 ([why](docs/development.md#why-python-314)). FFmpeg decodes the audio, and Deno lets yt-dlp read YouTube.
2. **Create the bot** in the [Discord Developer Portal](https://discord.com/developers/applications). Under **Bot → Privileged Gateway Intents**, turn on **Server Members** and **Message Content**. Invite it with the `bot` and `applications.commands` scopes.
3. **Get the code** and put your bot token in a file named `.env`:
   ```powershell
   git clone https://github.com/RareMojo/yobot.git
   cd yobot
   ```
   ```
   DISCORD_TOKEN=your_bot_token
   ```
4. **Run `start.bat`.** It sets up Python and the packages, then asks for your Discord user ID, the bot's name, the music channel ID(s) and the server ID(s) it may join. To get an ID, turn on **Developer Mode** in Discord (Settings → Advanced), then right-click and choose **Copy ID**.

On Linux or a Raspberry Pi, see [Linux and Raspberry Pi](docs/raspberry-pi.md).

## Configuration

Your answers go into `configs/config.json` (gitignored), along with defaults for everything else. The settings you're most likely to change:

| Key | Meaning |
|---|---|
| `music_channel_ids` | Text channels where music commands work |
| `guild_whitelist` | Servers the bot may stay in |
| `media_volume` | Default volume, 0–100 |
| `web_enabled`, `web_public_url` | Turn on the [web UI](docs/web-ui.md#set-it-up) and the address people open |
| `backup_remote` | Upload backups with rclone, e.g. `gdrive:YoBot/backups` |

All settings, YouTube cookies and the console commands: [Configuration](docs/configuration.md).

## Troubleshooting

Logs are in `data/logs/`: `latest.log` for the bot and `stream.log` for yt-dlp and FFmpeg.

| Problem | Fix |
|---|---|
| `start.bat` says Python 3.14 is not installed | `py install 3.14` |
| "config.json is not valid JSON" at startup | Fix the spot it names (often a trailing comma), or delete the file to set up again |
| Music commands fail with a YouTube error | Update yt-dlp: `venv\Scripts\python -m pip install -U "yt-dlp[default]"`, then try [YouTube cookies](docs/configuration.md#youtube-cookies-optional) |
| "No supported JavaScript runtime" | Install Deno and open a new terminal |
| The bot joins voice but nobody hears it | `davey` must be below 0.2 (`venv\Scripts\python -m pip show davey`) |
| New slash commands don't show up | Restart the bot (it syncs at startup) or type `reload` in its console. Discord can take a minute |
| "Unknown interaction" or 503 errors | Usually Discord's side. Try again, and check [discordstatus.com](https://discordstatus.com) |

## More

- [Music web UI and Admin page](docs/web-ui.md)
- [Configuration](docs/configuration.md)
- [Backups](docs/backups.md)
- [Linux and Raspberry Pi](docs/raspberry-pi.md)
- [Development](docs/development.md): code layout, tests and the web frontend

> :warning: *Please follow security guidelines!* Never share or commit `.env` or `configs/`.

## License
YoBot is open source under the [GPLv3](https://www.gnu.org/licenses/gpl-3.0.en.html) license. See [LICENSE.md](LICENSE.md).

Logo made with [Stable Diffusion](https://huggingface.co/stabilityai) + [AUTOMATIC1111 Web UI](https://github.com/AUTOMATIC1111/stable-diffusion-webui). Thanks for checking out YoBot!
