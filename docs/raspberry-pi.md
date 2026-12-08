# Linux and Raspberry Pi

[← Back to the README](../README.md)

`start.sh` does the same as `start.bat`: it uses `python3.14`, rebuilds the `venv` if it was made with another Python version, creates a `.env` with `DISCORD_TOKEN` if there is none, installs `requirements.txt` and starts the bot. Install `ffmpeg` and `deno` first.

## Running it as a service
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

SD cards wear out, and a big system upgrade can be what finishes one off. Keep a copy of `.env`, `configs/` and `data/` somewhere else, and set up [backups](backups.md).
