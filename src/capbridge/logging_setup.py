"""Configura o log de diagnóstico em %APPDATA%/CapBridge/capbridge.log."""

from __future__ import annotations

import logging

from capbridge.config import config_path


def setup_logging() -> None:
    log_path = config_path().parent / "capbridge.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s %(levelname)-7s %(threadName)-10s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
    )
