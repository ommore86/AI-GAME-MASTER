"""Environment configuration for AI Game Master."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables with safe defaults."""

    llm_base_url: str
    llm_model: str
    llm_api_key: str
    llm_timeout_seconds: float
    mock_llm: bool
    world_path: Path
    rules_path: Path
    db_path: Path
    turn_log_path: Path
    port: int


def get_settings() -> Settings:
    """Read current environment variables into a Settings instance."""
    return Settings(
        llm_base_url=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/"),
        llm_model=os.getenv("LLM_MODEL", "qwen3:4b"),
        llm_api_key=os.getenv("LLM_API_KEY", "none"),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "25")),
        mock_llm=os.getenv("MOCK_LLM", "0").strip().lower() in {"1", "true", "yes"},
        world_path=Path(os.getenv("WORLD_PATH", "world.yaml")),
        rules_path=Path(os.getenv("RULES_PATH", "RULES.md")),
        db_path=Path(os.getenv("DB_PATH", "data/game.db")),
        turn_log_path=Path(os.getenv("TURN_LOG_PATH", "logs/turns.jsonl")),
        port=int(os.getenv("PORT", "8000")),
    )

