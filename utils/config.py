"""Config file schema, first-run prompts, updates, and the bot's folders."""
import json
from pathlib import Path


def _ask_text(prompt: str) -> str:
    return input(f"{prompt}: ").strip()


def _ask_id(prompt: str) -> int:
    while True:
        value = input(f"{prompt}: ").strip()
        if value.isdigit():
            return int(value)
        print("  Please enter a numeric Discord ID (Developer Mode > right-click > Copy ID).")


def _ask_id_list(prompt: str) -> list:
    while True:
        parts = [p.strip() for p in input(f"{prompt} (comma-separated): ").split(",") if p.strip()]
        if parts and all(p.isdigit() for p in parts):
            return [int(p) for p in parts]
        print("  Please enter one or more numeric Discord IDs, separated by commas.")


# Every config key, in file order: (key, prompt, ask function) for values only the
# user can supply, or (key, default) for values with a sensible default.
CONFIG_SCHEMA = [
    ("owner_name", "Owner name", _ask_text),
    ("owner_id", "Owner user ID", _ask_id),
    ("prefix", "/"),
    ("bot_name", "Bot name", _ask_text),
    ("presence", ""),
    ("log_level", "INFO"),
    ("update_bot", True),
    ("inactivity_duration", 300),
    ("max_media_duration", 3600),
    ("media_volume", 10),
    ("music_channel_ids", "Music text channel ID(s)", _ask_id_list),
    ("guild_whitelist", "Server ID(s) the bot may join", _ask_id_list),
    # Discord user IDs that may use the web UI's admin page besides the owner (the owner adds them there).
    ("admin_ids", []),
    # Music web UI (cogs/Web): off by default; also needs DISCORD_CLIENT_SECRET in .env.
    ("web_enabled", False),
    ("web_host", "127.0.0.1"),
    ("web_port", 8080),
    ("web_public_url", "http://localhost:8080"),
    # Stats database backups (cogs/Backup): copies in data/backups, uploaded with rclone
    # to backup_remote (e.g. "gdrive:YoBot/backups") when it is set.
    ("backup_enabled", True),
    ("backup_interval_hours", 6),
    ("backup_keep", 28),
    ("backup_remote", ""),
    ("backup_remote_keep_days", 30),
]


def fill_missing_config(config: dict) -> bool:
    """
    Adds any missing config keys, prompting in the console for values only the
    user can supply and using defaults for the rest.
    Returns True if anything was added.
    """
    changed = False
    for key, *spec in CONFIG_SCHEMA:
        if key in config:
            continue
        if len(spec) == 2:
            prompt, ask = spec
            config[key] = ask(prompt)
        else:
            config[key] = spec[0]
        changed = True
    return changed


def get_new_config() -> dict:
    """A new config, prompting for the values only the user can supply."""
    config = {}
    fill_missing_config(config)
    return config


def update_config(config_file: Path, new_data: dict) -> None:
    """Merges `new_data` into the JSON config file."""
    with open(config_file, "r") as file:
        config_data = json.load(file)
    config_data.update(new_data)
    with open(config_file, "w") as file:
        json.dump(config_data, file, indent=4)


def make_filepaths(paths: dict) -> None:
    """Creates the folders in `paths` (for file paths, their parent folder)."""
    for path in paths.values():
        if path.suffix:
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            path.mkdir(parents=True, exist_ok=True)
