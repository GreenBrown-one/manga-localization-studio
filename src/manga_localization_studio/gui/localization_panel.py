"""Review and correction controls for structure, translation and typesetting.

This widget never calls a translation provider or writes project files.  It
emits explicit edit requests for the main window to validate and persist, and
keeps the image preview visibly separate from the Original and Clean inputs.
"""

from __future__ import annotations

from pathlib import Path

from PIL import ImageColor, ImageFont
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    Bubble,
    BubbleKind,
    Page,
    ProcessingStatus,
    TextOrientation,
    TextRegion,
    TranslationStatus,
)
from ..persistence import ProjectDocument
from .image_view import ImageView

_TRANSLATION_REVIEW = {
    TranslationStatus.PENDING,
    TranslationStatus.WARNING,
    TranslationStatus.REVIEW_REQUIRED,
    TranslationStatus.FAILED,
}
_LAYOUT_READY = {ProcessingStatus.SUCCESS, ProcessingStatus.MANUAL_CONFIRMED}


class LocalizationPanel(QWidget):
    """M3–M8 user edits and previews, driven by a ``ProjectDocument`` snapshot.

    The parent handles each signal, then calls ``set_page`` to show the saved
    result.  Geometry signals carry typed values in Clean image coordinates.
    """

    region_selected = Signal(str)
    analyze_requested = Signal()
    translate_page_requested = Signal()
    translate_region_requested = Signal(str)
    validate_requested = Signal()
    layout_requested = Signal()
    preview_requested = Signal()
    export_requested = Signal()
    export_all_requested = Signal()
    source_text_saved = Signal(str, str)
    translation_saved = Signal(str, str, bool)
    reading_order_requested = Signal(list)
    association_requested = Signal(str, object, object)
    bubble_geometry_requested = Signal(str, object, object, object)
    bubble_add_requested = Signal(object, object, object)
    layout_saved = Signal(str, object)
    glossary_saved = Signal(str, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._document: ProjectDocument | None = None
        self._page: Page | None = None
        self._regions: dict[str, TextRegion] = {}
        self._bubbles: dict[str, Bubble] = {}
        self._preview_paths: dict[str, Path | None] = {
            "Original": None,
            "Clean": None,
            "Translated": None,
        }
        self._build_ui()
        self.set_page(None)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setSpacing(10)

        workflow_group = QGroupBox("M3–M8 页面流程")
        workflow_layout = QVBoxLayout(workflow_group)
        self.page_summary_label = QLabel("尚未选择页面")
        self.page_summary_label.setWordWrap(True)
        self.page_warning_label = QLabel("")
        self.page_warning_label.setWordWrap(True)
        self.page_warning_label.setStyleSheet("color: #a45b00")
        workflow_layout.addWidget(self.page_summary_label)
        workflow_layout.addWidget(self.page_warning_label)
        workflow_buttons = QGridLayout()
        self.analyze_button = QPushButton("分析分格与气泡")
        self.translate_page_button = QPushButton("本地翻译当前页")
        self.validate_button = QPushButton("检查译文")
        self.layout_button = QPushButton("自动排版当前页")
        self.preview_button = QPushButton("生成预览")
        self.export_button = QPushButton("导出当前页")
        self.export_all_button = QPushButton("导出全部页面")
        for index, button in enumerate(
            (
                self.analyze_button,
                self.translate_page_button,
                self.validate_button,
                self.layout_button,
                self.preview_button,
                self.export_button,
                self.export_all_button,
            )
        ):
            workflow_buttons.addWidget(button, index // 2, index % 2)
        workflow_layout.addLayout(workflow_buttons)
        layout.addWidget(workflow_group)

        preview_group = QGroupBox("页面预览")
        preview_layout = QVBoxLayout(preview_group)
        self.preview_combo = QComboBox()
        for mode in ("Original", "Clean", "Translated"):
            self.preview_combo.addItem(mode, mode)
        self.preview_view = ImageView()
        self.preview_view.setMinimumHeight(260)
        self.preview_note_label = QLabel("选择页面后可查看 Original 和 Clean；生成预览后可查看译文图。")
        self.preview_note_label.setWordWrap(True)
        preview_layout.addWidget(self.preview_combo)
        preview_layout.addWidget(self.preview_view)
        preview_layout.addWidget(self.preview_note_label)
        layout.addWidget(preview_group)

        region_group = QGroupBox("文字区域与译文复核")
        region_layout = QVBoxLayout(region_group)
        self.region_list = QListWidget()
        self.region_list.setMinimumHeight(130)
        self.region_id_label = QLabel("—")
        self.region_id_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.region_id_label.setWordWrap(True)
        self.region_status_label = QLabel("—")
        self.region_status_label.setWordWrap(True)
        self.region_warning_label = QLabel("—")
        self.region_warning_label.setWordWrap(True)
        self.region_warning_label.setStyleSheet("color: #a45b00")
        region_form = QFormLayout()
        region_form.addRow("Region ID", self.region_id_label)
        region_form.addRow("复核状态", self.region_status_label)
        region_form.addRow("提示", self.region_warning_label)
        self.source_text_edit = QPlainTextEdit()
        self.source_text_edit.setPlaceholderText("日文 OCR 原文，可人工校对")
        self.source_text_edit.setMinimumHeight(70)
        self.source_confirm_button = QPushButton("保存并确认日文原文")
        self.translation_text_edit = QPlainTextEdit()
        self.translation_text_edit.setPlaceholderText("输入或修改简体中文译文")
        self.translation_text_edit.setMinimumHeight(85)
        translation_buttons = QHBoxLayout()
        self.translate_region_button = QPushButton("本地翻译此区域")
        self.translation_draft_button = QPushButton("保存草稿")
        self.translation_confirm_button = QPushButton("人工确认译文")
        translation_buttons.addWidget(self.translate_region_button)
        translation_buttons.addWidget(self.translation_draft_button)
        translation_buttons.addWidget(self.translation_confirm_button)
        region_layout.addWidget(self.region_list)
        region_layout.addLayout(region_form)
        region_layout.addWidget(QLabel("日文原文"))
        region_layout.addWidget(self.source_text_edit)
        region_layout.addWidget(self.source_confirm_button)
        region_layout.addWidget(QLabel("中文译文"))
        region_layout.addWidget(self.translation_text_edit)
        region_layout.addLayout(translation_buttons)
        layout.addWidget(region_group)

        structure_group = QGroupBox("阅读顺序与气泡关联")
        structure_layout = QVBoxLayout(structure_group)
        self.order_list = QListWidget()
        self.order_list.setMinimumHeight(110)
        order_buttons = QHBoxLayout()
        self.order_up_button = QPushButton("上移")
        self.order_down_button = QPushButton("下移")
        self.order_save_button = QPushButton("保存顺序")
        order_buttons.addWidget(self.order_up_button)
        order_buttons.addWidget(self.order_down_button)
        order_buttons.addWidget(self.order_save_button)
        structure_layout.addWidget(QLabel("从上到下为阅读顺序；可选择区域后调整。"))
        structure_layout.addWidget(self.order_list)
        structure_layout.addLayout(order_buttons)
        association_form = QFormLayout()
        self.panel_combo = QComboBox()
        self.bubble_combo = QComboBox()
        self.association_save_button = QPushButton("保存区域关联")
        association_form.addRow("所属分格", self.panel_combo)
        association_form.addRow("所属气泡", self.bubble_combo)
        association_form.addRow(self.association_save_button)
        structure_layout.addLayout(association_form)
        self.bubble_polygon_edit = QPlainTextEdit()
        self.bubble_polygon_edit.setPlaceholderText("气泡顶点：x,y; x,y; x,y …")
        self.bubble_polygon_edit.setMaximumHeight(60)
        self.safe_polygon_edit = QPlainTextEdit()
        self.safe_polygon_edit.setPlaceholderText("安全排版范围顶点：x,y; x,y; x,y …")
        self.safe_polygon_edit.setMaximumHeight(60)
        self.bubble_kind_combo = QComboBox()
        for kind, label in (
            (BubbleKind.SPEECH, "对白"),
            (BubbleKind.NARRATION, "旁白"),
            (BubbleKind.SFX, "拟声"),
            (BubbleKind.UNKNOWN, "未知"),
        ):
            self.bubble_kind_combo.addItem(label, kind)
        self.bubble_geometry_button = QPushButton("保存气泡边界与安全范围")
        self.bubble_add_button = QPushButton("按坐标新增气泡")
        structure_layout.addWidget(QLabel("当前气泡边界（Clean 坐标）"))
        structure_layout.addWidget(self.bubble_polygon_edit)
        structure_layout.addWidget(QLabel("安全排版范围（Clean 坐标）"))
        structure_layout.addWidget(self.safe_polygon_edit)
        structure_layout.addWidget(self.bubble_kind_combo)
        structure_layout.addWidget(self.bubble_geometry_button)
        structure_layout.addWidget(self.bubble_add_button)
        layout.addWidget(structure_group)

        glossary_group = QGroupBox("术语表")
        glossary_layout = QVBoxLayout(glossary_group)
        self.glossary_list = QListWidget()
        self.glossary_list.setMaximumHeight(90)
        self.glossary_source_edit = QLineEdit()
        self.glossary_source_edit.setPlaceholderText("日文术语")
        self.glossary_target_edit = QLineEdit()
        self.glossary_target_edit.setPlaceholderText("固定中文译名")
        self.glossary_save_button = QPushButton("保存术语")
        glossary_layout.addWidget(self.glossary_list)
        glossary_layout.addWidget(self.glossary_source_edit)
        glossary_layout.addWidget(self.glossary_target_edit)
        glossary_layout.addWidget(self.glossary_save_button)
        layout.addWidget(glossary_group)

        layout_group = QGroupBox("当前区域排版（Clean 坐标）")
        layout_form = QFormLayout(layout_group)
        self.layout_status_label = QLabel("—")
        self.layout_status_label.setWordWrap(True)
        self.layout_lines_edit = QPlainTextEdit()
        self.layout_lines_edit.setPlaceholderText("每行一行；竖排时每行为一列，从右向左")
        self.layout_lines_edit.setMinimumHeight(65)
        self.orientation_combo = QComboBox()
        self.orientation_combo.addItem("横排", TextOrientation.HORIZONTAL)
        self.orientation_combo.addItem("竖排", TextOrientation.VERTICAL)
        bbox_row = QGridLayout()
        self.bbox_spins: dict[str, QSpinBox] = {}
        for index, label in enumerate(("x1", "y1", "x2", "y2")):
            spin = QSpinBox()
            spin.setRange(0, 100000)
            spin.setPrefix(f"{label}: ")
            spin.setToolTip(f"Clean 图像中的 {label} 坐标")
            self.bbox_spins[label] = spin
            bbox_row.addWidget(spin, index // 2, index % 2)
        self.font_path_edit = QLineEdit()
        self.font_path_edit.setPlaceholderText("本机中文字库路径")
        self.font_browse_button = QPushButton("选择字体…")
        font_row = QHBoxLayout()
        font_row.addWidget(self.font_path_edit, 1)
        font_row.addWidget(self.font_browse_button)
        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(1, 300)
        self.font_size_spin.setValue(24)
        self.line_spacing_spin = QDoubleSpinBox()
        self.line_spacing_spin.setRange(0.5, 4.0)
        self.line_spacing_spin.setSingleStep(0.05)
        self.line_spacing_spin.setValue(1.12)
        self.rotation_spin = QDoubleSpinBox()
        self.rotation_spin.setRange(-180.0, 180.0)
        self.rotation_spin.setSuffix("°")
        self.fill_edit = QLineEdit("#000000")
        self.stroke_fill_edit = QLineEdit("#ffffff")
        self.stroke_width_spin = QSpinBox()
        self.stroke_width_spin.setRange(0, 30)
        self.layout_confirm_checkbox = QCheckBox("我已检查位置、字形和溢出，人工确认此排版")
        self.layout_save_button = QPushButton("保存当前区域排版")
        layout_form.addRow("状态", self.layout_status_label)
        layout_form.addRow("行／列", self.layout_lines_edit)
        layout_form.addRow("方向", self.orientation_combo)
        layout_form.addRow("位置", bbox_row)
        layout_form.addRow("字体", font_row)
        layout_form.addRow("字号", self.font_size_spin)
        layout_form.addRow("行距", self.line_spacing_spin)
        layout_form.addRow("顺时针旋转", self.rotation_spin)
        layout_form.addRow("文字颜色", self.fill_edit)
        layout_form.addRow("描边颜色", self.stroke_fill_edit)
        layout_form.addRow("描边宽度", self.stroke_width_spin)
        layout_form.addRow(self.layout_confirm_checkbox)
        layout_form.addRow(self.layout_save_button)
        layout.addWidget(layout_group)

        self.feedback_label = QLabel("")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setStyleSheet("color: #b42318")
        layout.addWidget(self.feedback_label)
        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        self.analyze_button.clicked.connect(lambda: self.analyze_requested.emit())
        self.translate_page_button.clicked.connect(lambda: self.translate_page_requested.emit())
        self.validate_button.clicked.connect(lambda: self.validate_requested.emit())
        self.layout_button.clicked.connect(lambda: self.layout_requested.emit())
        self.preview_button.clicked.connect(lambda: self.preview_requested.emit())
        self.export_button.clicked.connect(lambda: self.export_requested.emit())
        self.export_all_button.clicked.connect(lambda: self.export_all_requested.emit())
        self.region_list.currentItemChanged.connect(self._selection_changed)
        self.order_list.currentItemChanged.connect(self._order_selection_changed)
        self.preview_combo.currentIndexChanged.connect(self._refresh_preview)
        self.preview_view.region_selected.connect(self.select_region)
        self.source_confirm_button.clicked.connect(self._save_source)
        self.translate_region_button.clicked.connect(self._translate_region)
        self.translation_draft_button.clicked.connect(lambda: self._save_translation(False))
        self.translation_confirm_button.clicked.connect(lambda: self._save_translation(True))
        self.order_up_button.clicked.connect(lambda: self._move_order(-1))
        self.order_down_button.clicked.connect(lambda: self._move_order(1))
        self.order_save_button.clicked.connect(self._save_order)
        self.bubble_combo.currentIndexChanged.connect(self._show_bubble)
        self.association_save_button.clicked.connect(self._save_association)
        self.bubble_geometry_button.clicked.connect(self._save_bubble_geometry)
        self.bubble_add_button.clicked.connect(self._add_bubble)
        self.glossary_list.currentItemChanged.connect(self._glossary_selected)
        self.glossary_save_button.clicked.connect(self._save_glossary)
        self.font_browse_button.clicked.connect(self._browse_font)
        self.layout_save_button.clicked.connect(self._save_layout)

    @property
    def current_region_id(self) -> str | None:
        item = self.region_list.currentItem()
        return None if item is None else str(item.data(Qt.ItemDataRole.UserRole))

    def set_document(self, document: ProjectDocument | None) -> None:
        self._document = document
        self.glossary_list.clear()
        if document is not None:
            for japanese, chinese in sorted(document.project.glossary.items()):
                item = QListWidgetItem(f"{japanese} → {chinese}")
                item.setData(Qt.ItemDataRole.UserRole, japanese)
                self.glossary_list.addItem(item)
        self.set_page(None)

    def set_page(self, page: Page | None) -> None:
        previous_page_id = self._page.id if self._page is not None else None
        previous_region_id = (
            self.current_region_id if page is not None and page.id == previous_page_id else None
        )
        self._page = page
        self._regions = {} if page is None else {region.id: region for region in page.active_regions()}
        self._bubbles = {} if page is None else {bubble.id: bubble for bubble in page.bubbles}
        self.feedback_label.setText("")
        self.region_list.blockSignals(True)
        self.region_list.clear()
        self.order_list.blockSignals(True)
        self.order_list.clear()
        self.panel_combo.clear()
        self.bubble_combo.clear()
        self.panel_combo.addItem("无分格", None)
        self.bubble_combo.addItem("无气泡", None)
        if page is not None:
            for panel in page.panels:
                self.panel_combo.addItem(f"{panel.id} · {panel.status.value}", panel.id)
            for bubble in page.bubbles:
                self.bubble_combo.addItem(f"{bubble.id} · {bubble.kind.value}", bubble.id)
            for index, region in enumerate(page.active_regions(), start=1):
                status = region.translation.status.value if region.translation else "未翻译"
                preview = region.source_text.replace("\n", " ")[:20] or "无日文"
                item = QListWidgetItem(f"{index:03d}  {status}  {preview}")
                item.setData(Qt.ItemDataRole.UserRole, region.id)
                if region.translation is None or region.translation.status in _TRANSLATION_REVIEW:
                    item.setForeground(QBrush(QColor("#b46300")))
                self.region_list.addItem(item)
            ordered = [region_id for region_id in page.reading_order if region_id in self._regions]
            ordered.extend(region_id for region_id in self._regions if region_id not in ordered)
            for index, region_id in enumerate(ordered, start=1):
                region = self._regions[region_id]
                preview = region.source_text.replace("\n", " ")[:16] or region_id
                item = QListWidgetItem(f"{index:02d}  {preview}")
                item.setData(Qt.ItemDataRole.UserRole, region_id)
                self.order_list.addItem(item)
        self.region_list.blockSignals(False)
        self.order_list.blockSignals(False)

        self._refresh_page_summary()
        self._set_page_enabled(page is not None)
        if page is None:
            self._show_region(None)
        elif previous_region_id in self._regions:
            self.select_region(previous_region_id)
        elif self.region_list.count():
            self.region_list.setCurrentRow(0)
        else:
            self._show_region(None)

        original = self._document.resolve_path(page.source_path) if self._document and page else None
        clean = self._document.resolve_path(page.clean_path) if self._document and page else None
        # Any edit may make a previously rendered PNG stale.  A completed
        # preview is supplied explicitly through set_preview_paths again.
        self.set_preview_paths(original, clean, None)

    def set_preview_paths(
        self,
        original: Path | str | None,
        clean: Path | str | None,
        translated: Path | str | None,
    ) -> None:
        self._preview_paths = {
            "Original": Path(original) if original else None,
            "Clean": Path(clean) if clean else None,
            "Translated": Path(translated) if translated else None,
        }
        self._refresh_preview()

    def select_region(self, region_id: str) -> None:
        for index in range(self.region_list.count()):
            if self.region_list.item(index).data(Qt.ItemDataRole.UserRole) == region_id:
                if self.region_list.currentRow() != index:
                    self.region_list.setCurrentRow(index)
                else:
                    self.preview_view.select_region(region_id)
                return

    def _refresh_page_summary(self) -> None:
        page = self._page
        if page is None:
            self.page_summary_label.setText("尚未选择页面")
            self.page_warning_label.setText("")
            return
        regions = page.active_regions()
        translated = sum(region.translation is not None and bool(region.translation.text.strip()) for region in regions)
        translation_review = sum(
            region.translation is None or region.translation.status in _TRANSLATION_REVIEW
            for region in regions
        )
        layout_ready = sum(region.layout is not None and region.layout.status in _LAYOUT_READY for region in regions)
        self.page_summary_label.setText(
            f"{len(page.panels)} 分格 · {len(page.bubbles)} 气泡 · {len(regions)} 文字区域\n"
            f"已有译文 {translated}/{len(regions)}，待译文复核 {translation_review}；"
            f"排版就绪 {layout_ready}/{len(regions)}"
        )
        warnings = [warning for warning in page.warnings if warning.startswith("Structure:")]
        self.page_warning_label.setText("\n".join(warnings[:3]))

    def _set_page_enabled(self, enabled: bool) -> None:
        for button in (
            self.analyze_button,
            self.translate_page_button,
            self.validate_button,
            self.layout_button,
            self.preview_button,
            self.export_button,
            self.export_all_button,
            self.order_up_button,
            self.order_down_button,
            self.order_save_button,
            self.bubble_add_button,
        ):
            button.setEnabled(enabled)
        self.glossary_save_button.setEnabled(self._document is not None)

    def _selection_changed(self, current: QListWidgetItem | None, _previous) -> None:
        region_id = None if current is None else str(current.data(Qt.ItemDataRole.UserRole))
        region = self._regions.get(region_id) if region_id else None
        self._show_region(region)
        if region is None:
            return
        self.order_list.blockSignals(True)
        for index in range(self.order_list.count()):
            if self.order_list.item(index).data(Qt.ItemDataRole.UserRole) == region_id:
                self.order_list.setCurrentRow(index)
                break
        self.order_list.blockSignals(False)
        self.preview_view.select_region(region_id)
        self.region_selected.emit(region_id)

    def _order_selection_changed(self, current: QListWidgetItem | None, _previous) -> None:
        if current is not None:
            self.select_region(str(current.data(Qt.ItemDataRole.UserRole)))

    def _show_region(self, region: TextRegion | None) -> None:
        enabled = region is not None
        for widget in (
            self.source_text_edit,
            self.source_confirm_button,
            self.translation_text_edit,
            self.translate_region_button,
            self.translation_draft_button,
            self.translation_confirm_button,
            self.panel_combo,
            self.bubble_combo,
            self.association_save_button,
            self.layout_lines_edit,
            self.orientation_combo,
            self.font_path_edit,
            self.font_browse_button,
            self.font_size_spin,
            self.line_spacing_spin,
            self.rotation_spin,
            self.fill_edit,
            self.stroke_fill_edit,
            self.stroke_width_spin,
            self.layout_confirm_checkbox,
            self.layout_save_button,
            *self.bbox_spins.values(),
        ):
            widget.setEnabled(enabled)
        self.region_id_label.setText(region.id if region else "—")
        if region is None:
            self.region_status_label.setText("—")
            self.region_warning_label.setText("—")
            self.source_text_edit.setPlainText("")
            self.translation_text_edit.setPlainText("")
            self.layout_status_label.setText("—")
            self.layout_lines_edit.setPlainText("")
            self.panel_combo.setCurrentIndex(0)
            self.bubble_combo.setCurrentIndex(0)
            self._show_bubble()
            return

        translation = region.translation
        self.source_text_edit.setPlainText(region.source_text)
        self.translation_text_edit.setPlainText(translation.text if translation else "")
        translation_state = translation.status.value if translation else "未翻译"
        layout_state = region.layout.status.value if region.layout else "未排版"
        self.region_status_label.setText(
            f"OCR {region.ocr_status.value} / 译文 {translation_state} / 排版 {layout_state}"
        )
        warnings = list(region.warnings)
        if translation:
            warnings.extend(translation.warnings)
            if translation.source_text_snapshot != region.source_text:
                warnings.append("日文原文已改变，译文需重新复核")
        if region.layout and region.layout.warning:
            warnings.append(region.layout.warning)
        self.region_warning_label.setText("\n".join(warnings) or "无")
        panel_index = self.panel_combo.findData(region.panel_id)
        self.panel_combo.setCurrentIndex(max(0, panel_index))
        bubble_index = self.bubble_combo.findData(region.bubble_id)
        self.bubble_combo.setCurrentIndex(max(0, bubble_index))
        self._show_bubble()

        placement = region.layout
        default_box = placement.clean_bbox if placement else region.clean_bbox
        limits = self._page.clean_size if self._page else None
        for name, spin in self.bbox_spins.items():
            spin.setMaximum((limits.width if name.startswith("x") else limits.height) if limits else 100000)
            spin.setValue(getattr(default_box, name) if default_box else 0)
        orientation = placement.orientation if placement else region.orientation
        if orientation is TextOrientation.UNKNOWN:
            orientation = TextOrientation.HORIZONTAL
        self.orientation_combo.setCurrentIndex(max(0, self.orientation_combo.findData(orientation)))
        self.layout_lines_edit.setPlainText(
            "\n".join(placement.lines) if placement else (translation.text if translation else "")
        )
        self.font_path_edit.setText(placement.font_path if placement else "")
        self.font_size_spin.setValue(placement.font_size if placement else 24)
        self.line_spacing_spin.setValue(placement.line_spacing if placement else 1.12)
        self.rotation_spin.setValue(placement.rotation_degrees if placement else 0.0)
        self.fill_edit.setText(placement.fill if placement else "#000000")
        self.stroke_fill_edit.setText(placement.stroke_fill if placement else "#ffffff")
        self.stroke_width_spin.setValue(placement.stroke_width if placement else 0)
        self.layout_confirm_checkbox.setChecked(
            bool(placement and placement.status is ProcessingStatus.MANUAL_CONFIRMED)
        )
        self.layout_status_label.setText(
            f"{placement.status.value} · {placement.warning or '无溢出提示'}" if placement else "未排版"
        )

    def _show_bubble(self, _index: int = -1) -> None:
        bubble_id = self.bubble_combo.currentData()
        bubble = self._bubbles.get(bubble_id) if bubble_id else None
        self.bubble_polygon_edit.setEnabled(self._page is not None)
        self.safe_polygon_edit.setEnabled(self._page is not None)
        self.bubble_kind_combo.setEnabled(self._page is not None)
        self.bubble_geometry_button.setEnabled(bubble is not None)
        self.bubble_polygon_edit.setPlainText(self._format_polygon(bubble.polygon) if bubble else "")
        self.safe_polygon_edit.setPlainText(self._format_polygon(bubble.safe_polygon) if bubble else "")
        if bubble is not None:
            index = self.bubble_kind_combo.findData(bubble.kind)
            self.bubble_kind_combo.setCurrentIndex(max(0, index))
            panel_index = self.panel_combo.findData(bubble.panel_id)
            self.panel_combo.setCurrentIndex(max(0, panel_index))

    @staticmethod
    def _format_polygon(points: list[tuple[int, int]]) -> str:
        return "; ".join(f"{x},{y}" for x, y in points)

    @staticmethod
    def _parse_polygon(value: str) -> list[tuple[int, int]]:
        points = []
        for part in value.replace("\n", ";").split(";"):
            part = part.strip()
            if not part:
                continue
            pieces = part.split(",")
            if len(pieces) != 2:
                raise ValueError("每个顶点须写成 x,y，并用分号分隔")
            try:
                x, y = (int(piece.strip()) for piece in pieces)
            except ValueError as exc:
                raise ValueError("顶点坐标须为整数") from exc
            if x < 0 or y < 0:
                raise ValueError("顶点坐标不能为负数")
            points.append((x, y))
        if len(points) < 3:
            raise ValueError("气泡和安全范围各至少需要三个顶点")
        return points

    def _refresh_preview(self, _index: int = -1) -> None:
        mode = str(self.preview_combo.currentData())
        path = self._preview_paths.get(mode)
        loaded = self.preview_view.set_image(path)
        if loaded and self._page is not None:
            self.preview_view.set_regions(
                self._page.active_regions(),
                selected_id=self.current_region_id,
                coordinates="source" if mode == "Original" else "clean",
            )
            self.preview_note_label.setText(f"{mode}：{path}")
        elif mode == "Translated":
            self.preview_note_label.setText("译文预览尚未生成；先检查译文并规划排版，再点击“生成预览”。")
        elif path is None:
            self.preview_note_label.setText(f"{mode} 图片尚未指定。")
        else:
            self.preview_note_label.setText(f"无法打开 {mode} 图片：{path}")

    def _save_source(self) -> None:
        region_id = self.current_region_id
        text = self.source_text_edit.toPlainText().strip()
        if not region_id or not text:
            self.feedback_label.setText("先选择区域并填写日文原文。")
            return
        self.feedback_label.setText("")
        self.source_text_saved.emit(region_id, text)

    def _translate_region(self) -> None:
        if self.current_region_id:
            self.translate_region_requested.emit(self.current_region_id)

    def _save_translation(self, confirmed: bool) -> None:
        region_id = self.current_region_id
        text = self.translation_text_edit.toPlainText().strip()
        if not region_id or not text:
            self.feedback_label.setText("先选择区域并填写中文译文。")
            return
        self.feedback_label.setText("")
        self.translation_saved.emit(region_id, text, confirmed)

    def _move_order(self, direction: int) -> None:
        row = self.order_list.currentRow()
        destination = row + direction
        if row < 0 or destination < 0 or destination >= self.order_list.count():
            return
        self.order_list.blockSignals(True)
        item = self.order_list.takeItem(row)
        self.order_list.insertItem(destination, item)
        self.order_list.setCurrentRow(destination)
        for index in range(self.order_list.count()):
            existing = self.order_list.item(index)
            existing.setText(f"{index + 1:02d}  {existing.text().split('  ', 1)[-1]}")
        self.order_list.blockSignals(False)

    def _save_order(self) -> None:
        if self._page is None:
            return
        ids = [
            str(self.order_list.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(self.order_list.count())
        ]
        if len(ids) != len(self._regions) or set(ids) != set(self._regions):
            self.feedback_label.setText("阅读顺序必须包含每个活动区域一次。")
            return
        self.feedback_label.setText("")
        self.reading_order_requested.emit(ids)

    def _save_association(self) -> None:
        region_id = self.current_region_id
        if region_id is None:
            return
        panel_id = self.panel_combo.currentData()
        bubble_id = self.bubble_combo.currentData()
        bubble = self._bubbles.get(bubble_id) if bubble_id else None
        if bubble is not None and bubble.panel_id != panel_id:
            self.feedback_label.setText("区域分格须与所选气泡的分格一致。")
            return
        self.feedback_label.setText("")
        self.association_requested.emit(region_id, panel_id, bubble_id)

    def _save_bubble_geometry(self) -> None:
        bubble_id = self.bubble_combo.currentData()
        if bubble_id is None:
            return
        geometry = self._validated_bubble_geometry()
        if geometry is None:
            return
        polygon, safe = geometry
        self.bubble_geometry_requested.emit(
            str(bubble_id), polygon, safe, self.bubble_kind_combo.currentData()
        )

    def _add_bubble(self) -> None:
        if self._page is None:
            return
        geometry = self._validated_bubble_geometry()
        if geometry is None:
            return
        polygon, safe = geometry
        self.bubble_add_requested.emit(polygon, safe, self.bubble_kind_combo.currentData())

    def _validated_bubble_geometry(
        self,
    ) -> tuple[list[tuple[int, int]], list[tuple[int, int]]] | None:
        try:
            polygon = self._parse_polygon(self.bubble_polygon_edit.toPlainText())
            safe = self._parse_polygon(self.safe_polygon_edit.toPlainText())
            if self._page is not None and self._page.clean_size is not None:
                width, height = self._page.clean_size.width, self._page.clean_size.height
                if any(x >= width or y >= height for x, y in [*polygon, *safe]):
                    raise ValueError("气泡顶点超出 Clean 图像边界")
        except ValueError as exc:
            self.feedback_label.setText(str(exc))
            return None
        self.feedback_label.setText("")
        return polygon, safe

    def _glossary_selected(self, current: QListWidgetItem | None, _previous) -> None:
        if current is None or self._document is None:
            return
        japanese = str(current.data(Qt.ItemDataRole.UserRole))
        self.glossary_source_edit.setText(japanese)
        self.glossary_target_edit.setText(self._document.project.glossary.get(japanese, ""))

    def _save_glossary(self) -> None:
        japanese = self.glossary_source_edit.text().strip()
        chinese = self.glossary_target_edit.text().strip()
        if not japanese or not chinese:
            self.feedback_label.setText("术语及固定译名均不能为空。")
            return
        self.feedback_label.setText("")
        self.glossary_saved.emit(japanese, chinese)

    def _browse_font(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本机中文字库", "", "字体文件 (*.ttf *.ttc *.otf);;所有文件 (*)"
        )
        if path:
            self.font_path_edit.setText(path)

    def _save_layout(self) -> None:
        region_id = self.current_region_id
        region = self._regions.get(region_id) if region_id else None
        if region is None:
            return
        translation = region.translation
        if translation is None or not translation.text.strip():
            self.feedback_label.setText("请先填写并保存中文译文。")
            return
        lines = self.layout_lines_edit.toPlainText().split("\n")
        planned = "".join(character for line in lines for character in line if not character.isspace())
        translated = "".join(character for character in translation.text if not character.isspace())
        if planned != translated:
            self.feedback_label.setText("排版行／列的文字必须与已保存译文一致；先保存译文或重新分行。")
            return
        values = {name: spin.value() for name, spin in self.bbox_spins.items()}
        if values["x2"] <= values["x1"] or values["y2"] <= values["y1"]:
            self.feedback_label.setText("排版位置须是有面积的矩形。")
            return
        if self._page is not None and self._page.clean_size is not None:
            if values["x2"] > self._page.clean_size.width or values["y2"] > self._page.clean_size.height:
                self.feedback_label.setText("排版位置超出 Clean 图像边界。")
                return
        font_path = self.font_path_edit.text().strip()
        if not font_path:
            self.feedback_label.setText("请选择本机字体或先运行自动排版。")
            return
        try:
            ImageFont.truetype(font_path, self.font_size_spin.value())
        except OSError:
            self.feedback_label.setText("无法加载所选字体，请选择可用的本机字体文件。")
            return
        for color in (self.fill_edit.text().strip(), self.stroke_fill_edit.text().strip()):
            try:
                ImageColor.getrgb(color)
            except ValueError:
                self.feedback_label.setText(f"无效的文字／描边颜色：{color!r}")
                return
        payload = {
            "clean_bbox": values,
            "lines": lines,
            "orientation": self.orientation_combo.currentData(),
            "font_path": font_path,
            "font_size": self.font_size_spin.value(),
            "line_spacing": self.line_spacing_spin.value(),
            "rotation_degrees": self.rotation_spin.value(),
            "fill": self.fill_edit.text().strip(),
            "stroke_fill": self.stroke_fill_edit.text().strip(),
            "stroke_width": self.stroke_width_spin.value(),
            "confirmed": self.layout_confirm_checkbox.isChecked(),
        }
        self.feedback_label.setText("")
        self.layout_saved.emit(region_id, payload)
