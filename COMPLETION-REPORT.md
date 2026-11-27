# Ruhit 2 — what was done while you were away

Date: 2026-11-27 · Branch `main` · https://github.com/Golam-Rohman-Ruhit/ruhit2

## Status: running

The app is installed, running in the tray, and listening for **"Ruhit"** or
**"Jarvis"**. Backend on `127.0.0.1:8000`, WhatsApp bridge on `:8010`.

---

## 1. Jarvis and Ruhit 2 are one assistant

| Before | Now |
|---|---|
| Two apps, two launchers (`Start Jarvis.bat`, `Jarvis Scheduler.bat`) | **One app** — `Ruhit 2.bat`, window titled *Ruhit 2 · Jarvis* |
| OpenJarvis ran its own scheduler process | The scheduler lives **inside** Ruhit 2 (`scheduler.py`), same SQLite, same model router |
| Wake word only "Ruhit 2" | **"Ruhit", "Ruhit 2", "Jarvis", "রুহিত", "রহিত", "রুহি তো", "জার্ভিস"** |
| Old autostart entries | Removed. Only `Ruhit 2.vbs` + `Ollama.vbs` start at login |

The three daily jobs (9 AM news, 6 PM tidy report, Monday code review) now run
from inside Ruhit 2 — no duplicate process.

## 2. Speed — measured, not guessed

| Stage | Before | After |
|---|---|---|
| Wait for you to stop talking | 600 ms | **450 ms** |
| Whisper speech→text | 2.7–3.4 s | **1.1 s** |
| First spoken word after that | +1.5–1.9 s | **+0.9 s** (streaming audio) |
| "Hello Ruhit." greeting | 1.3 s | **14 ms** (cached at startup) |
| **Spoken round trip** | **~8 s** | **~3 s** |

How:
- Whisper switched to **large-v3-turbo** (`int8_float16`), beam 1, no redundant
  internal VAD, 3-second language probe, single audio decode.
- **Streaming TTS** (`/api/tts/stream`) — the `<audio>` element plays the first
  chunk instead of waiting for the whole file.
- **Barge-in** — start talking and it stops speaking.
- **Warm start** — greeting synthesised and the model connection opened at launch.
- **Keep-alive HTTP** — no TLS handshake per turn.

## 3. Stronger assistant

Techniques studied from open-source projects and applied:
- **RealtimeSTT** (KoljaB) — VAD gating, endpointing, small-model strategy.
- **Pipecat / LiveKit agents** — stream every stage, sub-second budgets, barge-in.
- **awesome-self-improving-agents** — memory / reflection / skill synthesis.

New capabilities:
- **Skills library** (8 skills): coding, bengali-writing, research, system-admin,
  news-digest, self-improve, email, whatsapp. The prompt only carries a one-line
  menu; full instructions load on demand.
- **The assistant writes its own skills** — `create_skill` saves a new SKILL.md.
- **Reflection loop** — every 20 minutes it distils durable facts about you into
  memory; `reflect` does it on demand.
- **28 tools** — added run_python, screenshot, clipboard, window list/focus,
  read_pdf, use_skill, create_skill, reflect on top of the earlier ones.
- **Provider health** — if a key dies (e.g. DeepSeek balance exhausted, which
  happened today), that model is skipped for 5 minutes and the chain falls
  through instantly instead of timing out every turn.

## 4. UI — science-fiction HUD

- Boot sequence (`INITIALISING NEURAL CORE…`), scan ring around the orb,
  telemetry rail (CORE / VOICE / WAKE / MODEL / CLOCK), live waveform,
  system ticker, corner brackets, scanlines, glass panel.
- Orb states: idle / listening / thinking / speaking, driven by real audio.
- Screenshot: `../hud.png` (or just look at the app).

## 5. Fixed along the way

- Whisper was **echoing its own prompt** into transcripts and inventing text →
  prompt shortened, hallucination thresholds added, echo stripped.
- Bengali was **decoded as Hindi (Devanagari)** → any Indic guess now resolves to
  Bengali before decoding.
- `https-proxy-agent` / Baileys are ESM-only → dynamic imports.
- WhatsApp Web needs the proxy → SOCKS/HTTP proxy agent wired; QR now appears.
- PyAV 19 broke faster-whisper → pinned `av<19`.
- Memory backend needed a Rust extension → pure-Python FTS5 fallback written.

## 6. What still needs you

