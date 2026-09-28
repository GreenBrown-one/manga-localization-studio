from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:
    pytest.skip(f"PySide6 runtime is unavailable: {exc}", allow_module_level=True)

from manga_localization_studio.gui.localization_panel import LocalizationPanel
from manga_localization_studio.gui.main_window import MainWindow
from manga_localization_studio.layout import find_cjk_font
from manga_localization_studio.models import (
    BoundingBox,
    Bubble,
    BubbleKind,
    ImageSize,
    LayoutRecord,
    Page,
    PairingMethod,
    Panel,
    ProcessingStatus,
    TextOrientation,
    TextRegion,
    TranslationRecord,
    TranslationStatus,
)
from manga_localization_studio.persistence import ProjectDocument


def _fixture(tmp_path: Path) -> tuple[ProjectDocument, Page]:
    for name in ("original.png", "clean.png", "translated.png"):
        Image.new("RGB", (120, 140), "white").save(tmp_path / name)
    document = ProjectDocument.create(tmp_path / "project.json", "GUI localization")
    first = TextRegion(
        id="region_1",
        source_bbox=BoundingBox(x1=80, y1=15, x2=110, y2=45),
        clean_bbox=BoundingBox(x1=78, y1=14, x2=112, y2=47),
        source_text="行く",
        panel_id="panel_1",
        bubble_id="bubble_1",
        reading_order_index=0,
        translation=TranslationRecord(
            text="走吧",
            status=TranslationStatus.REVIEW_REQUIRED,
            source_text_snapshot="行く",
            warnings=["QA: review"],
        ),
        layout=LayoutRecord(
            clean_bbox=BoundingBox(x1=82, y1=17, x2=108, y2=42),
            lines=["走吧"],
            orientation=TextOrientation.VERTICAL,
            font_path=find_cjk_font()[0],
            font_size=18,
            status=ProcessingStatus.NEEDS_REVIEW,
            warning="Bubble boundary needs review",
        ),
    )
    second = TextRegion(
        id="region_2",
        source_bbox=BoundingBox(x1=12, y1=75, x2=52, y2=100),
        clean_bbox=BoundingBox(x1=10, y1=72, x2=55, y2=104),
        source_text="待って",
        reading_order_index=1,
    )
    page = Page(
        id="page_1",
        source_path="original.png",
        source_size=ImageSize(width=120, height=140),
        clean_path="clean.png",
        clean_size=ImageSize(width=120, height=140),
        pairing_method=PairingMethod.MANUAL,
        regions=[first, second],
        panels=[
            Panel(
                id="panel_1",
                clean_bbox=BoundingBox(x1=0, y1=0, x2=120, y2=140),
                status=ProcessingStatus.MANUAL_CONFIRMED,
            )
        ],
        bubbles=[
            Bubble(
                id="bubble_1",
                panel_id="panel_1",
                polygon=[(75, 10), (115, 10), (115, 50), (75, 50)],
                safe_polygon=[(80, 15), (110, 15), (110, 45), (80, 45)],
                kind=BubbleKind.SPEECH,
                status=ProcessingStatus.NEEDS_REVIEW,
            )
        ],
        reading_order=["region_1", "region_2"],
    )
    document.project.pages.append(page)
    document.project.glossary["先生"] = "老师"
    document.save()
    return document, page


