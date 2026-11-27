"""Provider health tracking.

A dead provider (exhausted balance, revoked key, network blip) must not cost a
timeout on every single turn. Each failure puts that provider on a short
cool-down so the router skips it and falls through the chain immediately.
"""

from __future__ import annotations

import time
from typing import Dict

# provider key -> unix time until which it should be skipped
_cooldown: Dict[str, float] = {}

# How long a provider stays skipped after a hard failure.
COOLDOWN_SECONDS = 300

# Substrings that mean "this account cannot serve requests right now" —
# no point retrying these every turn.
HARD_FAILURES = (
    "insufficient balance",
    "insufficient_quota",
    "quota",
    "401",
    "402",
    "403",
    "invalid api key",
    "unauthorized",
)


def mark_failed(provider: str, reason: str = "") -> None:
    """Record a failure; hard failures cool down longer than transient ones."""
    lowered = reason.lower()
    seconds = COOLDOWN_SECONDS if any(h in lowered for h in HARD_FAILURES) else 60
    _cooldown[provider] = time.time() + seconds
    print(f"[health] {provider} unavailable for {seconds}s: {reason[:120]}")


def mark_ok(provider: str) -> None:
    _cooldown.pop(provider, None)


def is_available(provider: str) -> bool:
    until = _cooldown.get(provider)
    if until is None:
        return True
    if time.time() >= until:
        _cooldown.pop(provider, None)
        return True
    return False


def snapshot() -> Dict[str, str]:
    now = time.time()
    return {
        provider: f"cooldown {int(until - now)}s"
        for provider, until in _cooldown.items()
        if until > now
    }
