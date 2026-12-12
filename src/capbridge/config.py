"""Leitura/gravação da configuração do usuário em %APPDATA%/CapBridge/config.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def config_path() -> Path:
    override = os.environ.get("CAPBRIDGE_CONFIG_PATH")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA", str(Path.home()))
    return Path(appdata) / "CapBridge" / "config.json"


@dataclass
class Settings:
    camera_index: int | None = None
    camera_name: str | None = None
    camera_vid: int | None = None
    camera_pid: int | None = None
    video_preset_label: str | None = None
    audio_input_index: int | None = None
    audio_input_name: str | None = None
    audio_output_index: int | None = None
    audio_output_name: str | None = None
    audio_format_label: str | None = None
    volume: float = 1.0
    muted: bool = False
    delay_ms: float = 80.0
    invert_channels: bool = False


def load_settings() -> Settings:
    path = config_path()
    if not path.exists():
        return Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Settings()
    known_fields = Settings.__dataclass_fields__.keys()
    return Settings(**{k: v for k, v in data.items() if k in known_fields})


def save_settings(settings: Settings) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
