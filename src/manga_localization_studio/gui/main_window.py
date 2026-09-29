from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from PIL import ImageColor, ImageFont
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QFont, QFontDatabase, QKeySequence, QUndoStack
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..adapters import default_registry
from ..adapters.translators.local_openai import completion_url
from ..errors import MangaLocalizationError
from ..imaging import list_images
from ..invalidation import invalidate_translation
from ..models import APP_VERSION, BoundingBox, LayoutRecord, ProcessingStatus, TranslationStatus
from ..persistence import ProjectDocument
from ..structure import add_bubble, assign_region, set_bubble_polygon, set_reading_order
from ..workflow import ProjectWorkflow
from .commands import EditRegionTextCommand, ManualPairCommand
from .image_view import ImageView
from .localization_panel import LocalizationPanel
from .m2_panel import M2Panel
from .tasks import ProgressCallback, TaskRunner, TaskWork

LOGGER = logging.getLogger("manga_localization_studio.gui")


STATUS_SYMBOL = {
    ProcessingStatus.PENDING: "○",
    ProcessingStatus.SUCCESS: "✓",
    ProcessingStatus.WARNING: "!",
    ProcessingStatus.FAILED: "×",
    ProcessingStatus.NEEDS_REVIEW: "⚠",
    ProcessingStatus.MANUAL_CONFIRMED: "✓",
}


def _configure_cjk_font() -> None:
    app = QApplication.instance()
    if app is None:
        return
    preferred = ("Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC")
    available = set(QFontDatabase.families())
    if sys.platform == "win32" and not any(name in available for name in preferred):
        font_file = Path("C:/Windows/Fonts/msyh.ttc")
        if font_file.is_file():
            QFontDatabase.addApplicationFont(str(font_file))
            available = set(QFontDatabase.families())
    for name in preferred:
        if name in available:
            app.setFont(QFont(name, 9))
            break


