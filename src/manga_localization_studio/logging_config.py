"""Rotating local logs; no project images or file contents are transmitted."""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configure_logging(log_dir: Path | str | None = None) -> Path:
    if log_dir is None:
        configured = os.environ.get("MLS_LOG_DIR")
        if configured:
            target = Path(configured).expanduser()
        elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
            target = Path(os.environ["LOCALAPPDATA"]) / "MangaLocalizationStudio" / "logs"
        else:
            target = Path.home() / ".local" / "state" / "manga-localization-studio"
    else:
        target = Path(log_dir).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    log_path = target / "application.log"

    root = logging.getLogger("manga_localization_studio")
    if not root.handlers:
        root.setLevel(logging.INFO)
        handler = RotatingFileHandler(
            log_path,
            maxBytes=2_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root.addHandler(handler)
    return log_path
