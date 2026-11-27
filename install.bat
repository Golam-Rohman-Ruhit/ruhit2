@echo off
title Ruhit 2 — install
cd /d "%~dp0"

echo ============================
echo   Ruhit 2 setup
echo ============================
echo.

where uv >nul 2>nul
if errorlevel 1 (
  echo [1/5] Installing uv...
  powershell -NoProfile -Command "irm https://astral.sh/uv/install.ps1 | iex"
) else (
  echo [1/5] uv already installed
)

echo.
echo [2/5] Python environment...
if not exist ".venv" uv venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

echo.
echo [3/5] Building the interface...
cd frontend
call npm install --no-audit --no-fund
call npm run build
cd ..

echo.
echo [4/5] Desktop app packages...
cd electron
call npm install --no-audit --no-fund
cd ..

echo.
echo [5/5] Icons...
python electron\make_icon.py

echo.
echo Done. Double-click run_ruhit2.bat to start the desktop app.
pause
