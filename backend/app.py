"""Ruhit 2 backend — FastAPI + WebSocket, model routing, tools, TTS."""

from __future__ import annotations

import asyncio
import json
import threading
import re
import tempfile
from pathlib import Path
from collections.abc import AsyncIterator
from typing import Any, Dict, List

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import health as health_mod
import memory
import scheduler
import skills as skills_mod
import stt
import yaml
from config import ROOT as ROOT_DIR, settings
from providers import ProviderError, stream_model
from routing import classify, detect_language
from tools import extract_tool_call, run_tool, tool_prompt_block

app = FastAPI(title="Ruhit 2", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_TOOL_ROUNDS = 3


def build_messages(session: str, user_text: str, lang: str) -> List[Dict[str, str]]:
    """System prompt + memory context + recent history + the new user turn."""
    facts = memory.search_facts(user_text) or memory.recent_facts(5)
    system = settings.behavior.get("system_prompt", "You are Ruhit 2.").strip()

    # Real machine facts — without these the model invents paths/usernames.
    import datetime as _dt
    import getpass as _getpass

    home = Path.home()
    desktop = home / "Desktop"
    system += (
        "\n\nEnvironment:\n"
        f"- Windows username: {_getpass.getuser()}\n"
        f"- Home directory: {home}\n"
        f"- Desktop: {desktop}\n"
        f"- Documents: {home / 'Documents'}\n"
        f"- Downloads: {home / 'Downloads'}\n"
        f"- Today: {_dt.date.today().isoformat()}\n"
        "- Use these exact paths. Never guess a different username.\n"
        "- Use a tool only when the answer needs live data or the local machine;"
        " for greetings and general knowledge, just reply."
    )
    system += "\n\n" + tool_prompt_block()
    # Hard capability statement: models otherwise answer "I'm a text-based AI".
    system += (
        "\n\nLive capabilities (state these if asked): you hear the user through an "
        "always-on microphone (local Whisper STT), you speak replies aloud with a "
        "neural voice (English/Bengali TTS), you control this PC with tools, and "
        "you keep long-term memory. You are a voice assistant, not a text-only bot."
    )
    if lang == "bn":
        system += (
            "\n\nThe user spoke Bengali. Answer in Bengali (বাংলায় উত্তর দিন), "
            "even if the question mentioned English words."
        )
    else:
        system += "\n\nThe user spoke English. Answer in English."
    if facts:
        system += "\n\nThings you remember about the user:\n" + "\n".join(
            f"- {f}" for f in facts
        )

    messages: List[Dict[str, str]] = [{"role": "system", "content": system}]
    messages.extend(memory.history(session, limit=12))
    messages.append({"role": "user", "content": user_text})
    return messages


async def run_turn(
    session: str,
    user_text: str,
    send: Any,
) -> str:
    """Route, stream, execute tools if the model asks, and return final text."""
    tier_name = classify(user_text)
    tier = settings.tier(tier_name)
    lang = detect_language(user_text)

    await send({"type": "tier", "tier": tier_name, "label": tier.label})

    messages = build_messages(session, user_text, lang)
    last_error = ""

    for entry in tier.chain:
        await send({"type": "model", "provider": entry.provider, "model": entry.model})
        try:
            collected, tool_used = await _stream_with_tools(entry, messages, send)
        except ProviderError as exc:
            last_error = str(exc)
            await send(
                {"type": "fallback", "model": entry.model, "reason": last_error[:200]}
            )
            continue
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            await send(
                {"type": "fallback", "model": entry.model, "reason": last_error[:200]}
            )
            continue

        memory.add_message(session, "user", user_text)
        memory.add_message(session, "assistant", collected, model=entry.model)
        return collected

    await send({"type": "error", "message": f"all models failed: {last_error[:300]}"})
    return ""


def _flushable(pending: str) -> bool:
    """True when *pending* cannot still become a tool-call JSON object."""
    probe = pending.lstrip()
    if not probe.startswith("{"):
        return True
    # A compact tool call declares "tool" almost immediately.
    head = pending[:80]
    if '"tool"' not in head and len(pending) > 24:
        return True
    if len(pending) > 4000:
        return True
    return False


async def _stream_once(
    entry: Any, messages: List[Dict[str, str]], send: Any, *, relaxed: bool = False
) -> tuple[str, Any]:
    """Stream one reply, holding back a possible trailing tool-call JSON.

    Returns ``(text, tool_call_or_None)``. Text is streamed to the UI as it
    arrives; only a plausible ``{"tool": ...}`` tail is withheld so raw JSON
    never appears in the chat bubble.
    """
    full = ""
    pending = ""
    holding = False

    async def emit(chunk: str) -> None:
        nonlocal full
        if not chunk:
            return
        full += chunk
        await send({"type": "token", "text": chunk})

    async for token in stream_model(entry, messages, relaxed=relaxed):
        if not holding:
            idx = token.find("{")
            if idx < 0:
                await emit(token)
                continue
            await emit(token[:idx])
            pending = token[idx:]
            holding = True
        else:
            pending += token

        if holding:
            probe = pending.lstrip()
            if probe and not probe.startswith("{"):
                await emit(pending)
                pending = ""
                holding = False
            elif _flushable(pending):
                await emit(pending)
                pending = ""
                holding = False

    if pending:
        call = extract_tool_call(pending)
        if call is not None:
            return full, call
        await emit(pending)
    return full, None


async def _stream_with_tools(
    entry: Any, messages: List[Dict[str, str]], send: Any
) -> tuple[str, bool]:
    """Stream one model; if it emits a tool call, run it and continue."""
    tool_used = False
    answer = ""

    for round_index in range(MAX_TOOL_ROUNDS + 1):
        # First round: strict first-token deadline. Continuations: the provider
        # just proved it works, so relax to the full timeout.
        from providers import stream_model as _sm

        _orig = entry
        text, call = await _stream_once(entry, messages, send, relaxed=round_index > 0)
        answer += text

        if call is None or round_index >= MAX_TOOL_ROUNDS:
            return answer, tool_used

        name, args = call
        tool_used = True
        await send({"type": "tool", "name": name, "args": args})
        result = run_tool(name, args)
        await send({"type": "tool_result", "name": name, "text": result[:1500]})

        messages = messages + [
            {"role": "assistant", "content": text or "(tool call)"},
            {
                "role": "user",
                "content": (
                    f"TOOL RESULT for {name}:\n{result}\n\n"
                    "Answer the user's original question in their language, using "
                    "the actual contents of this result (quote the important parts; "
                    "do not say 'as shown above'). Do not call another tool unless "
                    "it is truly required."
                ),
            },
        ]
    return answer, tool_used


def _looks_like_tool_json(text: str) -> bool:
    stripped = text.lstrip()
    return stripped.startswith("{") and '"tool"' in stripped[:120]


# ---------------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------------


class TtsRequest(BaseModel):
    text: str
    lang: str = "en"


@app.get("/api/health")
async def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "providers_down": health_mod.snapshot(),
        "tiers": {name: settings.tier(name).label for name in settings.tiers},
        "shell": settings.allow_shell,
        "file_write": settings.allow_file_write,
    }


