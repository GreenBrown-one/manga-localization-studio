from __future__ import annotations

from pathlib import Path

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # Minimal Linux containers may not ship libEGL.
    pytest.skip(f"PySide6 runtime is unavailable: {exc}", allow_module_level=True)

from manga_localization_studio.gui.main_window import MainWindow
from manga_localization_studio.models import BoundingBox, ImageSize, Page, TextRegion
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


@pytest.mark.gui
def test_m2_panel_lists_region_and_image_overlay_offscreen(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    project_path = tmp_path / "project.json"
    document = ProjectDocument.create(project_path, "GUI M2")
    document.project.settings.ocr_adapter_id = "manual_entry"
    document.project.settings.cross_check_ocr_adapter_id = "manga_ocr"
    document.project.pages = [
        Page(
            id="page_gui",
            source_path="missing-preview-is-safe.png",
            source_size=ImageSize(width=100, height=120),
            regions=[
                TextRegion(
                    id="page_gui_region_0001",
                    source_bbox=BoundingBox(x1=10, y1=20, x2=60, y2=90),
                )
            ],
            next_region_index=2,
        )
    ]
    document.save()

    window = MainWindow(initial_project=project_path)
    assert window.m2_panel.region_list.count() == 1
    assert window.m2_panel.current_region_id == "page_gui_region_0001"
    assert "page_gui_region_0001" in window.original_view._region_items
    assert window.m2_panel.ocr_id == "manual_entry"
    assert window.m2_panel.cross_check_id == "manga_ocr"
    window.close()
    app.processEvents()
