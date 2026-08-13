"""M2 review widgets with no detector or OCR algorithm logic."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..adapters.registry import AdapterRegistry
from ..models import OCRStatus, Page, TextRegion


class M2Panel(QWidget):
    detect_current_requested = Signal()
    detect_all_requested = Signal()
    ocr_region_requested = Signal()
    ocr_page_requested = Signal()
    ocr_all_requested = Signal()
    region_selected = Signal(str)
    text_confirmed = Signal(str, str)

    def __init__(self, registry: AdapterRegistry, parent=None):
        super().__init__(parent)
        self._page: Page | None = None
        self._regions: dict[str, TextRegion] = {}
        self._build_ui()
        self.set_adapters(registry)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        adapter_group = QGroupBox("可替换 Adapter")
        adapter_form = QFormLayout(adapter_group)
        self.detector_combo = QComboBox()
        self.ocr_combo = QComboBox()
        self.cross_check_combo = QComboBox()
        adapter_form.addRow("文字检测", self.detector_combo)
        adapter_form.addRow("日文 OCR", self.ocr_combo)
        adapter_form.addRow("交叉检查", self.cross_check_combo)

        detect_buttons = QHBoxLayout()
        self.detect_current_button = QPushButton("检测当前页")
        self.detect_all_button = QPushButton("检测全部")
        detect_buttons.addWidget(self.detect_current_button)
        detect_buttons.addWidget(self.detect_all_button)
        adapter_form.addRow(detect_buttons)

        ocr_buttons = QHBoxLayout()
        self.ocr_region_button = QPushButton("OCR 当前区域")
        self.ocr_page_button = QPushButton("OCR 当前页")
        self.ocr_all_button = QPushButton("OCR 全部")
        ocr_buttons.addWidget(self.ocr_region_button)
        ocr_buttons.addWidget(self.ocr_page_button)
        ocr_buttons.addWidget(self.ocr_all_button)
        adapter_form.addRow(ocr_buttons)

        region_group = QGroupBox("文字区域与校对")
        region_layout = QVBoxLayout(region_group)
        self.region_list = QListWidget()
        self.region_list.setMinimumHeight(150)
        region_layout.addWidget(self.region_list)

        form = QFormLayout()
        self.region_id_label = QLabel("—")
        self.region_id_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.bbox_label = QLabel("—")
        self.orientation_label = QLabel("—")
        self.ocr_status_label = QLabel("—")
        self.adapter_label = QLabel("—")
        self.region_warning_label = QLabel("—")
        self.region_warning_label.setWordWrap(True)
        self.region_warning_label.setStyleSheet("color: #c87f0a")
        form.addRow("永久 Region ID", self.region_id_label)
        form.addRow("Source bbox", self.bbox_label)
        form.addRow("方向", self.orientation_label)
        form.addRow("OCR 状态", self.ocr_status_label)
        form.addRow("OCR Adapter", self.adapter_label)
        form.addRow("提示", self.region_warning_label)
        region_layout.addLayout(form)

        self.source_text_edit = QPlainTextEdit()
        self.source_text_edit.setPlaceholderText("OCR 结果可在此人工修正；不会自动翻译。")
        self.source_text_edit.setMinimumHeight(100)
        region_layout.addWidget(self.source_text_edit)
        self.confirm_button = QPushButton("保存并人工确认日文文本")
        region_layout.addWidget(self.confirm_button)

        self.scope_note = QLabel(
            "M2 只负责文字检测与日文 OCR。OCR 结果不会被默认视为正确；"
            "橙色/红色项目需人工复核。翻译、排版和导出仍未启用。"
        )
        self.scope_note.setWordWrap(True)
        self.scope_note.setStyleSheet("padding: 8px; background: #fff4df; color: #6d4900")

        layout.addWidget(adapter_group)
        layout.addWidget(region_group, 1)
        layout.addWidget(self.scope_note)

        self.detect_current_button.clicked.connect(
            lambda _checked=False: self.detect_current_requested.emit()
        )
        self.detect_all_button.clicked.connect(
            lambda _checked=False: self.detect_all_requested.emit()
        )
        self.ocr_region_button.clicked.connect(
            lambda _checked=False: self.ocr_region_requested.emit()
        )
        self.ocr_page_button.clicked.connect(lambda _checked=False: self.ocr_page_requested.emit())
        self.ocr_all_button.clicked.connect(lambda _checked=False: self.ocr_all_requested.emit())
        self.region_list.currentItemChanged.connect(self._selection_changed)
        self.confirm_button.clicked.connect(self._confirm_text)
        self._show_region(None)

    def set_adapters(self, registry: AdapterRegistry) -> None:
        self.detector_combo.clear()
        for adapter in registry.list_detectors():
            suffix = "" if adapter.available else "（不可用）"
            self.detector_combo.addItem(f"{adapter.info.name}{suffix}", adapter.info.id)
            index = self.detector_combo.count() - 1
            self.detector_combo.setItemData(
                index,
                adapter.reason or adapter.info.description,
                Qt.ItemDataRole.ToolTipRole,
            )

        self.ocr_combo.clear()
        self.cross_check_combo.clear()
        self.cross_check_combo.addItem("不交叉检查", None)
        for adapter in registry.list_ocr():
            suffix = "" if adapter.available else "（不可用）"
            label = f"{adapter.info.name}{suffix}"
            self.ocr_combo.addItem(label, adapter.info.id)
            self.cross_check_combo.addItem(label, adapter.info.id)
            tooltip = adapter.reason or adapter.info.description
            self.ocr_combo.setItemData(
                self.ocr_combo.count() - 1, tooltip, Qt.ItemDataRole.ToolTipRole
            )
            self.cross_check_combo.setItemData(
                self.cross_check_combo.count() - 1,
                tooltip,
                Qt.ItemDataRole.ToolTipRole,
            )

    @property
    def detector_id(self) -> str:
        return str(self.detector_combo.currentData())

    @property
    def ocr_id(self) -> str:
        return str(self.ocr_combo.currentData())

    @property
    def cross_check_id(self) -> str | None:
        value = self.cross_check_combo.currentData()
        return None if value is None else str(value)

    @property
    def current_region_id(self) -> str | None:
        item = self.region_list.currentItem()
        return None if item is None else str(item.data(Qt.ItemDataRole.UserRole))

    def set_page(
        self,
        page: Page | None,
        *,
        detector_id: str | None = None,
        ocr_id: str | None = None,
        cross_check_id: str | None = None,
    ) -> None:
        previous = self.current_region_id
        self._page = page
        self._regions = {} if page is None else {region.id: region for region in page.regions}
        self.region_list.blockSignals(True)
        self.region_list.clear()
        if page is not None:
            for index, region in enumerate(page.regions, start=1):
                state = region.ocr_status.value
                inactive = " [归档]" if not region.active else ""
                preview = region.source_text.replace("\n", " ")[:24]
                item = QListWidgetItem(f"{index:03d}  {state}{inactive}  {preview or '—'}")
                item.setData(Qt.ItemDataRole.UserRole, region.id)
                if not region.active:
                    item.setForeground(QBrush(QColor("#888888")))
                elif region.ocr_status in {OCRStatus.REVIEW_REQUIRED, OCRStatus.WARNING}:
                    item.setForeground(QBrush(QColor("#c76b00")))
                elif region.ocr_status is OCRStatus.FAILED:
                    item.setForeground(QBrush(QColor("#c9302c")))
                self.region_list.addItem(item)
        self.region_list.blockSignals(False)

        target = 0 if self.region_list.count() else -1
        if previous:
            for row in range(self.region_list.count()):
                if self.region_list.item(row).data(Qt.ItemDataRole.UserRole) == previous:
                    target = row
                    break
        if target >= 0:
            self.region_list.setCurrentRow(target)
        else:
            self._show_region(None)

        if page is not None:
            self._select_combo(
                self.detector_combo,
                detector_id or (page.detection_run.adapter_id if page.detection_run else None),
            )
            self._select_combo(
                self.ocr_combo,
                ocr_id or (page.ocr_run.adapter_id if page.ocr_run else None),
            )
            if cross_check_id is None:
                self.cross_check_combo.setCurrentIndex(0)
            else:
                self._select_combo(self.cross_check_combo, cross_check_id)

    @staticmethod
    def _select_combo(combo: QComboBox, adapter_id: str | None) -> None:
        if adapter_id is None:
            return
        index = combo.findData(adapter_id)
        if index >= 0:
            combo.setCurrentIndex(index)

    def select_region(self, region_id: str) -> None:
        for row in range(self.region_list.count()):
            item = self.region_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == region_id:
                self.region_list.setCurrentRow(row)
                return

    def _selection_changed(self, current: QListWidgetItem | None, _previous) -> None:
        region_id = None if current is None else str(current.data(Qt.ItemDataRole.UserRole))
        region = None if region_id is None else self._regions.get(region_id)
        self._show_region(region)
        if region_id is not None:
            self.region_selected.emit(region_id)

    def _show_region(self, region: TextRegion | None) -> None:
        enabled = region is not None and region.active
        self.source_text_edit.setEnabled(enabled)
        self.confirm_button.setEnabled(enabled)
        self.ocr_region_button.setEnabled(enabled)
        if region is None:
            self.region_id_label.setText("—")
            self.bbox_label.setText("—")
            self.orientation_label.setText("—")
            self.ocr_status_label.setText("—")
            self.adapter_label.setText("—")
            self.region_warning_label.setText("—")
            self.source_text_edit.setPlainText("")
            return
        bbox = region.source_bbox
        self.region_id_label.setText(region.id)
        self.bbox_label.setText(f"{bbox.x1}, {bbox.y1}, {bbox.x2}, {bbox.y2}")
        self.orientation_label.setText(
            f"{region.orientation.value} ({region.orientation_confidence:.0%})"
        )
        self.ocr_status_label.setText(region.ocr_status.value)
        self.adapter_label.setText(region.ocr_adapter_id or "尚未运行")
        self.region_warning_label.setText("\n".join(region.warnings) or "无")
        self.source_text_edit.setPlainText(region.source_text)

    def _confirm_text(self) -> None:
        region_id = self.current_region_id
        if region_id is not None:
            self.text_confirmed.emit(region_id, self.source_text_edit.toPlainText())