@app.get("/api/models")
async def models() -> Dict[str, Any]:
    return {
        name: {
            "label": tier.label,
            "chain": [f"{e.provider}:{e.model}" for e in tier.chain],
        }
        for name, tier in settings.tiers.items()
    }


@app.post("/api/stt")
async def speech_to_text(request: Request) -> JSONResponse:
    """Transcribe a raw audio body (webm/ogg/wav) with local Whisper."""
    if not stt.available():
        return JSONResponse(
            {"error": "faster-whisper not installed", "hint": "pip install faster-whisper"},
            status_code=503,
        )
    audio = await request.body()
    if not audio:
        return JSONResponse({"error": "empty audio"}, status_code=400)

    suffix = ".webm"
    content_type = (request.headers.get("content-type") or "").lower()
    if "wav" in content_type:
        suffix = ".wav"
    elif "ogg" in content_type:
        suffix = ".ogg"

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        tmp.write(audio)
        tmp.close()
        result = await asyncio.to_thread(stt.transcribe, tmp.name)
        return JSONResponse(result)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": f"transcription failed: {exc}"}, status_code=500)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Scheduled tasks (built in — this is what merges Jarvis into Ruhit 2)
# ---------------------------------------------------------------------------


class TaskRequest(BaseModel):
    name: str
    prompt: str
    cron: str
    enabled: bool = True


@app.get("/api/tasks")
async def get_tasks() -> Dict[str, Any]:
    return {"tasks": scheduler.list_tasks()}


@app.post("/api/tasks")
async def create_task(body: TaskRequest) -> Dict[str, Any]:
    task_id = scheduler.add_task(body.name, body.prompt, body.cron, body.enabled)
    return {"id": task_id, "ok": True}


@app.delete("/api/tasks/{task_id}")
async def remove_task(task_id: str) -> Dict[str, Any]:
    return {"ok": scheduler.delete_task(task_id)}


@app.post("/api/tasks/{task_id}/run")
async def run_task_now(task_id: str) -> Dict[str, Any]:
    tasks = [t for t in scheduler.list_tasks() if t["id"] == task_id]
    if not tasks:
        return {"ok": False, "error": "task not found"}

    async def sink(_payload: Dict[str, Any]) -> None:
        return None

    result = await run_turn(f"scheduled-{task_id}", tasks[0]["prompt"], sink)
    return {"ok": True, "result": result}


