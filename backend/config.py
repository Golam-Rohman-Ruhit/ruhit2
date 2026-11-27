"""Settings loader for Ruhit 2 — .env + routing.yaml, no code edits needed."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load_env() -> None:
    """Load ROOT/.env into os.environ without overwriting real env vars."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env()


@dataclass
class ModelEntry:
    provider: str
    model: str


@dataclass
class Tier:
    name: str
    label: str
    chain: List[ModelEntry] = field(default_factory=list)


class Settings:
    """Runtime settings built from .env and routing.yaml."""

    def __init__(self) -> None:
        routing_path = Path(os.environ.get("ROUTING_CONFIG", ROOT / "routing.yaml"))
        data: Dict[str, Any] = {}
        if routing_path.exists():
            data = yaml.safe_load(routing_path.read_text(encoding="utf-8")) or {}

        self.tiers: Dict[str, Tier] = {}
        for name, tier in (data.get("tiers") or {}).items():
            self.tiers[name] = Tier(
                name=name,
                label=tier.get("label", name),
                chain=[ModelEntry(**entry) for entry in tier.get("chain", [])],
            )
        if "default" not in self.tiers:
            self.tiers["default"] = Tier(
                name="default",
                label="fallback",
                chain=[ModelEntry("gemini", "gemini-3.1-flash-lite")],
            )

        self.classifier: Dict[str, Any] = data.get("classifier") or {}
        self.voice: Dict[str, Any] = data.get("voice") or {}
        self.behavior: Dict[str, Any] = data.get("behavior") or {}

        # Keys — read from env only. Never logged, never echoed.
        self.gemini_key = os.environ.get("GEMINI_API_KEY", "")
        self.nvidia_key = os.environ.get("NVIDIA_API_KEY") or os.environ.get(
            "NIM_API_KEY", ""
        )
        self.glm_key = os.environ.get("GLM_API_KEY", "")
        self.deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "")
        self.ollama_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        self.nvidia_url = os.environ.get(
            "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"
        ).rstrip("/")
        self.glm_url = os.environ.get(
            "GLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4"
        ).rstrip("/")
        self.deepseek_url = os.environ.get(
            "DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"
        ).rstrip("/")
        self.claude_cli = os.environ.get("CLAUDE_CLI", "claude")
        self.allow_shell = os.environ.get("ALLOW_SHELL", "true").lower() == "true"
        self.allow_file_write = (
            os.environ.get("ALLOW_FILE_WRITE", "true").lower() == "true"
        )
        self.request_timeout = float(os.environ.get("REQUEST_TIMEOUT", "90"))
        self.db_path = os.environ.get("RUHIT2_DB", str(ROOT / "data" / "ruhit2.db"))

    def tier(self, name: str) -> Tier:
        return self.tiers.get(name) or self.tiers["default"]


settings = Settings()
