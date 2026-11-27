# Ruhit 2 — always-awake desktop AI assistant

Native Windows app (Electron + React + Three.js) with a local Python brain.
It listens continuously, speaks English and Bengali, controls the PC, and routes
each request to the right model.

Nothing runs in a browser tab. There is no Chrome/Edge requirement.

## What it does

| | |
|---|---|
| **Wake word** | Say **“Ruhit”** or **“Ruhit 2”** → the window comes to the front, it answers **“Hello Ruhit.”**, then follows whatever you say |
| **Always awake** | Starts at Windows login, lives in the system tray, keeps listening while hidden |
| **Speaks** | Neural TTS — warm English voice (`en-US-AvaMultilingualNeural`), natural Bengali (`bn-IN-TanishaaNeural`) |
| **Hears** | Local Whisper STT on your RTX 3060 (English + Bengali, auto-detected) |
| **Acts** | shell / PowerShell, open apps, read & write files, web search, fetch pages, news, Gmail, WhatsApp, scheduled tasks |
| **Codes** | Escalates coding tasks to Claude Code on this machine |

## Model routing

| Tier | Model | When |
|---|---|---|
| default | Gemini 3.1 Flash Lite | chat, small talk, quick answers |
| fallback 1 | NVIDIA Nemotron 3.5 Lightning | Gemini fails / slow |
| fallback 2 | GLM 4.7 Flash | NVIDIA fails |
| fallback 3 | Ollama `llama3.2` | offline — still works with no internet |
| hard | DeepSeek V4 Pro | long reasoning, analysis, math, documents |
| coding | Claude Code (your DeepSeek key) | write code, edit files, debug |

Every reply shows the tier and model that answered. Change the chain in
`routing.yaml` — no code edits.

## Install (once)

```bat
cd C:\Users\Asus\Desktop\deepseek\ruhit2
install.bat
```

Installs: uv + Python venv, `requirements.txt`, frontend build, Electron
packages, and app icons.

## Run

```bat
run_ruhit2.bat
```

Or from a terminal:

```bat
cd electron
npm start
```

The app starts its own Python backend on `127.0.0.1:8000` and opens the window.

## Build a Windows installer

```bat
cd electron
npm run dist
```

Produces `electron/release/Ruhit 2 Setup 1.0.0.exe` (NSIS installer, desktop +
start-menu shortcuts).

Build just the unpacked app:

```bat
cd electron
npm run dist:dir
```

## Auto-start

`app.setLoginItemSettings({ openAtLogin: true })` is applied by the Electron
main process on every launch, so Ruhit 2 starts with Windows and stays in the
tray. Closing the window hides it; **Quit** from the tray icon exits fully.

## WhatsApp

Click the **WA** chip (or tray → WhatsApp → Show pairing QR) and scan once with
your phone (WhatsApp → Linked devices). The session persists in
`data/whatsapp-auth/`. Then just say *“send a WhatsApp to +8801… saying I’ll be
late”*.

WhatsApp Web needs the local proxy on this network; set `WHATSAPP_PROXY` in
`.env` if your proxy port differs from `7897`.

## Gmail

Already wired with the saved app password (`GMAIL_USER`,
`GMAIL_APP_PASSWORD` in `.env`). Ask: *“any new emails?”*, *“read email 2”*,
*“email X about Y”*.

## Scheduled tasks

Built into this app — there is no separate scheduler process.
`GET /api/tasks` lists them; manage from the API or ask Ruhit 2
*“every morning at 9 fetch the news and summarise it”* (it calls
`schedule_task`).

## Layout

```
ruhit2/
├─ electron/            desktop shell
│  ├─ main.js           window, tray, backend lifecycle, mic permissions
│  ├─ preload.js        safe IPC bridge
│  ├─ whatsapp.js       Baileys bridge + loopback API (:8010)
│  ├─ make_icon.py      generates the orb icon
│  └─ package.json      start / dist scripts
├─ backend/
│  ├─ app.py            FastAPI, WebSocket, TTS, STT, tasks, tool loop
│  ├─ providers.py      gemini / nvidia / glm / ollama / deepseek / claude_code
│  ├─ routing.py        task classification
│  ├─ tools.py          PC control, files, web, news, email, WhatsApp, scheduler
│  ├─ stt.py            faster-whisper (CUDA with CPU fallback)
│  ├─ scheduler.py      built-in cron
│  ├─ connectors.py     Gmail IMAP/SMTP + WhatsApp bridge client
│  └─ memory.py         SQLite history + facts
├─ frontend/            Vite + React + React Three Fiber orb UI
├─ routing.yaml         model chain, wake words, voices
├─ connectors.yaml      25 data sources and their status
└─ .env / .env.example  keys
```

## Requirements

- Windows 10/11, Python 3.11–3.13, Node 20+, `uv`
- Optional GPU: CUDA-capable NVIDIA card (RTX 3060 used here) — CPU fallback works

## Troubleshooting

- **No microphone** → Windows Settings → Privacy → Microphone → allow desktop apps.
- **“speech engine unavailable”** → `uv pip install --python .venv/Scripts/python.exe faster-whisper "av>=11,<19"`
- **Slow first reply** → the Whisper model loads once (~5 s on GPU).
- **Backend won’t start** → `install.bat`, then tray → Restart backend.
