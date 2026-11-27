"""Skills — reusable expertise the assistant loads on demand.

A skill is a directory under ``skills/`` holding a SKILL.md with YAML front
matter:

    ---
    name: code-review
    description: Review code for bugs, security and clarity
    ---
    (instructions...)

The model sees only the one-line menu in its system prompt; when a task matches,
it calls ``use_skill`` and the full text is injected for that turn. This keeps
everyday prompts small (faster first token) while making deep expertise
available — the pattern used by Voyager/Claude-Code style agents.

Skills can be written by the assistant itself (``create_skill``), which is the
skill-synthesis pillar of self-improvement.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

from config import ROOT

SKILLS_DIR = ROOT / "skills"
_FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.S)


def _parse(path: Path) -> tuple[Dict[str, str], str]:
    raw = path.read_text(encoding="utf-8", errors="ignore")
    match = _FRONT_MATTER.match(raw)
    if not match:
        return {"name": path.parent.name, "description": ""}, raw
    meta: Dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    return meta, match.group(2).strip()


def list_skills() -> List[Dict[str, str]]:
    if not SKILLS_DIR.is_dir():
        return []
    out: List[Dict[str, str]] = []
    for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        meta, _ = _parse(path)
        out.append(
            {
                "name": meta.get("name") or path.parent.name,
                "description": meta.get("description", ""),
                "path": str(path),
            }
        )
    return out


def get_skill(name: str) -> str:
    """Return the full instructions for *name*, or a helpful error."""
    wanted = name.strip().lower()
    for path in SKILLS_DIR.glob("*/SKILL.md"):
        meta, body = _parse(path)
        if (meta.get("name") or path.parent.name).lower() == wanted:
            return body
    available = ", ".join(s["name"] for s in list_skills()) or "none"
    return f"No skill named {name!r}. Available: {available}"


def menu() -> str:
    """One line per skill — injected into the system prompt."""
    skills = list_skills()
    if not skills:
        return ""
    lines = ["Skills (call use_skill(name) before doing the task):"]
    for skill in skills:
        lines.append(f"- {skill['name']}: {skill['description']}")
    return "\n".join(lines)


def create_skill(name: str, description: str, instructions: str) -> str:
    """Write a new skill to disk (self-authored expertise)."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "skill"
    folder = SKILLS_DIR / slug
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SKILL.md"
    body = (
        f"---\nname: {slug}\ndescription: {description.strip()}\n---\n\n"
        f"{instructions.strip()}\n"
    )
    path.write_text(body, encoding="utf-8")
    return f"skill '{slug}' saved to {path}"
