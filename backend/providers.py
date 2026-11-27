"""Model providers for Ruhit 2 — one async streaming interface for all tiers."""

from __future__ import annotations

import json
import subprocess
from collections.abc import AsyncIterator, Sequence
from typing import Any, Dict, List

import asyncio
import contextlib
import os

import httpx

import health
from config import ModelEntry, settings

Message = Dict[str, str]

_clients: Dict[str, httpx.AsyncClient] = {}


def _client(name: str, timeout: float) -> httpx.AsyncClient:
    """Return a shared keep-alive client for *name*.

    Creating an AsyncClient per request forced a new TCP+TLS handshake every
    turn; reusing one keeps connections warm and shaves first-token latency.
    """
    client = _clients.get(name)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=timeout,
            limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=120.0),
        )
        _clients[name] = client
    return client


class ProviderError(RuntimeError):
    """Raised when a provider cannot serve a request (triggers fallback)."""


def _openai_payload(model: str, messages: Sequence[Message], stream: bool) -> Dict[str, Any]:
    return {
        "model": model,
        "messages": list(messages),
        "temperature": 0.7,
        "stream": stream,
    }


async def _stream_openai_sse(
    url: str,
    api_key: str,
    model: str,
    messages: Sequence[Message],
    *,
    timeout: float,
) -> AsyncIterator[str]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(
        "POST",
        f"{url}/chat/completions",
        json=_openai_payload(model, messages, True),
        headers=headers,
    ) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", "ignore")[:300]
                raise ProviderError(f"{model} HTTP {resp.status_code}: {body}")
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                text = delta.get("content")
                if text:
                    yield text


async def _stream_ollama(
    model: str,
    messages: Sequence[Message],
    *,
    timeout: float,
) -> AsyncIterator[str]:
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(
        "POST",
        f"{settings.ollama_url}/api/chat",
        json={"model": model, "messages": list(messages), "stream": True,
              "think": False},
    ) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", "ignore")[:300]
                raise ProviderError(f"ollama HTTP {resp.status_code}: {body}")
            async for line in resp.aiter_lines():
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError:
                    continue
                text = (chunk.get("message") or {}).get("content")
                if text:
                    yield text
                if chunk.get("done"):
                    break


async def _stream_gemini(
    model: str,
    messages: Sequence[Message],
    *,
    timeout: float,
) -> AsyncIterator[str]:
    if not settings.gemini_key:
        raise ProviderError("GEMINI_API_KEY not set")

    contents: List[Dict[str, Any]] = []
    system_text = ""
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content") or ""
        if role == "system":
            system_text = content
        elif role == "assistant":
            contents.append({"role": "model", "parts": [{"text": content}]})
        else:
            contents.append({"role": "user", "parts": [{"text": content}]})

    payload: Dict[str, Any] = {
        "contents": contents,
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 4096},
    }
    if system_text:
        payload["systemInstruction"] = {"parts": [{"text": system_text}]}

    # The key and alt=sse must live in the URL string: passing httpx `params=`
    # rewrites the query and silently drops alt=sse, which makes Gemini answer
    # with a JSON array instead of an SSE stream (zero parsed tokens).
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:streamGenerateContent?alt=sse&key={settings.gemini_key}"
    )
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, json=payload) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", "ignore")[:300]
                raise ProviderError(f"gemini HTTP {resp.status_code}: {body}")
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                try:
                    chunk = json.loads(line[6:].strip())
                except ValueError:
                    continue
                candidates = chunk.get("candidates") or []
                if not candidates:
                    continue
                parts = (candidates[0].get("content") or {}).get("parts") or []
                for part in parts:
                    text = part.get("text")
                    if text:
                        yield text


async def _stream_claude_code(
    prompt: str,
    *,
    timeout: float,
) -> AsyncIterator[str]:
    """Run the local Claude Code CLI (backed by the user's DeepSeek key)."""
    import asyncio
    import shutil

    cli = settings.claude_cli
    resolved = shutil.which(cli) or cli
    # npm installs Claude Code as a .cmd shim on Windows; those cannot be
    # executed directly by CreateProcess, so route them through cmd.exe.
    if resolved.lower().endswith((".cmd", ".bat")):
        argv = ["cmd.exe", "/c", resolved, "-p", prompt, "--output-format", "text"]
    else:
        argv = [resolved, "-p", prompt, "--output-format", "text"]

    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise ProviderError(f"Claude Code CLI not found: {cli}") from exc
    except OSError as exc:
        raise ProviderError(f"Claude Code could not start: {exc}") from exc

    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError as exc:
        proc.kill()
        raise ProviderError(f"Claude Code timed out after {int(timeout)}s") from exc

    text = stdout.decode("utf-8", "ignore").strip()
    if proc.returncode != 0 and not text:
        err = stderr.decode("utf-8", "ignore")[:300]
        raise ProviderError(f"claude exited {proc.returncode}: {err}")
    # Stream in chunks so the UI shows progress like every other provider.
    for i in range(0, len(text), 60):
        yield text[i : i + 60]


