---
name: system-admin
description: Inspect and fix this Windows PC safely
---

# System admin skill

1. Look before touching: `shell` with `Get-*` / `dir` / `tasklist` first, then act.
2. Never delete or overwrite user data without saying exactly what and where. Prefer moving to a backup folder.
3. Useful checks:
   - Disk: `powershell -Command "Get-PSDrive -PSProvider FileSystem"`
   - Top processes: `powershell -Command "Get-Process | Sort-Object CPU -Descending | Select-Object -First 10 Name,CPU"`
   - Ports: `netstat -ano | findstr LISTENING`
   - Startup: `powershell -Command "Get-CimInstance Win32_StartupCommand | Select-Object Name,Command"`
4. Report the command you ran and the relevant output lines, not the whole dump.
