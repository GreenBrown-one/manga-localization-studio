from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .gui.main_window import MainWindow
from .logging_config import configure_logging


def run_gui(initial_project: Path | None = None) -> int:
    log_path = configure_logging()
    logger = logging.getLogger("manga_localization_studio")
    logger.info("Starting Manga Localization Studio; log=%s", log_path)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Manga Localization Studio")
    app.setOrganizationName("GreenBrown-one")
    app.setStyle("Fusion")
    window = MainWindow(initial_project=initial_project)
    window.show()
    return app.exec()
