#!/bin/bash
cd "$(dirname "$0")" || exit 1

# Check if .env file exists, if not, create a default .env file
if [ ! -f .env ]; then
  echo "DISCORD_TOKEN=your_discord_bot_key" > .env
fi

# Python version for the bot. Pinned to 3.14 because davey 0.1.x (needed for
# working voice with discord.py 2.7.1) has no Python 3.15 build. See requirements.txt.
PY_VERSION=3.14
PYTHON="python${PY_VERSION}"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "Python ${PY_VERSION} is not installed (looked for ${PYTHON} on PATH)."
  exit 1
fi

# Create the virtual environment, or rebuild it if it uses a different Python version
if [ -f venv/pyvenv.cfg ] && ! grep -Eq "^version *= *${PY_VERSION}\." venv/pyvenv.cfg; then
  echo "Existing venv uses a different Python version. Rebuilding it with Python ${PY_VERSION}..."
  rm -rf venv
fi
if [ ! -f venv/pyvenv.cfg ]; then
  "$PYTHON" -m venv venv || exit 1
fi

# Update pip and install requirements
venv/bin/python -m pip install --upgrade pip
venv/bin/python -m pip install -r requirements.txt

# Launch main.py
venv/bin/python main.py