class MainWindow(QMainWindow):
    def __init__(self, initial_project: Path | None = None):
        super().__init__()
        _configure_cjk_font()
        self.document: ProjectDocument | None = None
        self.workflow: ProjectWorkflow | None = None
        self.undo_stack = QUndoStack(self)
        self.tasks = TaskRunner(self)
        self._progress_dialog: QProgressDialog | None = None
        self.tasks.busy_changed.connect(self._on_busy_changed)
        self.setWindowTitle("Manga Localization Studio")
        self.resize(1440, 880)
        self.setMinimumSize(1000, 680)

        self._create_actions()
        self._create_menu_and_toolbar()
        self._create_content()
        self.setStatusBar(QStatusBar(self))
        self._set_project_actions_enabled(False)

        if initial_project is not None:
            self.open_project_path(initial_project)

    def _create_actions(self) -> None:
        self.new_action = QAction("新建项目", self)
        self.new_action.setShortcut(QKeySequence.StandardKey.New)
        self.new_action.triggered.connect(self.new_project)
        self.open_action = QAction("打开项目", self)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self.open_project)
        self.save_action = QAction("保存", self)
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(self.save_project)

        self.original_action = QAction("选择 Original", self)
        self.original_action.triggered.connect(self.choose_original_folder)
        self.clean_action = QAction("选择 Clean", self)
        self.clean_action.triggered.connect(self.choose_clean_folder)
        self.pair_action = QAction("自动配对", self)
        self.pair_action.triggered.connect(self.auto_pair_pages)
        self.register_action = QAction("配准当前页", self)
        self.register_action.triggered.connect(self.register_current_page)
        self.register_all_action = QAction("配准全部", self)
        self.register_all_action.triggered.connect(self.register_all_pages)

        self.detect_action = QAction("检测当前页文字", self)
        self.detect_action.triggered.connect(self.detect_current_page)
        self.detect_all_action = QAction("检测全部文字", self)
        self.detect_all_action.triggered.connect(self.detect_all_pages)
        self.ocr_action = QAction("OCR 当前页", self)
        self.ocr_action.triggered.connect(self.recognize_current_page)
        self.ocr_all_action = QAction("OCR 全部", self)
        self.ocr_all_action.triggered.connect(self.recognize_all_pages)

        self.local_model_action = QAction("设置本地翻译模型", self)
        self.local_model_action.triggered.connect(self.configure_local_model)

        self.undo_action = self.undo_stack.createUndoAction(self, "撤销")
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.redo_action = self.undo_stack.createRedoAction(self, "重做")
        self.redo_action.setShortcut(QKeySequence.StandardKey.Redo)

        self.about_action = QAction("关于", self)
        self.about_action.triggered.connect(self.show_about)

    def _create_menu_and_toolbar(self) -> None:
        file_menu = self.menuBar().addMenu("文件")
        file_menu.addActions([self.new_action, self.open_action, self.save_action])
        edit_menu = self.menuBar().addMenu("编辑")
        edit_menu.addActions([self.undo_action, self.redo_action])
        workflow_menu = self.menuBar().addMenu("M0 / M1")
        workflow_menu.addActions(
            [
                self.original_action,
                self.clean_action,
                self.pair_action,
                self.register_action,
                self.register_all_action,
            ]
        )
        m2_menu = self.menuBar().addMenu("M2 检测 / OCR")
        m2_menu.addActions(
            [
                self.detect_action,
                self.detect_all_action,
                self.ocr_action,
                self.ocr_all_action,
            ]
        )
        localization_menu = self.menuBar().addMenu("M3–M8 汉化")
        localization_menu.addAction(self.local_model_action)
        help_menu = self.menuBar().addMenu("帮助")
        help_menu.addAction(self.about_action)

        toolbar = QToolBar("主工具栏", self)
        toolbar.setMovable(False)
        toolbar.addActions(
            [
                self.new_action,
                self.open_action,
                self.save_action,
                self.original_action,
                self.clean_action,
                self.pair_action,
                self.register_action,
                self.detect_action,
                self.ocr_action,
            ]
        )
        self.addToolBar(toolbar)

    def _create_content(self) -> None:
        self.page_list = QListWidget()
        self.page_list.setMinimumWidth(240)
        self.page_list.currentItemChanged.connect(self._page_selection_changed)

        self.original_view = ImageView()
        self.clean_view = ImageView()
        preview_layout = QHBoxLayout()
        for title, view in (
            ("Original（有字版）", self.original_view),
            ("Clean（无字版）", self.clean_view),
        ):
            column = QVBoxLayout()
            label = QLabel(title)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column.addWidget(label)
            column.addWidget(view, 1)
            preview_layout.addLayout(column, 1)
        preview = QWidget()
        preview.setLayout(preview_layout)

        page_details = QWidget()
        details_layout = QVBoxLayout(page_details)
        info_group = QGroupBox("页面状态")
        info_form = QFormLayout(info_group)
        self.page_id_label = QLabel("—")
        self.page_id_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.source_label = QLabel("—")
        self.source_label.setWordWrap(True)
        self.clean_label = QLabel("—")
        self.clean_label.setWordWrap(True)
        self.pair_method_label = QLabel("—")
        self.confidence_label = QLabel("—")
        self.registration_label = QLabel("—")
        self.registration_label.setWordWrap(True)
        self.warning_label = QLabel("—")
        self.warning_label.setWordWrap(True)
        self.warning_label.setStyleSheet("color: #c87f0a")
        info_form.addRow("永久 ID", self.page_id_label)
        info_form.addRow("Original", self.source_label)
        info_form.addRow("Clean", self.clean_label)
        info_form.addRow("配对方法", self.pair_method_label)
        info_form.addRow("配对置信度", self.confidence_label)
        info_form.addRow("配准", self.registration_label)
        info_form.addRow("提示", self.warning_label)

        manual_group = QGroupBox("人工修正配对")
        manual_layout = QVBoxLayout(manual_group)
        self.clean_combo = QComboBox()
        self.clean_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.manual_pair_button = QPushButton("确认当前 Clean 页面")
        self.manual_pair_button.clicked.connect(self.apply_manual_pair)
        manual_layout.addWidget(self.clean_combo)
        manual_layout.addWidget(self.manual_pair_button)

        self.phase_label = QLabel(
            "本地工作流：配对、配准、检测、OCR、结构分析、翻译、排版与导出。\n"
            "模型译文与自动排版应人工检查；导出只接受完成复核的页面。"
        )
        self.phase_label.setWordWrap(True)
        self.phase_label.setStyleSheet("padding: 10px; background: #edf4ff; color: #204a87")

        details_layout.addWidget(info_group)
        details_layout.addWidget(manual_group)
        details_layout.addWidget(self.phase_label)
        details_layout.addStretch(1)

        self.m2_panel = M2Panel(default_registry)
        self.m2_panel.detect_current_requested.connect(self.detect_current_page)
        self.m2_panel.detect_all_requested.connect(self.detect_all_pages)
        self.m2_panel.ocr_region_requested.connect(self.recognize_current_region)
        self.m2_panel.ocr_page_requested.connect(self.recognize_current_page)
        self.m2_panel.ocr_all_requested.connect(self.recognize_all_pages)
        self.m2_panel.region_selected.connect(self.original_view.select_region)
        self.m2_panel.text_confirmed.connect(self.confirm_region_text)
        self.original_view.region_selected.connect(self.m2_panel.select_region)

        self.localization_panel = LocalizationPanel()
        self.localization_panel.region_selected.connect(self.original_view.select_region)
        self.localization_panel.region_selected.connect(self.m2_panel.select_region)
        self.original_view.region_selected.connect(self.localization_panel.select_region)
        self.m2_panel.region_selected.connect(self.localization_panel.select_region)
        self.localization_panel.analyze_requested.connect(self.analyze_current_page)
        self.localization_panel.translate_page_requested.connect(self.translate_current_page)
        self.localization_panel.translate_region_requested.connect(self.translate_current_region)
        self.localization_panel.validate_requested.connect(self.validate_current_page)
        self.localization_panel.layout_requested.connect(self.layout_current_page)
        self.localization_panel.preview_requested.connect(self.preview_current_page)
        self.localization_panel.export_requested.connect(self.export_current_page)
        self.localization_panel.export_all_requested.connect(self.export_all_pages)
        self.localization_panel.source_text_saved.connect(self.save_localization_source)
        self.localization_panel.translation_saved.connect(self.save_region_translation)
        self.localization_panel.reading_order_requested.connect(self.save_reading_order)
        self.localization_panel.association_requested.connect(self.save_region_association)
        self.localization_panel.bubble_geometry_requested.connect(self.save_bubble_geometry)
        self.localization_panel.bubble_add_requested.connect(self.add_bubble_geometry)
        self.localization_panel.layout_saved.connect(self.save_region_layout)
        self.localization_panel.glossary_saved.connect(self.save_glossary_entry)

        self.details_tabs = QTabWidget()
        self.details_tabs.setMinimumWidth(380)
        self.details_tabs.addTab(page_details, "页面 / M1")
        self.details_tabs.addTab(self.m2_panel, "文字 / M2")
        self.details_tabs.addTab(self.localization_panel, "汉化 / M3–M8")

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.page_list)
        splitter.addWidget(preview)
        splitter.addWidget(self.details_tabs)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([250, 810, 380])
        self.setCentralWidget(splitter)

    def _set_project_actions_enabled(self, enabled: bool) -> None:
        for action in (
            self.save_action,
            self.original_action,
            self.clean_action,
            self.pair_action,
            self.register_action,
            self.register_all_action,
            self.detect_action,
            self.detect_all_action,
            self.ocr_action,
            self.ocr_all_action,
            self.local_model_action,
        ):
            action.setEnabled(enabled)
        self.manual_pair_button.setEnabled(enabled)
        self.m2_panel.setEnabled(enabled)
        self.localization_panel.setEnabled(enabled)

    def _require_document(self) -> tuple[ProjectDocument, ProjectWorkflow] | None:
        if self.document is None or self.workflow is None:
            QMessageBox.information(self, "尚未打开项目", "请先新建或打开一个 project.json。")
            return None
        return self.document, self.workflow

    def _show_error(self, title: str, error: Exception) -> None:
        LOGGER.exception("%s", title, exc_info=error)
        QMessageBox.critical(self, title, str(error))

    def _on_busy_changed(self, busy: bool) -> None:
        self._set_busy(busy)
        if not busy:
            self._close_progress_dialog()

    def _set_busy(self, busy: bool) -> None:
        # A worker mutates the document; no widget may read or save it meanwhile.
        self._set_project_actions_enabled(self.document is not None and not busy)
        self.page_list.setEnabled(not busy)
        if busy:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()

    def _run_task(
        self,
        work: TaskWork,
        *,
        on_success: Callable[[Any], None],
        on_failed: Callable[[Exception], None] | None = None,
        error_title: str | None = None,
        progress_title: str | None = None,
        start_message: str | None = None,
    ) -> None:
        """Run ``work`` on a background thread and return immediately.

        ``work`` receives the workflow progress callback and must not touch
        widgets. Results, errors and progress arrive on the GUI thread through
        the task runner; the window stays disabled until the task settles.
        """
        if progress_title is not None:
            self._open_progress_dialog(progress_title)
        started = self.tasks.run(
            work,
            on_success=on_success,
            on_failed=on_failed
            or (lambda error: self._show_error(error_title or "操作失败", error)),
            on_progress=self._handle_task_progress if progress_title is not None else None,
        )
        if not started:
            self._close_progress_dialog()
            self.statusBar().showMessage("已有后台任务正在运行，请等待其结束或取消。", 5000)
            return
        if start_message:
            self.statusBar().showMessage(start_message)

    def _open_progress_dialog(self, title: str) -> None:
        dialog = QProgressDialog(title, "取消", 0, 0, self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.canceled.connect(self.tasks.cancel)
        dialog.show()
        self._progress_dialog = dialog

    def _close_progress_dialog(self) -> None:
        if self._progress_dialog is not None:
            self._progress_dialog.reset()
            self._progress_dialog = None

    def _handle_task_progress(self, index: int, count: int, label: str) -> None:
        dialog = self._progress_dialog
        if dialog is None:
            return
        dialog.setMaximum(count)
        dialog.setValue(index - 1)
        dialog.setLabelText(label)

    def new_project(self) -> None:
        name, accepted = QInputDialog.getText(self, "新建项目", "项目名称：")
        if not accepted or not name.strip():
            return
        default_name = "project.json"
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "保存项目文件",
            default_name,
            "Manga Localization Project (project.json *.json)",
        )
        if not selected:
            return
        try:
            self.set_document(ProjectDocument.create(selected, name.strip()))
            self.statusBar().showMessage("项目已创建", 5000)
        except MangaLocalizationError as exc:
            self._show_error("无法创建项目", exc)

    def open_project(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "打开项目",
            "",
            "Manga Localization Project (project.json *.json)",
        )
        if selected:
            self.open_project_path(Path(selected))

    def open_project_path(self, path: Path) -> None:
        try:
            self.set_document(ProjectDocument.load(path))
            self.statusBar().showMessage(f"已打开 {path}", 5000)
        except MangaLocalizationError as exc:
            self._show_error("无法打开项目", exc)

    def set_document(self, document: ProjectDocument) -> None:
        self.document = document
        self.workflow = ProjectWorkflow(document)
        self.localization_panel.set_document(document)
        self._preview_page_id: str | None = None
        self.undo_stack.clear()
        self.undo_stack.setClean()
        self._set_project_actions_enabled(True)
        self.setWindowTitle(f"{document.project.name} — Manga Localization Studio")
        self.refresh_all()

    def save_project(self) -> None:
        required = self._require_document()
        if required is None:
            return
        try:
            required[0].save()
            self.undo_stack.setClean()
            self.statusBar().showMessage("项目已保存", 3000)
        except MangaLocalizationError as exc:
            self._show_error("保存失败", exc)

    def choose_original_folder(self) -> None:
        required = self._require_document()
        if required is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择 Original（有字版）文件夹")
        if not folder:
            return
        try:
            count = required[1].load_original(folder)
            self.undo_stack.clear()
            self.refresh_all()
            self.statusBar().showMessage(f"已载入 {count} 张 Original 图片", 5000)
        except MangaLocalizationError as exc:
            self._show_error("载入 Original 失败", exc)

    def choose_clean_folder(self) -> None:
        required = self._require_document()
        if required is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择 Clean（无字版）文件夹")
        if not folder:
            return
        try:
            count = required[1].load_clean(folder)
            self._populate_clean_combo()
            self.statusBar().showMessage(f"已找到 {count} 张 Clean 图片", 5000)
        except MangaLocalizationError as exc:
            self._show_error("载入 Clean 失败", exc)

    def auto_pair_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        workflow = required[1]

        def work(progress: ProgressCallback) -> object:
            return workflow.pair()

        self._run_task(
            work,
            start_message="正在自动配对页面…",
            on_success=self._show_pair_summary,
            error_title="自动配对失败",
        )

    def _show_pair_summary(self, summary) -> None:
        self.undo_stack.clear()
        self.refresh_all()
        QMessageBox.information(
            self,
            "自动配对完成",
            f"共 {summary.total} 页，已配对 {summary.paired} 页；"
            f"需人工确认 {summary.needs_review} 页，未配对 {summary.unpaired} 页。\n\n"
            f"文件名 {summary.by_filename} / pHash {summary.by_phash} / "
            f"视觉特征 {summary.by_feature}",
        )

    def _current_page_id(self) -> str | None:
        item = self.page_list.currentItem()
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def register_current_page(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        if required is None or page_id is None:
            return
        workflow = required[1]

        def work(progress: ProgressCallback) -> object:
            return workflow.register_page(page_id)

        def on_failed(error: Exception) -> None:
            self.refresh_all(select_page_id=page_id)
            self._show_error("配准失败；其余页面未受影响", error)

        self._run_task(
            work,
            on_success=lambda status: self._after_register_page(page_id, status),
            on_failed=on_failed,
        )

    def _after_register_page(self, page_id: str, status) -> None:
        self.refresh_all(select_page_id=page_id)
        self.statusBar().showMessage(f"配准完成：{status.value}", 5000)

    def register_all_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        total = sum(page.clean_path is not None for page in required[0].project.pages)
        if total == 0:
            QMessageBox.information(self, "没有可配准页面", "请先完成页面配对。")
            return
        workflow = required[1]

        def work(progress: ProgressCallback) -> object:
            return workflow.register_all(progress)

        self._run_task(
            work,
            progress_title="正在配准页面…",
            on_success=self._show_register_all_summary,
            error_title="批量配准失败",
        )

    def _show_register_all_summary(self, summary) -> None:
        self.refresh_all()
        QMessageBox.information(
            self,
            "批量配准结束",
            f"尝试 {summary.attempted} 页：成功 {summary.succeeded}，"
            f"需复核 {summary.needs_review}，失败 {summary.failed}。\n"
            "单页失败不会中止或回滚其他页面。",
        )

    def detect_current_page(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        if required is None or page_id is None:
            return
        workflow = required[1]
        detector_id = self.m2_panel.detector_id

        def work(progress: ProgressCallback) -> object:
            return workflow.detect_page(page_id, adapter_id=detector_id)

        def on_failed(error: Exception) -> None:
            self.refresh_all(select_page_id=page_id)
            self._show_error("文字检测失败；请先确认页面已配准", error)

        self._run_task(
            work,
            on_success=lambda result: self._after_detect_page(page_id, result),
            on_failed=on_failed,
        )

    def _after_detect_page(self, page_id: str, result) -> None:
        self.refresh_all(select_page_id=page_id)
        self.details_tabs.setCurrentWidget(self.m2_panel)
        self.statusBar().showMessage(
            f"文字检测完成：{result.active_regions} 个区域 / {result.status.value}",
            6000,
        )

    def detect_all_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        total = len(required[0].project.pages)
        if total == 0:
            QMessageBox.information(self, "没有页面", "请先载入 Original 并完成配准。")
            return
        workflow = required[1]
        detector_id = self.m2_panel.detector_id

        def work(progress: ProgressCallback) -> object:
            return workflow.detect_all(adapter_id=detector_id, progress=progress)

        self._run_task(
            work,
            progress_title="正在检测文字区域…",
            on_success=self._show_detect_all_summary,
            error_title="无法开始批量文字检测",
        )

    def _show_detect_all_summary(self, summary) -> None:
        self.refresh_all()
        self.details_tabs.setCurrentWidget(self.m2_panel)
        QMessageBox.information(
            self,
            "批量文字检测结束",
            f"尝试 {summary.attempted} 页：新处理 {summary.processed}，"
            f"缓存 {summary.cached}，需复核 {summary.needs_review}，失败 {summary.failed}。\n"
            f"当前有效文字区域 {summary.active_regions} 个。单页失败不会中止整卷。",
        )

    def recognize_current_region(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        region_id = self.m2_panel.current_region_id
        if required is None or page_id is None or region_id is None:
            return
        workflow = required[1]
        adapter_id = self.m2_panel.ocr_id
        cross_check_adapter_id = self.m2_panel.cross_check_id

        def work(progress: ProgressCallback) -> object:
            return workflow.recognize_region(
                page_id,
                region_id,
                adapter_id=adapter_id,
                cross_check_adapter_id=cross_check_adapter_id,
            )

        def on_failed(error: Exception) -> None:
            self.refresh_all(select_page_id=page_id)
            self._show_error("OCR 无法运行", error)

        self._run_task(
            work,
            start_message="正在运行 OCR；首次使用 Manga OCR 会下载约 400 MB 模型…",
            on_success=lambda status: self._after_recognize_region(page_id, region_id, status),
            on_failed=on_failed,
        )

    def _after_recognize_region(self, page_id: str, region_id: str, status) -> None:
        self.refresh_all(select_page_id=page_id)
        self.m2_panel.select_region(region_id)
        self.statusBar().showMessage(f"OCR 完成：{status.value}", 6000)

    def recognize_current_page(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        if required is None or page_id is None:
            return
        page = required[0].project.page_by_id(page_id)
        if not page.active_regions():
            QMessageBox.information(self, "没有文字区域", "请先对当前页运行文字检测。")
            return
        workflow = required[1]
        adapter_id = self.m2_panel.ocr_id
        cross_check_adapter_id = self.m2_panel.cross_check_id

        def work(progress: ProgressCallback) -> object:
            return workflow.recognize_page(
                page_id,
                adapter_id=adapter_id,
                cross_check_adapter_id=cross_check_adapter_id,
            )

        def on_failed(error: Exception) -> None:
            self.refresh_all(select_page_id=page_id)
            self._show_error("OCR 无法运行", error)

        self._run_task(
            work,
            start_message="正在识别当前页；首次使用可能需要下载 OCR 模型…",
            on_success=lambda summary: self._show_page_ocr_summary(page_id, summary),
            on_failed=on_failed,
        )

    def _show_page_ocr_summary(self, page_id: str, summary) -> None:
        self.refresh_all(select_page_id=page_id)
        QMessageBox.information(
            self,
            "当前页 OCR 结束",
            f"区域 {summary.attempted}：OK {summary.ok}，警告 {summary.warnings}，"
            f"需复核 {summary.review_required}，失败 {summary.failed}，缓存 {summary.cached}。",
        )

    def recognize_all_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        pages = [page for page in required[0].project.pages if page.active_regions()]
        if not pages:
            QMessageBox.information(self, "没有文字区域", "请先运行文字检测。")
            return
        workflow = required[1]
        adapter_id = self.m2_panel.ocr_id
        cross_check_adapter_id = self.m2_panel.cross_check_id

        def work(progress: ProgressCallback) -> object:
            return workflow.recognize_all(
                adapter_id=adapter_id,
                cross_check_adapter_id=cross_check_adapter_id,
                progress=progress,
            )

        self._run_task(
            work,
            progress_title="正在运行日文 OCR…",
            on_success=self._show_all_ocr_summary,
            error_title="无法开始批量 OCR",
        )

    def _show_all_ocr_summary(self, summary) -> None:
        self.refresh_all()
        QMessageBox.information(
            self,
            "批量 OCR 结束",
            f"页面 {summary.pages_attempted}，区域 {summary.regions_attempted}："
            f"OK {summary.ok}，警告 {summary.warnings}，需复核 {summary.review_required}，"
            f"失败 {summary.failed}，缓存 {summary.cached}。\n"
            "单区域失败不会中止整卷；OCR 文本仍应人工检查。",
        )

    def confirm_region_text(self, region_id: str, text: str) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        if required is None or page_id is None:
            return
        try:
            self.undo_stack.push(
                EditRegionTextCommand(
                    required[0],
                    page_id,
                    region_id,
                    text,
                    lambda: self.refresh_all(select_page_id=page_id),
                )
            )
            self.m2_panel.select_region(region_id)
            self.statusBar().showMessage("日文 OCR 文本已人工确认", 5000)
        except (MangaLocalizationError, KeyError, ValueError) as exc:
            self._show_error("无法保存校对文本", exc)

    def _preview_path(self, page_id: str) -> Path:
        assert self.document is not None
        token = sha256(page_id.encode("utf-8")).hexdigest()[:20]
        return self.document.root / ".cache" / "previews" / f"{token}.png"

    def _refresh_preview_if_needed(self) -> None:
        if self.document is None or self.workflow is None or self._preview_page_id is None:
            return
        try:
            self.workflow.render_page(
                self._preview_page_id,
                self._preview_path(self._preview_page_id),
                allow_unreviewed=True,
            )
        except Exception:
            # An edit can make the translation/layout incomplete. Hide the
            # stale preview while preserving the last file for inspection.
            self._preview_page_id = None

    def _current_localization_page(self) -> tuple[ProjectDocument, ProjectWorkflow, str] | None:
        required = self._require_document()
        page_id = self._current_page_id()
        if required is None or page_id is None:
            return None
        return required[0], required[1], page_id

    def _refresh_localization(self, page_id: str, region_id: str | None = None) -> None:
        self.refresh_all(select_page_id=page_id)
        if region_id is not None:
            self.localization_panel.select_region(region_id)

    def configure_local_model(self) -> bool:
        required = self._require_document()
        if required is None:
            return False
        document = required[0]
        settings = document.project.settings
        model, accepted = QInputDialog.getText(
            self,
            "选择本机模型",
            "本机服务提供的模型名称：",
            QLineEdit.EchoMode.Normal,
            settings.translator_model,
        )
        if not accepted:
            return False
        model = model.strip()
        if not model:
            QMessageBox.information(self, "需要模型名称", "请填写已在本机服务中安装的模型名称。")
            return False
        base_url, accepted = QInputDialog.getText(
            self,
            "本机模型服务",
            "OpenAI 兼容服务地址（仅允许本机回环 IP）：",
            QLineEdit.EchoMode.Normal,
            settings.translator_base_url,
        )
        if not accepted:
            return False
        try:
            completion_url(base_url)
            old = (
                settings.translator_adapter_id,
                settings.translator_model,
                settings.translator_base_url,
            )
            settings.translator_adapter_id = "local_openai"
            settings.translator_model = model
            settings.translator_base_url = base_url.strip()
            try:
                document.save()
            except Exception:
                (
                    settings.translator_adapter_id,
                    settings.translator_model,
                    settings.translator_base_url,
                ) = old
                raise
        except Exception as exc:
            self._show_error("本地模型设置失败", exc)
            return False
        self.statusBar().showMessage(f"已选择本机模型：{model}", 5000)
        return True

    def _ensure_local_model(self) -> bool:
        if self.document is None:
            return False
        settings = self.document.project.settings
        if settings.translator_adapter_id != "local_openai" or not settings.translator_model.strip():
            return self.configure_local_model()
        try:
            completion_url(settings.translator_base_url)
        except ValueError:
            return self.configure_local_model()
        return True

    def analyze_current_page(self) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        _, workflow, page_id = current

        def work(progress: ProgressCallback) -> object:
            return workflow.analyze_structure(page_id)

        self._run_task(
            work,
            on_success=lambda result: self._after_analyze(page_id, result),
            error_title="结构分析失败",
        )

    def _after_analyze(self, page_id: str, result) -> None:
        self._refresh_localization(page_id)
        self.statusBar().showMessage(
            f"结构分析：{result.panels} 分格、{result.bubbles} 气泡；{result.status.value}",
            6000,
        )

    def _translate_selection(self, region_ids: tuple[str, ...] | None) -> None:
        current = self._current_localization_page()
        if current is None or not self._ensure_local_model():
            return
        _, workflow, page_id = current

        def work(progress: ProgressCallback) -> object:
            return workflow.translate_page(
                page_id,
                adapter_id="local_openai",
                region_ids=region_ids,
            )

        self._run_task(
            work,
            start_message="正在使用所选本机模型翻译…",
            on_success=lambda result: self._after_translate(page_id, region_ids, result),
            error_title="本地翻译失败",
        )

    def _after_translate(self, page_id: str, region_ids: tuple[str, ...] | None, result) -> None:
        self._refresh_localization(page_id, region_ids[0] if region_ids else None)
        self.statusBar().showMessage(
            f"翻译：{result.translated} 完成，{result.warnings + result.review_required} 待复核，"
            f"{result.failed} 失败，{result.cached} 缓存。",
            7000,
        )

    def translate_current_page(self) -> None:
        self._translate_selection(None)

    def translate_current_region(self, region_id: str) -> None:
        self._translate_selection((region_id,))

    def validate_current_page(self) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        _, workflow, page_id = current
        try:
            result = workflow.validate_page(page_id)
            self._refresh_localization(page_id)
            self.statusBar().showMessage(
                f"译文检查：通过 {result.validated}，待复核 {result.needs_review}，跳过 {result.skipped}。",
                6000,
            )
        except Exception as exc:
            self._show_error("译文检查失败", exc)

    def layout_current_page(self) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        _, workflow, page_id = current
        font_path = self.localization_panel.font_path_edit.text().strip() or None

        def work(progress: ProgressCallback) -> object:
            return workflow.plan_layout_page(page_id, font_path=font_path)

        self._run_task(
            work,
            on_success=lambda result: self._after_layout(page_id, result),
            error_title="自动排版失败",
        )

    def _after_layout(self, page_id: str, result) -> None:
        self._refresh_localization(page_id)
        self.statusBar().showMessage(
            f"自动排版：就绪 {result.ready}，待复核 {result.needs_review}。", 6000
        )

    def preview_current_page(self) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        document, workflow, page_id = current
        preview_path = self._preview_path(page_id)

        def work(progress: ProgressCallback) -> object:
            return workflow.render_page(page_id, preview_path, allow_unreviewed=True)

        def on_failed(error: Exception) -> None:
            self._preview_page_id = None
            self._show_error("预览失败；请先保存译文并排版", error)

        self._run_task(
            work,
            on_success=lambda result: self._after_preview(document, page_id, result),
            on_failed=on_failed,
        )

    def _after_preview(self, document: ProjectDocument, page_id: str, result) -> None:
        self._preview_page_id = page_id
        page = document.project.page_by_id(page_id)
        self.localization_panel.set_preview_paths(
            document.resolve_path(page.source_path),
            document.resolve_path(page.clean_path),
            result.path,
        )
        self.localization_panel.preview_combo.setCurrentIndex(
            self.localization_panel.preview_combo.findData("Translated")
        )
        self.statusBar().showMessage("已生成工作预览；未复核内容只供检查。", 6000)

    def export_current_page(self) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        _, workflow, page_id = current
        index = next(
            i for i, page in enumerate(current[0].project.pages, start=1) if page.id == page_id
        )
        proposed = current[0].root / "exports" / f"{index:04d}-{page_id}.png"
        selected, _ = QFileDialog.getSaveFileName(
            self, "导出已复核页面", str(proposed), "PNG 图片 (*.png)"
        )
        if not selected:
            return
        output = Path(selected)

        def work(progress: ProgressCallback) -> object:
            return workflow.render_page(page_id, output, allow_unreviewed=False)

        self._run_task(
            work,
            on_success=lambda result: self.statusBar().showMessage(
                f"已导出 {result.path}", 7000
            ),
            error_title="导出失败；检查译文与排版复核状态",
        )

    def export_all_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        _, workflow = required
        folder = QFileDialog.getExistingDirectory(self, "选择整卷导出文件夹")
        if not folder:
            return
        total = sum(page.clean_path is not None for page in required[0].project.pages)
        if not total:
            QMessageBox.information(self, "没有可导出页面", "请先配对 Clean 页面。")
            return

        def work(progress: ProgressCallback) -> object:
            return workflow.export_all(folder, allow_unreviewed=False, progress=progress)

        self._run_task(
            work,
            progress_title="正在导出已复核页面…",
            on_success=self._show_export_all_summary,
            error_title="整卷导出失败",
        )

    def _show_export_all_summary(self, summary) -> None:
        self.refresh_all()
        details = "\n".join(summary.details[:5])
        QMessageBox.information(
            self,
            "整卷导出结束",
            f"尝试 {summary.attempted} 页：成功 {summary.succeeded}，"
            f"待复核 {summary.needs_review}，失败 {summary.failed}。"
            + (f"\n{details}" if details else ""),
        )

    def save_localization_source(self, region_id: str, text: str) -> None:
        self.confirm_region_text(region_id, text)
        self.localization_panel.select_region(region_id)

    def save_region_translation(self, region_id: str, text: str, confirmed: bool) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        _, workflow, page_id = current
        try:
            workflow.set_translation(page_id, region_id, text, confirmed=confirmed)
            self._refresh_localization(page_id, region_id)
            self.statusBar().showMessage(
                "译文已人工确认" if confirmed else "译文草稿已保存，仍需复核", 5000
            )
        except Exception as exc:
            self._show_error("保存译文失败", exc)

    def save_reading_order(self, region_ids: list[str]) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        document, _, page_id = current
        try:
            set_reading_order(document, page_id, region_ids)
            self._refresh_localization(page_id)
            self.statusBar().showMessage("阅读顺序已保存", 5000)
        except Exception as exc:
            self._show_error("保存阅读顺序失败", exc)

    def save_region_association(
        self, region_id: str, panel_id: str | None, bubble_id: str | None
    ) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        document, _, page_id = current
        try:
            assign_region(
                document, page_id, region_id, panel_id=panel_id, bubble_id=bubble_id
            )
            self._refresh_localization(page_id, region_id)
            self.statusBar().showMessage("区域关联已保存", 5000)
        except Exception as exc:
            self._show_error("保存区域关联失败", exc)

    def save_bubble_geometry(
        self,
        bubble_id: str,
        polygon: list[tuple[int, int]],
        safe_polygon: list[tuple[int, int]],
        kind: object,
    ) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        document, _, page_id = current
        try:
            set_bubble_polygon(
                document, page_id, bubble_id, polygon, safe_polygon, kind=kind
            )
            self._refresh_localization(page_id)
            self.statusBar().showMessage("气泡范围已保存", 5000)
        except Exception as exc:
            self._show_error("保存气泡范围失败", exc)

    def add_bubble_geometry(
        self,
        polygon: list[tuple[int, int]],
        safe_polygon: list[tuple[int, int]],
        kind: object,
    ) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        document, _, page_id = current
        try:
            bubble = add_bubble(document, page_id, polygon, safe_polygon, kind=kind)
            self._refresh_localization(page_id)
            index = self.localization_panel.bubble_combo.findData(bubble.id)
            if index >= 0:
                self.localization_panel.bubble_combo.setCurrentIndex(index)
            self.statusBar().showMessage("已新增气泡", 5000)
        except Exception as exc:
            self._show_error("新增气泡失败", exc)

    def save_region_layout(self, region_id: str, payload: object) -> None:
        current = self._current_localization_page()
        if current is None:
            return
        document, _, page_id = current
        try:
            if not isinstance(payload, dict):
                raise ValueError("Invalid layout values")
            region = document.project.page_by_id(page_id).region_by_id(region_id)
            if region.translation is None or not region.translation.text.strip():
                raise ValueError("Save a translation before editing its layout")
            lines = payload["lines"]
            planned = "".join(char for line in lines for char in line if not char.isspace())
            translated = "".join(char for char in region.translation.text if not char.isspace())
            if planned != translated:
                raise ValueError("Layout lines must match the saved translation")
            box = BoundingBox.model_validate(payload["clean_bbox"])
            size = document.project.page_by_id(page_id).clean_size
            if size is None or box.x2 > size.width or box.y2 > size.height:
                raise ValueError("Layout box exceeds Clean image bounds")
            font_path = str(payload["font_path"])
            ImageFont.truetype(font_path, int(payload["font_size"]))
            ImageColor.getrgb(str(payload["fill"]))
            ImageColor.getrgb(str(payload["stroke_fill"]))
            confirmed = payload["confirmed"] is True
            region.layout = LayoutRecord(
                clean_bbox=box,
                lines=lines,
                orientation=payload["orientation"],
                font_path=font_path,
                font_size=payload["font_size"],
                line_spacing=payload["line_spacing"],
                rotation_degrees=payload["rotation_degrees"],
                fill=payload["fill"],
                stroke_fill=payload["stroke_fill"],
                stroke_width=payload["stroke_width"],
                status=(
                    ProcessingStatus.MANUAL_CONFIRMED
                    if confirmed else ProcessingStatus.NEEDS_REVIEW
                ),
                warning=None if confirmed else "Manual layout requires review",
            )
            document.save()
            self._refresh_localization(page_id, region_id)
            self.statusBar().showMessage(
                "排版已人工确认" if confirmed else "排版草稿已保存，仍需复核", 5000
            )
        except Exception as exc:
            self._show_error("保存排版失败", exc)

    def save_glossary_entry(self, japanese: str, chinese: str) -> None:
        required = self._require_document()
        if required is None:
            return
        document = required[0]
        try:
            previous = document.project.glossary.get(japanese)
            document.project.glossary[japanese] = chinese
            if previous != chinese:
                for page in document.project.pages:
                    for region in page.active_regions():
                        if (
                            japanese in region.source_text
                            and region.translation is not None
                            and region.translation.status is not TranslationStatus.MANUAL_CONFIRMED
                        ):
                            invalidate_translation(region, f"glossary term {japanese} changed")
            document.save()
            page_id = self._current_page_id()
            self.localization_panel.set_document(document)
            self.refresh_all(select_page_id=page_id)
            self.statusBar().showMessage("术语已保存；相关模型译文需重新复核", 5000)
        except Exception as exc:
            self._show_error("保存术语失败", exc)

    def apply_manual_pair(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        clean_path = self.clean_combo.currentData(Qt.ItemDataRole.UserRole)
        if required is None or page_id is None or not clean_path:
            return
        try:
            self.undo_stack.push(
                ManualPairCommand(required[0], page_id, Path(clean_path), self.refresh_all)
            )
            self.refresh_all(select_page_id=page_id)
        except MangaLocalizationError as exc:
            self._show_error("无法修改配对", exc)

    def refresh_all(self, select_page_id: str | None = None) -> None:
        self._refresh_preview_if_needed()
        previous = select_page_id or self._current_page_id()
        self.page_list.blockSignals(True)
        self.page_list.clear()
        if self.document is not None:
            for index, page in enumerate(self.document.project.pages, start=1):
                registration_symbol = "R" if page.registration is not None else "·"
                region_count = len(page.active_regions())
                text_symbol = f"T{region_count}" if region_count else "T·"
                item = QListWidgetItem(
                    f"{STATUS_SYMBOL[page.pairing_status]} {index:04d}  {registration_symbol}  "
                    f"{text_symbol}  "
                    f"{Path(page.source_path).name}"
                )
                item.setData(Qt.ItemDataRole.UserRole, page.id)
                item.setToolTip(
                    f"配对：{page.pairing_method.value} / {page.pairing_confidence:.1%}\n"
                    f"配准：{page.registration.status.value if page.registration else '未运行'}\n"
                    f"文字区域：{region_count}\n"
                    f"OCR：{page.ocr_run.status.value if page.ocr_run else '未运行'}"
                )
                self.page_list.addItem(item)
        self.page_list.blockSignals(False)
        self._populate_clean_combo()

        target_row = 0 if self.page_list.count() else -1
        if previous:
            for row in range(self.page_list.count()):
                if self.page_list.item(row).data(Qt.ItemDataRole.UserRole) == previous:
                    target_row = row
                    break
        if target_row >= 0:
            self.page_list.setCurrentRow(target_row)
        else:
            self._show_page(None)

    def _populate_clean_combo(self) -> None:
        selected = self.clean_combo.currentData(Qt.ItemDataRole.UserRole)
        self.clean_combo.clear()
        if self.document is None:
            return
        root = self.document.resolve_path(self.document.project.clean_dir)
        if root is None or not root.is_dir():
            return
        try:
            for path in list_images(root, recursive=self.document.project.settings.recurse_folders):
                self.clean_combo.addItem(path.relative_to(root).as_posix(), str(path))
        except MangaLocalizationError:
            return
        if selected:
            index = self.clean_combo.findData(selected, Qt.ItemDataRole.UserRole)
            if index >= 0:
                self.clean_combo.setCurrentIndex(index)

    def _page_selection_changed(self, current: QListWidgetItem | None, _previous) -> None:
        if current is None or self.document is None:
            self._show_page(None)
            return
        page_id = current.data(Qt.ItemDataRole.UserRole)
        if self._preview_page_id != page_id:
            self._preview_page_id = None
        self._show_page(page_id)

    def _show_page(self, page_id: str | None) -> None:
        if self.document is None or page_id is None:
            self.original_view.set_image(None)
            self.clean_view.set_image(None)
            self.m2_panel.set_page(None)
            self.localization_panel.set_page(None)
            for label in (
                self.page_id_label,
                self.source_label,
                self.clean_label,
                self.pair_method_label,
                self.confidence_label,
                self.registration_label,
                self.warning_label,
            ):
                label.setText("—")
            return
        page = self.document.project.page_by_id(page_id)
        source_path = self.document.resolve_path(page.source_path)
        clean_path = self.document.resolve_path(page.clean_path)
        self.original_view.set_image(source_path)
        self.clean_view.set_image(clean_path)
        self.original_view.set_regions(page.active_regions())
        settings = self.document.project.settings
        self.m2_panel.set_page(
            page,
            detector_id=settings.detector_adapter_id,
            ocr_id=settings.ocr_adapter_id,
            cross_check_id=settings.cross_check_ocr_adapter_id,
        )
        self.localization_panel.set_page(page)
        if self._preview_page_id == page_id:
            preview = self._preview_path(page_id)
            if preview.is_file():
                self.localization_panel.set_preview_paths(source_path, clean_path, preview)
        self.page_id_label.setText(page.id)
        self.source_label.setText(page.source_path)
        self.clean_label.setText(page.clean_path or "未配对")
        self.pair_method_label.setText(f"{page.pairing_method.value} / {page.pairing_status.value}")
        self.confidence_label.setText(f"{page.pairing_confidence:.1%}")
        if page.registration is None:
            self.registration_label.setText("未运行")
        else:
            record = page.registration
            error_text = (
                "—"
                if record.median_reprojection_error is None
                else f"{record.median_reprojection_error:.2f}px"
            )
            self.registration_label.setText(
                f"{record.method.value.upper()} + {record.transform_kind.value}\n"
                f"内点 {record.inlier_count}/{record.match_count}，"
                f"中位误差 {error_text}\n"
                f"状态：{record.status.value}"
            )
        self.warning_label.setText("\n".join(page.warnings) if page.warnings else "无")
        if clean_path is not None:
            index = self.clean_combo.findData(str(clean_path), Qt.ItemDataRole.UserRole)
            if index >= 0:
                self.clean_combo.setCurrentIndex(index)

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "关于 Manga Localization Studio",
            f"Manga Localization Studio {APP_VERSION}\n\n"
            "本地优先的漫画本地化工作流：项目持久化、页面配对、配准、\n"
            "文字检测、日文 OCR、分格与气泡、中文翻译、排版和导出。\n\n"
            "自动结果须检查；仅经过复核的页面可正式导出。",
        )

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.tasks.busy:
            QMessageBox.information(
                self,
                "后台任务正在运行",
                "后台任务正在修改项目；请等待其结束，或用进度对话框取消后再关闭窗口。",
            )
            event.ignore()
            return
        if self.document is not None:
            try:
                self.document.save()
            except MangaLocalizationError as exc:
                choice = QMessageBox.question(
                    self,
                    "保存失败",
                    f"关闭前无法保存项目：{exc}\n仍然退出吗？",
                )
                if choice != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
        event.accept()
