"""Agent tools for Ruhit 2 — shell, files, apps, web, news, memory.

The model asks for a tool by emitting a single JSON object:

    {"tool": "shell", "args": {"command": "dir"}}

That protocol works identically on every provider (no native function-calling
support required), so the fallback chain stays uniform.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List

from config import settings

MAX_OUTPUT = 6000
HOME = Path.home()

TOOL_SPECS: List[Dict[str, Any]] = [
    {
        "name": "shell",
        "description": "Run a shell command on this Windows PC and return stdout/stderr.",
        "args": {"command": "string", "timeout": "int (optional, default 60)"},
    },
    {
        "name": "run_powershell",
        "description": "Run a PowerShell command (preferred for Windows app control).",
        "args": {"command": "string"},
    },
    {
        "name": "open_app",
        "description": "Launch an application, file, folder or URL on this PC.",
        "args": {"target": "string (e.g. notepad, chrome, C:/path, https://...)"},
    },
    {
        "name": "read_file",
        "description": "Read a text file from disk.",
        "args": {"path": "string", "max_chars": "int (optional)"},
    },
    {
        "name": "write_file",
        "description": "Create or overwrite a text file.",
        "args": {"path": "string", "content": "string"},
    },
    {
        "name": "list_dir",
        "description": "List files in a directory.",
        "args": {"path": "string"},
    },
    {
        "name": "web_search",
        "description": "Search the web (DuckDuckGo HTML) and return top results.",
        "args": {"query": "string"},
    },
    {
        "name": "fetch_url",
        "description": "Download a web page and return its text (trimmed).",
        "args": {"url": "string"},
    },
    {
        "name": "news",
        "description": "Fetch latest headlines from trusted RSS feeds.",
        "args": {"topic": "string (optional)", "limit": "int (optional)"},
    },
    {
        "name": "remember",
        "description": "Store a durable fact about the user in long-term memory.",
        "args": {"text": "string"},
    },
    {
        "name": "recall",
        "description": "Search long-term memory for relevant facts.",
        "args": {"query": "string"},
    },
    {
        "name": "email_list",
        "description": "List recent Gmail messages (sender, subject, date).",
        "args": {"limit": "int (optional)", "unread_only": "bool (optional)"},
    },
    {
        "name": "email_read",
        "description": "Read the body of the Nth most recent email (1 = newest).",
        "args": {"index": "int (optional)"},
    },
    {
        "name": "email_send",
        "description": "Send an email from the user's Gmail account.",
        "args": {"to": "string", "subject": "string", "body": "string"},
    },
    {
        "name": "whatsapp_send",
        "description": "Send a WhatsApp message through the paired desktop session.",
        "args": {"to": "phone number with country code", "text": "string"},
    },
    {
        "name": "whatsapp_read",
        "description": "Read recent WhatsApp messages received by this PC.",
        "args": {"limit": "int (optional)"},
    },
    {
        "name": "schedule_task",
        "description": "Create a recurring task that runs on a cron schedule.",
        "args": {"name": "string", "prompt": "string", "cron": "string e.g. '0 9 * * *'"},
    },
    {
        "name": "list_schedules",
        "description": "List the assistant's recurring scheduled tasks.",
        "args": {},
    },
    {
        "name": "run_python",
        "description": "Execute Python code and return what it prints.",
        "args": {"code": "string"},
    },
    {
        "name": "screenshot",
        "description": "Capture the screen to a PNG file and return its path.",
        "args": {"path": "string (optional)"},
    },
    {
        "name": "clipboard_get",
        "description": "Read the current Windows clipboard text.",
        "args": {},
    },
    {
        "name": "clipboard_set",
        "description": "Copy text to the Windows clipboard.",
        "args": {"text": "string"},
    },
    {
        "name": "window_list",
        "description": "List visible windows with their titles.",
        "args": {},
    },
    {
        "name": "window_focus",
        "description": "Bring a window to the front by title fragment.",
        "args": {"title": "string"},
    },
    {
        "name": "read_pdf",
        "description": "Extract text from a PDF file.",
        "args": {"path": "string", "pages": "string like '1-5' (optional)"},
    },
    {
        "name": "use_skill",
        "description": "Load a skill's full instructions before doing that kind of task.",
        "args": {"name": "string"},
    },
    {
        "name": "create_skill",
        "description": "Save a new reusable skill after solving a repeatable task.",
        "args": {"name": "string", "description": "string", "instructions": "string"},
    },
    {
        "name": "reflect",
        "description": "Summarise this session into durable memories about the user.",
        "args": {},
    },
]

FEEDS = {
    "world": [
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://www.aljazeera.com/xml/rss/all.xml",
    ],
    "tech": [
        "https://feeds.arstechnica.com/arstechnica/technology-lab",
        "https://techcrunch.com/feed/",
    ],
    "ai": [
        "https://news.google.com/rss/search?q=artificial+intelligence&hl=en-US&gl=US&ceid=US:en",
    ],
    "bd": [
        "https://www.thedailystar.net/frontpage/rss.xml",
        "https://en.prothomalo.com/feed",
    ],
}


def _trim(text: str, limit: int = MAX_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…[{len(text) - limit} chars truncated]"


# ---------------------------------------------------------------------------
# Individual tools
# ---------------------------------------------------------------------------


def tool_shell(command: str, timeout: int = 60) -> str:
    if not settings.allow_shell:
        return "shell disabled by config (ALLOW_SHELL=false)"
    try:
        proc = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=min(int(timeout), 300),
            cwd=str(HOME),
            encoding="utf-8",
            errors="ignore",
        )
    except subprocess.TimeoutExpired:
        return f"command timed out after {timeout}s"
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    return _trim(out.strip() or f"(no output, exit {proc.returncode})")


def tool_powershell(command: str) -> str:
    return tool_shell(f'powershell -NoProfile -Command "{command}"')


def tool_open_app(target: str) -> str:
    try:
        os.startfile(target)  # type: ignore[attr-defined]  # Windows only
        return f"launched: {target}"
    except OSError:
        try:
            subprocess.Popen(f'start "" "{target}"', shell=True, cwd=str(HOME))
            return f"launched via start: {target}"
        except Exception as exc:  # noqa: BLE001
            return f"could not launch {target}: {exc}"


def tool_read_file(path: str, max_chars: int = MAX_OUTPUT) -> str:
    candidate = Path(os.path.expandvars(path)).expanduser()
    if not candidate.is_file():
        return f"not a file: {candidate}"
    try:
        return _trim(candidate.read_text(encoding="utf-8", errors="ignore"), int(max_chars))
    except OSError as exc:
        return f"read failed: {exc}"


def tool_write_file(path: str, content: str) -> str:
    if not settings.allow_file_write:
        return "file writing disabled by config (ALLOW_FILE_WRITE=false)"
    target = Path(os.path.expandvars(path)).expanduser()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"wrote {len(content)} chars to {target}"
    except OSError as exc:
        return f"write failed: {exc}"


def tool_list_dir(path: str = ".") -> str:
    target = Path(os.path.expandvars(path)).expanduser()
    if not target.is_dir():
        return f"not a directory: {target}"
    entries = []
    for item in sorted(target.iterdir())[:200]:
        entries.append(f"{'DIR ' if item.is_dir() else 'FILE'} {item.name}")
    return _trim("\n".join(entries) or "(empty)")


def tool_web_search(query: str, limit: int = 5) -> str:
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Ruhit2"})
    try:
        html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001
        return f"search failed: {exc}"
    hits = re.findall(
        r'<a rel="nofollow" class="result__a" href="([^"]+)">(.*?)</a>', html, re.S
    )
    results = []
    for href, title in hits[: int(limit)]:
        clean = re.sub(r"<[^>]+>", "", title).strip()
        results.append(f"- {clean}\n  {href}")
    return _trim("\n".join(results) or "no results")


def tool_fetch_url(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Ruhit2"})
    try:
        raw = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001
        return f"fetch failed: {exc}"
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return _trim(text)


def tool_news(topic: str = "world", limit: int = 8) -> str:
    feeds = FEEDS.get(topic.lower(), FEEDS["world"])
    items: List[str] = []
    for feed in feeds:
        try:
            raw = urllib.request.urlopen(
                urllib.request.Request(feed, headers={"User-Agent": "Mozilla/5.0"}),
                timeout=20,
            ).read()
            root = ET.fromstring(raw)
            for item in root.iter("item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if title:
                    items.append(f"- {title}\n  {link}")
                if len(items) >= int(limit):
                    break
        except Exception:  # noqa: BLE001
            continue
        if len(items) >= int(limit):
            break
    return _trim("\n".join(items[: int(limit)]) or "no headlines available")


def tool_remember(text: str) -> str:
    from memory import store_fact

    store_fact(text)
    return "remembered"


def tool_recall(query: str) -> str:
    from memory import search_facts

    hits = search_facts(query)
    return _trim("\n".join(hits) or "nothing remembered about that yet")


def tool_run_python(code: str) -> str:
    """Execute Python in a subprocess and return captured stdout/stderr."""
    if not code.strip():
        return "no code provided"
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=120,
            cwd=str(HOME),
            encoding="utf-8",
            errors="ignore",
        )
    except subprocess.TimeoutExpired:
        return "python timed out after 120s"
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    return _trim(out.strip() or f"(no output, exit {proc.returncode})")


def tool_screenshot(path: str = "") -> str:
    """Capture the primary screen to PNG using .NET (no extra dependency)."""
    target = path or str(HOME / "Pictures" / "ruhit2-screenshot.png")
    target_path = Path(os.path.expandvars(target)).expanduser()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
        "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
        "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
        "$g=[System.Drawing.Graphics]::FromImage($bmp);"
        "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
        f"$bmp.Save('{target_path}',[System.Drawing.Imaging.ImageFormat]::Png);"
        "Write-Output 'ok'"
    )
    result = tool_shell(f'powershell -NoProfile -Command "{script}"', timeout=60)
    return f"saved screenshot: {target_path}" if "ok" in result.lower() else result


def tool_clipboard_set(text: str) -> str:
    tmp = HOME / ".ruhit2-clip.txt"
    try:
        tmp.write_text(text, encoding="utf-8")
        result = tool_shell(
            f'powershell -NoProfile -Command "Get-Content -Raw -Encoding UTF8 \\"{tmp}\\" | Set-Clipboard"'
        )
        tmp.unlink(missing_ok=True)
        return "copied to clipboard" if "error" not in result.lower() else result
    except OSError as exc:
        return f"clipboard failed: {exc}"


def tool_window_list() -> str:
    # Format-Table avoids nested quotes, which PowerShell mangles inside
    # `-Command "..."` on the Windows shell.
    script = (
        "Get-Process | Where-Object {$_.MainWindowTitle -ne ''} | "
        "Select-Object -First 40 -Property Id,MainWindowTitle | "
        "Format-Table -AutoSize | Out-String -Width 120"
    )
    return tool_shell(f'powershell -NoProfile -Command "{script}"')


def tool_window_focus(title: str) -> str:
    """Bring a window to the front (WScript.Shell.AppActivate — no P/Invoke)."""
    if not title:
        return "no window title given"
    safe = title.replace("'", "")
    script = (
        f"$p=Get-Process | Where-Object {{$_.MainWindowTitle -like '*{safe}*'}} | "
        "Select-Object -First 1; "
        "if($p){$sh=New-Object -ComObject WScript.Shell; "
        "$sh.AppActivate($p.Id) | Out-Null; "
        'Write-Output "focused: $($p.MainWindowTitle)"}'
        "else{Write-Output 'window not found'}"
    )
    return tool_shell(f'powershell -NoProfile -Command "{script}"')


def tool_read_pdf(path: str, pages: str = "") -> str:
    candidate = Path(os.path.expandvars(path)).expanduser()
    if not candidate.is_file():
        return f"not a file: {candidate}"
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(candidate))
        indices = range(len(reader.pages))
        if pages and "-" in pages:
            start, _, end = pages.partition("-")
            try:
                indices = range(max(0, int(start) - 1), min(len(reader.pages), int(end)))
            except ValueError:
                pass
        text = "\n".join((reader.pages[i].extract_text() or "") for i in indices)
        return _trim(text.strip() or "(no extractable text — scanned PDF?)")
    except ImportError:
        return "pypdf not installed (pip install pypdf)"
    except Exception as exc:  # noqa: BLE001
        return f"pdf read failed: {exc}"


def tool_reflect() -> str:
    """Persist a compact summary of the conversation as durable facts."""
    import memory

    rows = memory.history("default", limit=40)
    if not rows:
        return "nothing to reflect on yet"
    transcript = "\n".join(f"{r['role']}: {r['content']}" for r in rows)[-4000:]
    facts = _distil_facts(transcript)
    for fact in facts:
        memory.store_fact(fact)
    return f"remembered {len(facts)} facts" if facts else "nothing durable found"


def _distil_facts(transcript: str) -> "list[str]":
    """Ask the configured model for durable facts; never raise."""
    import asyncio
    import re as _re

    from config import ModelEntry as _Entry
    from providers import stream_model

    prompt = (
        "Extract only durable facts about the user (preferences, projects, "
        "people, recurring tasks). One per line, max 8, no commentary. "
        "If nothing is durable, output nothing.\n\n" + transcript
    )

    async def run() -> str:
        text = ""
        entry = _Entry("gemini", "gemini-3.1-flash-lite")
        try:
            async for token in stream_model(
                entry, [{"role": "user", "content": prompt}], timeout=45
            ):
                text += token
                if len(text) > 1200:
                    break
        except Exception:
            return ""
        return text

    try:
        out = asyncio.run(run())
    except Exception:
        return ""
    facts = []
    for line in out.splitlines():
        line = _re.sub(r"^[-*\d.\s]+", "", line).strip()
        if 8 < len(line) < 200:
            facts.append(line)
    return facts[:8]


def run_tool(name: str, args: Dict[str, Any]) -> str:
    """Dispatch a tool call by name; never raises."""
    try:
        if name == "shell":
            return tool_shell(args.get("command", ""), args.get("timeout", 60))
        if name == "run_powershell":
            return tool_powershell(args.get("command", ""))
        if name == "open_app":
            return tool_open_app(args.get("target", ""))
        if name == "read_file":
            return tool_read_file(args.get("path", ""), args.get("max_chars", MAX_OUTPUT))
        if name == "write_file":
            return tool_write_file(args.get("path", ""), args.get("content", ""))
        if name == "list_dir":
            return tool_list_dir(args.get("path", "."))
        if name == "web_search":
            return tool_web_search(args.get("query", ""))
        if name == "fetch_url":
            return tool_fetch_url(args.get("url", ""))
        if name == "news":
            return tool_news(args.get("topic", "world"), args.get("limit", 8))
        if name == "remember":
            return tool_remember(args.get("text", ""))
        if name == "recall":
            return tool_recall(args.get("query", ""))
        if name == "email_list":
            from connectors import email_list

            return email_list(args.get("limit", 10), bool(args.get("unread_only", False)))
        if name == "email_read":
            from connectors import email_read

            return email_read(int(args.get("index", 1)))
        if name == "email_send":
            from connectors import email_send

            return email_send(
                args.get("to", ""), args.get("subject", ""), args.get("body", "")
            )
        if name == "whatsapp_send":
            from connectors import whatsapp_send

            return whatsapp_send(args.get("to", ""), args.get("text", ""))
        if name == "whatsapp_read":
            from connectors import whatsapp_read

            return whatsapp_read(int(args.get("limit", 10)))
        if name == "schedule_task":
            import scheduler

            task_id = scheduler.add_task(
                args.get("name", "task"), args.get("prompt", ""), args.get("cron", "0 9 * * *")
            )
            return f"scheduled task {task_id}"
        if name == "run_python":
            return tool_run_python(args.get("code", ""))
        if name == "screenshot":
            return tool_screenshot(args.get("path", ""))
        if name == "clipboard_get":
            return tool_shell("powershell -NoProfile -Command Get-Clipboard -Raw")
        if name == "clipboard_set":
            return tool_clipboard_set(args.get("text", ""))
        if name == "window_list":
            return tool_window_list()
        if name == "window_focus":
            return tool_window_focus(args.get("title", ""))
        if name == "read_pdf":
            return tool_read_pdf(args.get("path", ""), args.get("pages", ""))
        if name == "use_skill":
            import skills

            return skills.get_skill(args.get("name", ""))
        if name == "create_skill":
            import skills

            return skills.create_skill(
                args.get("name", "skill"),
                args.get("description", ""),
                args.get("instructions", ""),
            )
        if name == "reflect":
            return tool_reflect()
        if name == "list_schedules":
            import scheduler

            rows = scheduler.list_tasks()
            if not rows:
                return "no scheduled tasks"
            return "\n".join(
                f"- {t['name']} [{t['cron']}] {'on' if t['enabled'] else 'off'}"
                for t in rows
            )
        return f"unknown tool: {name}"
    except Exception as exc:  # noqa: BLE001
        return f"tool {name} failed: {exc}"


def tool_prompt_block() -> str:
    """Compact tool menu injected into the system prompt.

    Kept terse on purpose: every token here is paid for on each turn, and a
    lean prompt measurably shortens the first-token latency on the free tier.
    """
    lines = ["Tools (one call per reply):"]
    for spec in TOOL_SPECS:
        args = ",".join(spec["args"].keys())
        lines.append(f"- {spec['name']}({args}): {spec['description']}")
    lines.append('Call one with ONLY: {"tool":"<name>","args":{...}}')
    return "\n".join(lines)


TOOL_CALL_RE = re.compile(r'\{\s*"tool"\s*:\s*"([a-z_]+)"\s*,\s*"args"\s*:\s*(\{.*?\})\s*\}', re.S)


def extract_tool_call(text: str) -> tuple[str, Dict[str, Any]] | None:
    match = TOOL_CALL_RE.search(text)
    if not match:
        return None
    try:
        return match.group(1), json.loads(match.group(2))
    except ValueError:
        return None
