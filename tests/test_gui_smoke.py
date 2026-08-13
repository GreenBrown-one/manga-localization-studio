from __future__ import annotations

from pathlib import Path

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # Minimal Linux containers may not ship libEGL.
    pytest.skip(f"PySide6 runtime is unavailable: {exc}", allow_module_level=True)

from manga_localization_studio.gui.main_window import MainWindow
from manga_localization_studio.persistence import ProjectDocument


@pytest.mark.gui
def test_main_window_opens_project_offscreen(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    project_path = tmp_path / "project.json"
    ProjectDocument.create(project_path, "GUI Smoke")
    window = MainWindow(initial_project=project_path)
    assert "GUI Smoke" in window.windowTitle()
    assert window.page_list.count() == 0
    window.close()
    app.processEvents()
