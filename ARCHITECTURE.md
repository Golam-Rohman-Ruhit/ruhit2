# Ruhit 2 — architecture & design notes

One assistant, two names: **Ruhit 2 = Jarvis**. This file records how it is put
together, what each piece was learned from, and the measured numbers.

## 1. Shape of the system

```
┌─────────────────────────── Electron (desktop shell) ───────────────────────────┐
│  main.js      window · tray · autostart · global hotkeys · backend lifecycle    │
│  preload.js   narrow IPC bridge (whatsapp, listening, show-window)              │
│  whatsapp.js  Baileys session + loopback API :8010  (QR shown in the window)    │
│                                                                                 │
│  Renderer — React + React Three Fiber                                           │
│    Orb.tsx        GLSL arc-reactor (fresnel core, wireframe shell, rings, dust) │
│    useRuhit.ts    WebSocket · VAD mic loop · STT · streamed TTS · barge-in      │
│    App.tsx        HUD: telemetry rail, waveform, ticker, boot sequence          │
└────────────────────────────────────┬────────────────────────────────────────────┘
                                     │ http://127.0.0.1:8000  (ws /ws)
┌────────────────────────────────────▼────────────────────────────────────────────┐
│ FastAPI backend                                                                  │
│  app.py        WS chat, tool loop, TTS (+streaming), STT, tasks, static UI       │
│  routing.py    task → tier classifier (keyword scoring + length + code shape)    │
│  providers.py  gemini · nvidia · glm · ollama · deepseek · claude_code           │
│  health.py     provider cooldowns so a dead key never costs a timeout            │
│  tools.py      28 tools (PC control, files, web, email, WhatsApp, skills…)       │
│  skills.py     SKILL.md expertise library, loaded on demand                      │
│  stt.py        faster-whisper (CUDA, DLL preload, model fallback chain)          │
│  scheduler.py  built-in cron (replaces the separate Jarvis scheduler process)    │
│  memory.py     SQLite: messages · facts (FTS5) · meta                            │
│  connectors.py Gmail over SOCKS5 · WhatsApp bridge client                        │
└──────────────────────────────────────────────────────────────────────────────────┘
```

## 2. Model routing

| Tier | Chain | Purpose |
|---|---|---|
| default | gemini-3.1-flash-lite → nvidia nemotron → glm-4.7-flash → ollama llama3.2 | chat, fast, free |
| hard | deepseek-v4-pro → gemini → ollama | long reasoning, analysis |
| coding | claude_code (DeepSeek key) → deepseek → gemini | real coding work |

Every provider failure is recorded in `health.py`; the tier chain skips dead
providers for 5 minutes (or 60 s for transient errors), so an exhausted API
balance degrades instantly instead of timing out on every turn.

## 3. Voice pipeline (latency work)

Measured on this machine (RTX 3060, Edge-TTS, Gemini flash-lite):

| Stage | Before | After | How |
|---|---|---|---|
| End-of-speech wait | 600 ms | 450 ms | VAD silence window |
| Whisper | 2.7–3.4 s | **1.1 s** | large-v3-turbo, int8_float16, beam 1, no internal VAD, 3 s language probe, single audio decode |
| LLM first token | ~1.3 s | ~1.3 s | keep-alive clients, compact tool menu, stable system prompt |
| TTS start | 1.5–1.9 s (full download) | **~0.9 s first chunk** | `/api/tts/stream` chunked + `<audio>` element playback |
| Greeting "Hello Ruhit." | 1.3 s | **14 ms** | pre-synthesised at startup, cached |

Typical spoken round trip: **~3 s** (was ~8 s).

Techniques taken from the open-source voice stack:
- **RealtimeSTT** (KoljaB) — VAD gating, small/fast model for partials, endpointing.
  https://github.com/KoljaB/RealtimeSTT
- **Pipecat / LiveKit agents** — streaming every stage, sub-second budgets,
  barge-in on user speech, filler phrases.
  https://github.com/pipecat-ai/pipecat · https://github.com/livekit/agents
- **Edge-TTS** neural voices — `bn-BD-NabanitaNeural`, `en-US-AvaMultilingualNeural`.

## 4. Expertise — the skills system

`skills/<name>/SKILL.md` holds front-matter (`name`, `description`) plus
instructions. The model sees only a one-line menu in the system prompt; when a
task matches it calls `use_skill(name)` and the full text is injected for that
turn. That keeps everyday prompts small (faster first token) while deep
expertise stays available — the Voyager / Claude-Code pattern.

Shipped skills: `coding`, `bengali-writing`, `research`, `system-admin`,
`news-digest`, `self-improve`.

The assistant can write its own: the `create_skill` tool saves a new SKILL.md
after solving a repeatable task (skill synthesis).

## 5. Self-improvement loop

Three of the five pillars from
[awesome-self-improving-agents](https://github.com/travisim/awesome-self-improving-agents):

1. **Memory** — messages, FTS5 fact store, and a `meta` cursor.
2. **Reflection** — a background thread every 20 minutes asks the model to
   distil durable facts from the recent conversation and stores them; the
   `reflect` tool does the same on demand. Next session starts informed.
3. **Skill synthesis** — repeated workflows become skills (`create_skill`).

Deferred deliberately: parameter-level learning (fine-tuning) and unsupervised
self-modification — high risk, low value for a desktop assistant.

## 6. Safety and access

- Server binds 127.0.0.1 only; no LAN exposure.
- `ALLOW_SHELL` / `ALLOW_FILE_WRITE` in `.env` gate the dangerous tools.
- WhatsApp/Gmail credentials stay in `.env` (git-ignored); nothing is echoed.
- Provider cooldowns prevent retry storms against failing APIs.

## 7. Verified capabilities

Bengali + English STT and TTS · wake words "Ruhit"/"Jarvis"/"রুহিত" · window
reveal on wake · tray + autostart · 28 tools (shell, PowerShell, apps, files,
Python, screenshots, clipboard, windows, PDF, web, news, Gmail, WhatsApp,
scheduler, skills, memory) · built-in cron · streaming replies · barge-in ·
long-term memory with reflection.