async def stream_model(
    entry: ModelEntry,
    messages: Sequence[Message],
    *,
    timeout: float | None = None,
    relaxed: bool = False,
) -> AsyncIterator[str]:
    """Stream tokens from one model. Raises ProviderError to trigger fallback."""
    timeout = timeout or settings.request_timeout
    provider = entry.provider

    if not health.is_available(provider):
        raise ProviderError(f"{provider} is cooling down after a failure")

    # First-token deadline: a provider that has not started speaking within a
    # few seconds is treated as failed, so the chain falls through instead of
    # leaving the user in silence (Gemini through the proxy sometimes takes
    # 40 s+ even when it eventually succeeds).
    # Per-provider first-token budget:
    # - Applies only to the FIRST token of a turn.
    # - `relaxed=True` (tool-call continuations) uses the full timeout.
    # - Local models need a minute to load; a cloud model that has not started
    #   within a few seconds never will.
    per_provider = {
        "ollama": float(os.environ.get("OLLAMA_FIRST_TOKEN_TIMEOUT", "90")),
        "claude_code": float(os.environ.get("CLAUDE_FIRST_TOKEN_TIMEOUT", "300")),
    }
    deadline = per_provider.get(provider, float(os.environ.get("FIRST_TOKEN_TIMEOUT", "8")))
    if relaxed:
        # Continuation after a tool result: the same provider just answered,
        # and the prompt is now larger, so give it the full request timeout.
        deadline = timeout

    inner = _stream_model_inner(entry, messages, timeout)
    try:
        first = await asyncio.wait_for(inner.__anext__(), timeout=deadline)
    except StopAsyncIteration:
        health.mark_ok(provider)
        return
    except asyncio.TimeoutError:
        with contextlib.suppress(Exception):
            await inner.aclose()
        health.mark_failed(provider, f"no token within {deadline:.0f}s")
        raise ProviderError(f"{provider} did not answer within {deadline:.0f}s")
    except ProviderError as exc:
        health.mark_failed(provider, str(exc))
        raise
    except Exception as exc:  # noqa: BLE001
        health.mark_failed(provider, str(exc))
        raise ProviderError(f"{provider} failed: {exc}") from exc

    yield first
    try:
        async for token in inner:
            yield token
    except ProviderError as exc:
        health.mark_failed(provider, str(exc))
        raise
    else:
        health.mark_ok(provider)


async def _stream_model_inner(
    entry: ModelEntry,
    messages: Sequence[Message],
    timeout: float,
    relaxed: bool = False,  # deadline is handled by the caller
) -> AsyncIterator[str]:
    provider = entry.provider

    if provider == "gemini":
        async for token in _stream_gemini(entry.model, messages, timeout=timeout):
            yield token
    elif provider == "nvidia":
        async for token in _stream_openai_sse(
            settings.nvidia_url, settings.nvidia_key, entry.model, messages,
            timeout=timeout,
        ):
            yield token
    elif provider == "glm":
        async for token in _stream_openai_sse(
            settings.glm_url, settings.glm_key, entry.model, messages,
            timeout=timeout,
        ):
            yield token
    elif provider == "deepseek":
        if not settings.deepseek_key:
            raise ProviderError("DEEPSEEK_API_KEY not set")
        async for token in _stream_openai_sse(
            settings.deepseek_url, settings.deepseek_key, entry.model, messages,
            timeout=timeout,
        ):
            yield token
    elif provider == "ollama":
        async for token in _stream_ollama(entry.model, messages, timeout=timeout):
            yield token
    elif provider == "claude_code":
        prompt = "\n\n".join(m.get("content", "") for m in messages)
        async for token in _stream_claude_code(prompt, timeout=max(timeout, 300)):
            yield token
    else:
        raise ProviderError(f"unknown provider {provider!r}")


async def complete(entry: ModelEntry, messages: Sequence[Message]) -> str:
    """Non-streaming convenience wrapper (used by the tool loop)."""
    parts: List[str] = []
    async for token in stream_model(entry, messages):
        parts.append(token)
    return "".join(parts)