@app.get("/api/connectors")
async def connectors() -> Dict[str, Any]:
    """List every data source ("agent") from connectors.yaml with live status."""
    import os as _os

    path = ROOT_DIR / "connectors.yaml"
    if not path.exists():
        return {"sources": []}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for key, src in (data.get("sources") or {}).items():
        required = src.get("env") or []
        missing = [name for name in required if not _os.environ.get(name)]
        out.append(
            {
                "id": key,
                "label": src.get("label", key),
                "status": "needs_key" if missing else src.get("status", "ready"),
                "enabled": bool(src.get("enabled")),
                "missing_env": missing,
                "note": src.get("note", ""),
            }
        )
    return {"sources": out}


@app.get("/api/sessions")
async def sessions() -> Dict[str, Any]:
    return {"sessions": memory.list_sessions()}


@app.get("/api/history")
async def get_history(session: str = "default", limit: int = 50) -> Dict[str, Any]:
    return {"messages": memory.history(session, limit=limit)}


@app.get("/api/news")
async def news(topic: str = "world", limit: int = 8) -> Dict[str, Any]:
    from tools import tool_news

    return {"topic": topic, "items": tool_news(topic, limit)}


_TTS_CACHE: Dict[tuple, bytes] = {}
_TTS_CACHE_MAX = 64