@pytest.mark.gui
def test_panel_translation_review_and_reading_order_signals(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    document, page = _fixture(tmp_path)
    panel = LocalizationPanel()
    panel.set_document(document)
    panel.set_page(page)

    assert panel.current_region_id == "region_1"
    assert "待译文复核 2" in panel.page_summary_label.text()
    assert "QA: review" in panel.region_warning_label.text()
    assert panel.source_text_edit.toPlainText() == "行く"
    assert panel.translation_text_edit.toPlainText() == "走吧"
    assert panel.glossary_list.count() == 1

    source: list[tuple[str, str]] = []
    translations: list[tuple[str, str, bool]] = []
    orders: list[list[str]] = []
    workflow: list[str] = []
    panel.analyze_requested.connect(lambda: workflow.append("analyze"))
    panel.translate_page_requested.connect(lambda: workflow.append("translate"))
    panel.validate_requested.connect(lambda: workflow.append("validate"))
    panel.layout_requested.connect(lambda: workflow.append("layout"))
    panel.source_text_saved.connect(lambda region_id, text: source.append((region_id, text)))
    panel.translation_saved.connect(
        lambda region_id, text, confirmed: translations.append((region_id, text, confirmed))
    )
    panel.reading_order_requested.connect(lambda ids: orders.append(ids))
    panel.analyze_button.click()
    panel.translate_page_button.click()
    panel.validate_button.click()
    panel.layout_button.click()
    assert workflow == ["analyze", "translate", "validate", "layout"]

    panel.source_text_edit.setPlainText("行こう")
    panel.source_confirm_button.click()
    panel.translation_text_edit.setPlainText("走吧！")
    panel.translation_draft_button.click()
    panel.translation_confirm_button.click()
    assert source == [("region_1", "行こう")]
    assert translations == [
        ("region_1", "走吧！", False),
        ("region_1", "走吧！", True),
    ]

    panel.order_list.setCurrentRow(1)
    panel.order_up_button.click()
    panel.order_save_button.click()
    assert orders == [["region_2", "region_1"]]
    panel.close()
    app.processEvents()


@pytest.mark.gui
def test_panel_emits_validated_geometry_layout_and_preview(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    document, page = _fixture(tmp_path)
    panel = LocalizationPanel()
    panel.set_document(document)
    panel.set_page(page)

    associations: list[tuple] = []
    bubbles: list[tuple] = []
    added_bubbles: list[tuple] = []
    layouts: list[tuple] = []
    previews: list[bool] = []
    exports: list[bool] = []
    volume_exports: list[bool] = []
    panel.association_requested.connect(lambda *args: associations.append(args))
    panel.bubble_geometry_requested.connect(lambda *args: bubbles.append(args))
    panel.bubble_add_requested.connect(lambda *args: added_bubbles.append(args))
    panel.layout_saved.connect(lambda *args: layouts.append(args))
    panel.preview_requested.connect(lambda: previews.append(True))
    panel.export_requested.connect(lambda: exports.append(True))
    panel.export_all_requested.connect(lambda: volume_exports.append(True))

    panel.association_save_button.click()
    assert associations == [("region_1", "panel_1", "bubble_1")]
    panel.bubble_polygon_edit.setPlainText("75,10; 115,10; 115,50; 75,50")
    panel.safe_polygon_edit.setPlainText("80,15; 110,15; 110,45; 80,45")
    panel.bubble_geometry_button.click()
    assert bubbles[0] == (
        "bubble_1",
        [(75, 10), (115, 10), (115, 50), (75, 50)],
        [(80, 15), (110, 15), (110, 45), (80, 45)],
        BubbleKind.SPEECH,
    )
    panel.bubble_add_button.click()
    assert len(added_bubbles) == 1
    assert added_bubbles[0][0] == bubbles[0][1]
    panel.safe_polygon_edit.setPlainText("bad input")
    panel.bubble_geometry_button.click()
    assert len(bubbles) == 1
    assert "顶点" in panel.feedback_label.text()

    panel.layout_confirm_checkbox.setChecked(True)
    panel.layout_save_button.click()
    assert len(layouts) == 1
    region_id, payload = layouts[0]
    assert region_id == "region_1"
    assert payload["clean_bbox"] == {"x1": 82, "y1": 17, "x2": 108, "y2": 42}
    assert payload["orientation"] == TextOrientation.VERTICAL
    assert payload["confirmed"] is True
    panel.layout_lines_edit.setPlainText("改过的文本")
    panel.layout_save_button.click()
    assert len(layouts) == 1
    assert "已保存译文一致" in panel.feedback_label.text()

    panel.preview_button.click()
    panel.export_button.click()
    panel.export_all_button.click()
    assert previews == [True]
    assert exports == [True]
    assert volume_exports == [True]
    panel.set_preview_paths(
        tmp_path / "original.png", tmp_path / "clean.png", tmp_path / "translated.png"
    )
    panel.preview_combo.setCurrentIndex(panel.preview_combo.findData("Translated"))
    assert panel.preview_view._has_image
    assert "Translated" in panel.preview_note_label.text()
    assert "region_1" in panel.preview_view._region_items
    panel.close()
    app.processEvents()


@pytest.mark.gui
def test_main_window_saves_reviewed_translation_from_localization_tab(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    document, _ = _fixture(tmp_path)
    window = MainWindow(initial_project=document.path)
    panel = window.localization_panel

    assert window.details_tabs.count() == 3
    assert panel.current_region_id == "region_1"
    panel.translation_text_edit.setPlainText("走吧！")
    panel.translation_confirm_button.click()

    saved = ProjectDocument.load(document.path).project.page_by_id("page_1")
    assert saved.region_by_id("region_1").translation.text == "走吧！"
    assert saved.region_by_id("region_1").translation.status is TranslationStatus.MANUAL_CONFIRMED

    window.close()
    app.processEvents()
