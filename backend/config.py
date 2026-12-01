"""Configuration management for Phone Activity Logger."""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BASE_DIR / "data"


@dataclass
class AppConfig:
    """Application settings persisted in data/config.json."""

    api_key: str
    port: int = 8765
    host: str = "0.0.0.0"
    public_url: Optional[str] = None
    cloud_url: Optional[str] = None
    cloud_api_key: Optional[str] = None
    data_dir: Path = DEFAULT_DATA_DIR

    @property
    def db_path(self) -> Path:
        return self.data_dir / "activity.db"

    @property
    def excel_path(self) -> Path:
        return self.data_dir / "Phone_Activity_Log.xlsx"

    @property
    def excel_fallback_path(self) -> Path:
        return self.data_dir / "Phone_Activity_Log_latest.xlsx"

    @property
    def config_file(self) -> Path:
        return self.data_dir / "config.json"

    def save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "api_key": self.api_key,
            "port": self.port,
            "host": self.host,
            "public_url": self.public_url,
            "cloud_url": self.cloud_url,
            "cloud_api_key": self.cloud_api_key,
        }
        self.config_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_config(data_dir: Optional[Path] = None) -> AppConfig:
    """Load or initialize configuration in data/config.json."""
    target_dir = Path(os.environ.get("PAL_DATA_DIR", str(data_dir or DEFAULT_DATA_DIR)))
    target_dir.mkdir(parents=True, exist_ok=True)
    config_file = target_dir / "config.json"

    env_public_url = os.environ.get("PUBLIC_TUNNEL_URL") or None
    env_api_key = os.environ.get("PAL_API_KEY") or None
    env_cloud_url = os.environ.get("CLOUD_WORKER_URL") or None
    env_cloud_api_key = os.environ.get("CLOUD_API_KEY") or None

    if config_file.exists():
        raw = json.loads(config_file.read_text(encoding="utf-8"))
        cfg = AppConfig(
            api_key=env_api_key or raw.get("api_key") or secrets.token_hex(16),
            port=int(raw.get("port", 8765)),
            host=str(raw.get("host", "0.0.0.0")),
            public_url=env_public_url or raw.get("public_url") or None,
            cloud_url=env_cloud_url or raw.get("cloud_url") or None,
            cloud_api_key=env_cloud_api_key or raw.get("cloud_api_key") or None,
            data_dir=target_dir,
        )
        if not raw.get("api_key"):
            cfg.save()
        return cfg

    cfg = AppConfig(
        api_key=env_api_key or secrets.token_hex(16),
        public_url=env_public_url,
        cloud_url=env_cloud_url,
        cloud_api_key=env_cloud_api_key,
        data_dir=target_dir,
    )
    cfg.save()
    return cfg
