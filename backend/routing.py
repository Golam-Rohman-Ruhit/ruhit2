"""Task classification: pick the model tier for a prompt.

Rules (mirrors routing.yaml):
  * coding-looking request -> "coding" tier (Claude Code on DeepSeek)
  * hard reasoning/analysis -> "hard" tier (DeepSeek V4 Pro)
  * everything else -> "default" tier (Gemini -> NVIDIA -> GLM -> Ollama)
"""

from __future__ import annotations

import re
from typing import Literal

from config import settings

TierName = Literal["default", "hard", "coding"]

_CODE_FENCE = re.compile(r"```")
_CODE_SHAPE = re.compile(r"\bdef |\bclass |^import |\bfunction\s*\(", re.M)


def _score(prompt: str) -> tuple[int, int]:
    """Return (hard_score, coding_score) for a prompt.

    Each distinct keyword adds 2 points (capped at 6) so two related signals
    escalate while a single incidental word ("python") does not.
    """
    text = prompt.lower()
    cfg = settings.classifier or {}

    coding = 0
    for kw in cfg.get("coding_keywords") or []:
        if kw in text:
            coding += 2
            if coding >= 6:
                break

    for ext in cfg.get("coding_file_hints") or []:
        if ext in text:
            coding += 1
            break

    hard = 0
    for kw in cfg.get("hard_keywords") or []:
        if kw in text:
            hard += 2
            if hard >= 6:
                break

    length = len(prompt)
    max_simple = int(cfg.get("max_simple_chars", 400))
    if length > max_simple * 2:
        hard += 2
    elif length > max_simple:
        hard += 1

    if _CODE_FENCE.search(prompt):
        coding += 2
    if _CODE_SHAPE.search(prompt):
        coding += 1

    return hard, coding


def classify(prompt: str) -> TierName:
    """Return the tier that should answer *prompt*."""
    hard, coding = _score(prompt)
    cfg = settings.classifier or {}
    hard_threshold = int(cfg.get("hard_threshold", 3))
    coding_threshold = int(cfg.get("coding_threshold", 4))

    if coding >= coding_threshold and coding >= hard:
        return "coding"
    if hard >= hard_threshold:
        return "hard"
    return "default"


def detect_language(text: str) -> str:
    """Return 'bn' when the text contains Bengali script, else 'en'."""
    for ch in text:
        if "ঀ" <= ch <= "৿":
            return "bn"
    return "en"
