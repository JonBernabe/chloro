@echo off
title CHLORO WORKSPACE LAUNCHER

echo [SYSTEM]: Launching Sci-Fi Graphic Core UI...
:: Start app.py and force the terminal to stay inside the frontend directory
start "" cmd /k "cd /d "%~dp0frontend" && "%~dp0.venv\Scripts\python.exe" app.py"

echo [SYSTEM]: Booting Backend Audio Logic Pipeline...
:: Start main.py and force the terminal to stay inside the backend directory
start "" cmd /k "cd /d "%~dp0backend" && "%~dp0.venv\Scripts\python.exe" main.py"

echo [SYSTEM]: All modules successfully initialized, Sir.
exit
