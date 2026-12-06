"""Runtime settings read from the environment (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    db_path: Path
    config_dir: Path
    log_level: str

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ) if env is None else env
        return cls(
            db_path=Path(env.get("JOBRADAR_DB", "data/jobradar.sqlite3")),
            config_dir=Path(env.get("JOBRADAR_CONFIG_DIR", "config")),
            log_level=env.get("JOBRADAR_LOG_LEVEL", "INFO"),
        )
