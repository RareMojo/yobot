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

The music player is controlled with reaction buttons on the "Now Playing" message: ⏮️ replay, ▶️ resume, ⏸️ pause, ⏹️ stop, ⏭️ skip, ❤️ like.

`/prune <amount>` deletes the bot's own messages but leaves song requests and the player alone.

### Logging & Terminal Commands
YoBot uses a custom logging module to handle the terminal log, log files, and terminal commands.

Type these into the bot's console window while it is running:

| Command | Description |
|---|---|
| `help` | Lists terminal commands |
| `reload` | Syncs slash commands with Discord |
| `setbotname`, `setavatar`, `setpresence`, `setowner` | Change the bot's profile and owner |
| `debug` | Toggles debug logging |
| `ping` | Pongs |
| `wipebot` | Wipes the bot's configuration (asked again on next launch) |
| `exit` | Shuts the bot down cleanly |

You can create new terminal commands in `utils/terminal_cmds.py`.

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
2. Under **Bot → Privileged Gateway Intents**, enable **Presence**, **Server Members**, and **Message Content**. The bot requests all intents and will not log in without them.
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
`start.bat` creates a placeholder `.env` on the first run if one is missing. Only `DISCORD_TOKEN` is used.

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
    "guild_whitelist": [123456789012345678]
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

To get IDs, turn on **Developer Mode** in Discord (Settings → Advanced), then right-click a user, server, or channel and choose **Copy ID**.

### YouTube cookies (optional)
If YouTube blocks requests ("Sign in to confirm you're not a bot"), export your YouTube cookies in Netscape format to `configs/cookies.txt`. The bot uses the file automatically when it exists, and it is gitignored. Cookies from a YouTube Premium account also skip the wait for pre-roll ads, so songs start faster.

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
| New slash commands don't show up | Type `reload` in the bot console |
| A slash command fails with "Unknown interaction" or 503 | Usually Discord-side. Try again, and check [discordstatus.com](https://discordstatus.com) |

### Why Python 3.14?
Discord requires end-to-end encrypted voice (DAVE). discord.py 2.7.1 handles it through the `davey` package, but `davey` 0.2 changed its API, and with it the bot appears to speak while listeners hear nothing. `requirements.txt` pins `davey<0.2`, and `davey` 0.1.x has no build for Python 3.15.

When a discord.py release supports `davey` 0.2:
1. set `PY_VERSION=3.15` in `start.bat`
2. remove the `davey` line from `requirements.txt`
3. run `start.bat`, which rebuilds the `venv`

<br>

## Linux
`start.sh` creates a venv with `python3` and starts the bot. Make sure `python3` is 3.12–3.14 and that `ffmpeg` and `deno` are installed. `start.sh` has not been updated for the changes above and still writes unused OpenAI keys into a new `.env`.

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
