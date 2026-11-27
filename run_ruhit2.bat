@echo off
title Ruhit 2 — desktop
cd /d "%~dp0electron"
if not exist "node_modules\electron" (
  echo Installing desktop dependencies...
  call npm install --no-audit --no-fund
)
start "" /b npx electron .
exit
