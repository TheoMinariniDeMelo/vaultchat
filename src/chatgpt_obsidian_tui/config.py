from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(ValueError):
    """Raised when required configuration is missing or invalid."""


@dataclass(slots=True)
class AppConfig:
    openai_api_key: str
    openai_model: str
    obsidian_vault_path: Path
    chat_history_db_path: Path
    chat_history_limit: int = 20


def load_config(env_file: str | Path | None = None) -> AppConfig:
    """Load configuration from a .env file and environment variables."""
    load_dotenv(dotenv_path=env_file)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    model = os.getenv("OPENAI_MODEL", "gpt-5.5").strip()
    raw_vault_path = os.getenv("OBSIDIAN_VAULT_PATH", "").strip()
    raw_history_db_path = os.getenv(
        "CHAT_HISTORY_DB_PATH",
        "~/.chatgpt-obsidian-tui/history.db",
    ).strip()

    if not api_key:
        raise ConfigError("OPENAI_API_KEY is required.")

    if not raw_vault_path:
        raise ConfigError("OBSIDIAN_VAULT_PATH is required.")

    vault_path = Path(raw_vault_path).expanduser().resolve()
    history_db_path = _resolve_path(raw_history_db_path)

    if not vault_path.exists():
        raise ConfigError(f"OBSIDIAN_VAULT_PATH does not exist: {vault_path}")

    if not vault_path.is_dir():
        raise ConfigError(f"OBSIDIAN_VAULT_PATH is not a directory: {vault_path}")

    if not model:
        raise ConfigError("OPENAI_MODEL cannot be empty.")

    return AppConfig(
        openai_api_key=api_key,
        openai_model=model,
        obsidian_vault_path=vault_path,
        chat_history_db_path=history_db_path,
    )


def _resolve_path(raw_path: str) -> Path:
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()