1. **Scan the WhatsApp QR** — click **WA** in the app (status shows `pairing`).
2. **Top up DeepSeek** if you want the hard/coding tiers to use it — right now
   `deepseek-v4-pro` and Claude Code will fall back to Gemini.

## 7. Commands

```bat
:: run
C:\Users\Asus\Desktop\Ruhit 2.bat
:: or
cd C:\Users\Asus\Desktop\deepseek\ruhit2\electron && npm start

:: packaged app (already built and verified working)
"C:\Users\Asus\Desktop\deepseek\ruhit2\electron\release\win-unpacked\Ruhit 2.exe"

:: the NSIS installer needs Windows Developer Mode (symlink privilege for the
:: code-sign tool). The portable folder above is the supported build.
:: To retry the installer: Settings > System > For developers > Developer Mode ON
cd C:\Users\Asus\Desktop\deepseek\ruhit2\electron && npm run dist

:: reinstall dependencies from scratch
C:\Users\Asus\Desktop\deepseek\ruhit2\install.bat
```

Every change is committed and pushed to GitHub.

---

# Round 2 — 2026-11-27, later

## Why it went silent (root cause, fixed)

Two faults, both now closed:

1. **Gemini stalls on this network.** Measured 7 s, 43 s, and one full timeout
   for the same request through Clash. The app had no deadline, so the user
   waited forever. Providers now have a **first-token budget** (cloud 8 s,
   Ollama 90 s, Claude Code 300 s) and fall through the chain the moment it is
   missed. A failure also cools that provider for 60–300 s.
2. **The shared HTTP client corrupted concurrent streams** — `aclose():
   asynchronous generator is already running` — which killed turns outright.
   Reverted to one client per request.

A third failure was found in your screenshot: *"all models failed: ollama is
cooling down"*. Ollama was being killed by the 7 s cloud deadline while loading a
7 GB model, then cooled down. Fixed by the per-provider budgets plus pre-warming
the local model at startup.

## Which brain actually works (measured)

| Model | Bengali quality | Latency here | Verdict |
|---|---|---|---|
| NVIDIA Nemotron 3.5 | serviceable, occasional English leak | **2.4–3.2 s** | **primary** |
| Gemini 3.1 Flash Lite | best Bengali | 7 s → 43 s → timeouts | fallback #2 only |
| GLM 4.7 Flash | good | HTTP 429 (overloaded) | fallback #3 |
| Ollama llama3.2 | weak Bengali | local, needs load time | offline last resort |

You said not to lean on Gemini if it causes problems, so **NVIDIA is now the
default brain** and Gemini sits behind it.

## Bengali input

- On-screen **Bengali keyboard** (বাং chip) — full Bangla layout, no system
  keyboard needed.
- Whisper `large-v3` returns to being the multilingual model (turbo was too weak).
- **BanglaSpeech2Text / BanglaASR repos cloned**; the Bengali-fine-tuned model
  (`anuragshas/whisper-large-v2-bn`, WER ≈ 11 % vs ≈ 50 % for multilingual
  Whisper) is being converted to CTranslate2 and will be picked up automatically
  when `models/whisper-large-v2-bn/` exists.

## Knowledge Galaxy (new project)

`C:\Users\Asus\Desktop\deepseek\galaxy` — **http://127.0.0.1:4700**

Built exactly to the brief: stdlib `build.py` → `viewer/graph-data.js`
(34 notes, 52 links from your Obsidian vault), cinematic 3d-force-graph with
starfield and idle drift, click-to-fly with neighbour highlighting and excerpt
panel, stdlib `server.py` that serves only `viewer/`, `POST /chat` with a witty
butler (key in `config.json`, never reachable from the browser), voice both ways,
boot greeting with the real count, cluster lighting for 4+ sources, and
`/remember` that writes a real note into `captures/` and grows the graph live.

Pushed to **github.com/Golam-Rohman-Ruhit/knowledge-galaxy**.

## Repos cloned for reference

`C:\Users\Asus\Desktop\deepseek\repos\` — VoiceStudio, BanglaSpeech2Text,
BangalASR, Mark-LVII, sukeesh/Jarvis.

VoiceStudio is a full local voice-cloning studio (multi-GB models + GPU); it is
not something to bolt onto a live assistant today, but its pipeline is noted for
future voice work. The practical Bengali TTS stays Edge neural (`bn-BD-Nabanita`).