@app.get("/api/tts/stream")
async def tts_stream(text: str, lang: str = "en") -> Response:
    """Stream TTS audio as it is synthesised (chunked), for instant playback.

    A GET endpoint so an <audio> element can consume it directly — the browser
    starts playing on the first chunk instead of waiting for the whole file.
    """
    try:
        import edge_tts
    except ImportError:
        return JSONResponse({"error": "edge-tts not installed"}, status_code=503)

    voices = settings.voice.get("voices", {})
    voice = voices.get(lang, voices.get("en", "en-US-AvaMultilingualNeural"))
    rate = settings.voice.get("rate", "-2%")
    pitch = settings.voice.get("pitch", "+0Hz")

    cleaned = re.sub(r"[*_`#>]+", "", text)[:800]
    if not cleaned.strip():
        return JSONResponse({"error": "empty text"}, status_code=400)

    cache_key = (cleaned, voice, rate, pitch)
    cached = _TTS_CACHE.get(cache_key)
    if cached:
        return Response(cached, media_type="audio/mpeg")

    from fastapi.responses import StreamingResponse

    async def generate():
        buf = bytearray()
        try:
            communicate = edge_tts.Communicate(cleaned, voice, rate=rate, pitch=pitch)
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
                    yield chunk["data"]
        except Exception as exc:  # noqa: BLE001
            print(f"[tts] stream failed: {exc}")
        if buf and len(_TTS_CACHE) < _TTS_CACHE_MAX:
            _TTS_CACHE[cache_key] = bytes(buf)

    return StreamingResponse(
        generate(),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.post("/api/tts")
async def tts(body: TtsRequest) -> Response:
    """Natural bilingual TTS via edge-tts (Microsoft neural voices)."""
    voices = settings.voice.get("voices", {})
    voice = voices.get(body.lang, voices.get("en", "en-US-AndrewNeural"))
    try:
        import edge_tts
    except ImportError:
        return JSONResponse(
            {"error": "edge-tts not installed", "hint": "pip install edge-tts"},
            status_code=503,
        )

    cleaned = re.sub(r"[*_`#>]+", "", body.text)[:3000]
    # Slightly slower, natural pitch — reads as warm rather than robotic.
    rate = settings.voice.get("rate", "-2%")
    pitch = settings.voice.get("pitch", "+0Hz")

    cache_key = (cleaned, voice, rate, pitch)
    cached = _TTS_CACHE.get(cache_key)
    if cached:
        return Response(cached, media_type="audio/mpeg")
    try:
        audio = bytearray()
        communicate = edge_tts.Communicate(cleaned, voice, rate=rate, pitch=pitch)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": f"tts failed: {exc}"}, status_code=502)

    if not audio:
        return JSONResponse({"error": "tts produced no audio"}, status_code=502)
    if len(_TTS_CACHE) < _TTS_CACHE_MAX:
        _TTS_CACHE[cache_key] = bytes(audio)
    return Response(bytes(audio), media_type="audio/mpeg")


# ---------------------------------------------------------------------------
# WebSocket chat
# ---------------------------------------------------------------------------


@app.websocket("/ws")
async def websocket_chat(ws: WebSocket) -> None:
    await ws.accept()

    async def send(payload: Dict[str, Any]) -> None:
        await ws.send_text(json.dumps(payload, ensure_ascii=False))

    try:
        await send(
            {
                "type": "ready",
                "reply_phrase": settings.voice.get("reply_phrase", "Hello Ruhit."),
                "wake_words": settings.voice.get("wake_words", []),
            }
        )
        while True:
            raw = await ws.receive_text()
            try:
                payload = json.loads(raw)
            except ValueError:
                continue
            if payload.get("type") != "user":
                continue
            text = (payload.get("text") or "").strip()
            if not text:
                continue
            session = payload.get("session") or "default"
            await send({"type": "user_ack", "text": text})
            await run_turn(session, text, send)
            await send({"type": "done"})
    except WebSocketDisconnect:
        return


# ---------------------------------------------------------------------------
# Startup — built-in scheduler (no second process, no separate task list)
# ---------------------------------------------------------------------------

_scheduler_loop: scheduler.SchedulerLoop | None = None


@app.on_event("startup")
async def _startup() -> None:
    global _scheduler_loop
    memory._db()
    scheduler.seed_default_tasks()

    loop = asyncio.get_running_loop()

    def runner(prompt: str, session: str) -> str:
        async def sink(_payload: Dict[str, Any]) -> None:
            return None

        future = asyncio.run_coroutine_threadsafe(run_turn(session, prompt, sink), loop)
        return future.result(timeout=1800)

    _scheduler_loop = scheduler.SchedulerLoop(runner)
    _scheduler_loop.start()
    print("[ruhit2] built-in scheduler started")

    # Self-improvement: periodically distil the conversation into durable
    # facts, so each session starts better informed than the last.
    def _reflect_loop() -> None:
        import time as _time

        while True:
            _time.sleep(1200)  # every 20 minutes
            try:
                seen = int(memory.meta_get("reflect_cursor", "0") or 0)
                total = memory.message_count()
                if total - seen < 8:
                    continue
                from tools import tool_reflect

                result = tool_reflect()
                memory.meta_set("reflect_cursor", str(total))
                print(f"[reflect] {result} (cursor={total})")
            except Exception as exc:  # noqa: BLE001
                print(f"[reflect] skipped: {exc}")

    threading.Thread(target=_reflect_loop, daemon=True, name="ruhit2-reflect").start()
    print("[ruhit2] reflection loop started")

    # Pre-load Whisper so the first spoken sentence is not delayed by the
    # model load (a few seconds on CUDA, much longer on CPU).
    if stt.available():
        threading.Thread(target=stt.warm_up, daemon=True).start()

    async def _prewarm() -> None:
        # Greeting audio for the wake phrase.
        try:
            import edge_tts

            voice = settings.voice.get("voices", {}).get("en", "en-US-AvaMultilingualNeural")
            phrase = settings.voice.get("reply_phrase", "Hello Ruhit.")
            buf = bytearray()
            comm = edge_tts.Communicate(
                phrase, voice,
                rate=settings.voice.get("rate", "-2%"),
                pitch=settings.voice.get("pitch", "+0Hz"),
            )
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
            if buf:
                _TTS_CACHE[(phrase, voice, settings.voice.get("rate", "-2%"),
                            settings.voice.get("pitch", "+0Hz"))] = bytes(buf)
                print("[ruhit2] greeting cached")
        except Exception as exc:  # noqa: BLE001
            print(f"[ruhit2] greeting prewarm skipped: {exc}")

        # Warm the local fallback model as well: a cold 7 GB Ollama model needs
        # ~30-60 s to load, which would otherwise blow the first call's budget.
        try:
            local = next((e for e in settings.tier("default").chain if e.provider == "ollama"), None)
            if local is not None:
                async for _ in stream_model(
                    local, [{"role": "user", "content": "hi"}], timeout=180
                ):
                    break
                print("[ruhit2] local model warmed")
        except Exception as exc:  # noqa: BLE001
            print(f"[ruhit2] local prewarm skipped: {exc}")

        # Open the TLS connection to the default model so the first user turn
        # does not pay the handshake.
        try:
            entry = settings.tier("default").chain[0]
            async for _ in stream_model(
                entry, [{"role": "user", "content": "hi"}], timeout=30
            ):
                break
            print("[ruhit2] model connection warmed")
        except Exception as exc:  # noqa: BLE001
            print(f"[ruhit2] model prewarm skipped: {exc}")

    threading.Thread(target=lambda: asyncio.run(_prewarm()), daemon=True).start()


# Serve the built UI from the backend when it exists, so the Electron window
# (and any browser) talks to a single origin: http://127.0.0.1:8000
_DIST = ROOT_DIR / "frontend" / "dist"
if _DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="ui")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")
