@echo off

REM Check if .env file exists, if not, create a default .env file
if not exist .env (
  (
  echo DISCORD_TOKEN=your_discord_bot_key
  echo DISCORD_GUILD_ID=your_discord_guild_id
  echo CHATBOT_CATEGORY_ID=your_chat_category_id
  echo CHATBOT_THREADS_ID=your_chat_threads_id
  ) > .env
)

REM Python version for the bot. Pinned to 3.14 because davey 0.1.x (needed for
REM working voice with discord.py 2.7.1) has no Python 3.15 build. See requirements.txt.
set PY_VERSION=3.14

py -V:%PY_VERSION% --version >nul 2>&1
if errorlevel 1 (
  echo Python %PY_VERSION% is not installed. Install it with:  py install %PY_VERSION%
  pause
  exit /b 1
)

REM Create the virtual environment, or rebuild it if it uses a different Python version
if exist venv\pyvenv.cfg (
  findstr /r /c:"^version *= *%PY_VERSION%\." venv\pyvenv.cfg >nul || (
    echo Existing venv uses a different Python version. Rebuilding it with Python %PY_VERSION%...
    rmdir /s /q venv
  )
)
if not exist venv\pyvenv.cfg py -V:%PY_VERSION% -m venv venv

REM Activate the virtual environment
call venv\Scripts\activate

REM Update pip
python -m pip install --upgrade pip

REM Install requirements
pip install -r requirements.txt

REM Launch src/main.py
python main.py
if errorlevel 1 (
  echo.
  echo Bot exited with an error. See the output above.
  pause
)

REM Deactivate the virtual environment
call venv\Scripts\deactivate.bat