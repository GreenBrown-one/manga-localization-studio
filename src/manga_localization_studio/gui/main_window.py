from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QUndoStack
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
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
from ..errors import MangaLocalizationError, RegistrationError
from ..imaging import list_images
from ..models import APP_VERSION, ProcessingStatus
from ..persistence import ProjectDocument
from ..workflow import ProjectWorkflow
from .commands import EditRegionTextCommand, ManualPairCommand
from .image_view import ImageView
from .m2_panel import M2Panel

LOGGER = logging.getLogger("manga_localization_studio.gui")


STATUS_SYMBOL = {
    ProcessingStatus.PENDING: "○",
    ProcessingStatus.SUCCESS: "✓",
    ProcessingStatus.WARNING: "!",
    ProcessingStatus.FAILED: "×",
    ProcessingStatus.NEEDS_REVIEW: "⚠",
    ProcessingStatus.MANUAL_CONFIRMED: "✓",
}


class MainWindow(QMainWindow):
    def __init__(self, initial_project: Path | None = None):
        super().__init__()
        self.document: ProjectDocument | None = None
        self.workflow: ProjectWorkflow | None = None
        self.undo_stack = QUndoStack(self)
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
            "当前公开版本：M0 + M1 + M2\n"
            "已提供项目管理、页面配对、图像配准、文字检测与日文 OCR 校对。\n"
            "翻译、阅读顺序、排版和导出尚未实现。"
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

        self.details_tabs = QTabWidget()
        self.details_tabs.setMinimumWidth(380)
        self.details_tabs.addTab(page_details, "页面 / M1")
        self.details_tabs.addTab(self.m2_panel, "文字 / M2")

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
        ):
            action.setEnabled(enabled)
        self.manual_pair_button.setEnabled(enabled)
        self.m2_panel.setEnabled(enabled)

    def _require_document(self) -> tuple[ProjectDocument, ProjectWorkflow] | None:
        if self.document is None or self.workflow is None:
            QMessageBox.information(self, "尚未打开项目", "请先新建或打开一个 project.json。")
            return None
        return self.document, self.workflow

    def _show_error(self, title: str, error: Exception) -> None:
        LOGGER.exception("%s", title, exc_info=error)
        QMessageBox.critical(self, title, str(error))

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
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            summary = required[1].pair()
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
        except MangaLocalizationError as exc:
            self._show_error("自动配对失败", exc)
        finally:
            QApplication.restoreOverrideCursor()

    def _current_page_id(self) -> str | None:
        item = self.page_list.currentItem()
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def register_current_page(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        if required is None or page_id is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            status = required[1].register_page(page_id)
            self.refresh_all(select_page_id=page_id)
            self.statusBar().showMessage(f"配准完成：{status.value}", 5000)
        except RegistrationError as exc:
            self.refresh_all(select_page_id=page_id)
            self._show_error("配准失败；其余页面未受影响", exc)
        finally:
            QApplication.restoreOverrideCursor()

    def register_all_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        total = sum(page.clean_path is not None for page in required[0].project.pages)
        if total == 0:
            QMessageBox.information(self, "没有可配准页面", "请先完成页面配对。")
            return
        dialog = QProgressDialog("正在配准页面…", "取消", 0, total, self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)

        def progress(index: int, count: int, page_id: str) -> bool:
            dialog.setMaximum(count)
            dialog.setValue(index - 1)
            dialog.setLabelText(f"正在配准 {index}/{count}：{page_id}")
            QApplication.processEvents()
            return not dialog.wasCanceled()

        summary = required[1].register_all(progress)
        dialog.setValue(summary.attempted)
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
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = required[1].detect_page(
                page_id,
                adapter_id=self.m2_panel.detector_id,
            )
            self.refresh_all(select_page_id=page_id)
            self.details_tabs.setCurrentWidget(self.m2_panel)
            self.statusBar().showMessage(
                f"文字检测完成：{result.active_regions} 个区域 / {result.status.value}",
                6000,
            )
        except (MangaLocalizationError, ValueError) as exc:
            self.refresh_all(select_page_id=page_id)
            self._show_error("文字检测失败；请先确认页面已配准", exc)
        finally:
            QApplication.restoreOverrideCursor()

    def detect_all_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        total = len(required[0].project.pages)
        if total == 0:
            QMessageBox.information(self, "没有页面", "请先载入 Original 并完成配准。")
            return
        dialog = QProgressDialog("正在检测文字区域…", "取消", 0, total, self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)

        def progress(index: int, count: int, page_id: str) -> bool:
            dialog.setMaximum(count)
            dialog.setValue(index - 1)
            dialog.setLabelText(f"正在检测 {index}/{count}：{page_id}")
            QApplication.processEvents()
            return not dialog.wasCanceled()

        try:
            summary = required[1].detect_all(
                adapter_id=self.m2_panel.detector_id,
                progress=progress,
            )
            dialog.setValue(summary.attempted)
            self.refresh_all()
            self.details_tabs.setCurrentWidget(self.m2_panel)
            QMessageBox.information(
                self,
                "批量文字检测结束",
                f"尝试 {summary.attempted} 页：新处理 {summary.processed}，"
                f"缓存 {summary.cached}，需复核 {summary.needs_review}，失败 {summary.failed}。\n"
                f"当前有效文字区域 {summary.active_regions} 个。单页失败不会中止整卷。",
            )
        except (MangaLocalizationError, ValueError) as exc:
            self._show_error("无法开始批量文字检测", exc)

    def recognize_current_region(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        region_id = self.m2_panel.current_region_id
        if required is None or page_id is None or region_id is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.statusBar().showMessage("正在运行 OCR；首次使用 Manga OCR 会下载约 400 MB 模型…")
        QApplication.processEvents()
        try:
            status = required[1].recognize_region(
                page_id,
                region_id,
                adapter_id=self.m2_panel.ocr_id,
                cross_check_adapter_id=self.m2_panel.cross_check_id,
            )
            self.refresh_all(select_page_id=page_id)
            self.m2_panel.select_region(region_id)
            self.statusBar().showMessage(f"OCR 完成：{status.value}", 6000)
        except (MangaLocalizationError, ValueError) as exc:
            self.refresh_all(select_page_id=page_id)
            self._show_error("OCR 无法运行", exc)
        finally:
            QApplication.restoreOverrideCursor()

    def recognize_current_page(self) -> None:
        required = self._require_document()
        page_id = self._current_page_id()
        if required is None or page_id is None:
            return
        page = required[0].project.page_by_id(page_id)
        if not page.active_regions():
            QMessageBox.information(self, "没有文字区域", "请先对当前页运行文字检测。")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.statusBar().showMessage("正在识别当前页；首次使用可能需要下载 OCR 模型…")
        QApplication.processEvents()
        try:
            summary = required[1].recognize_page(
                page_id,
                adapter_id=self.m2_panel.ocr_id,
                cross_check_adapter_id=self.m2_panel.cross_check_id,
            )
            self.refresh_all(select_page_id=page_id)
            QMessageBox.information(
                self,
                "当前页 OCR 结束",
                f"区域 {summary.attempted}：OK {summary.ok}，警告 {summary.warnings}，"
                f"需复核 {summary.review_required}，失败 {summary.failed}，缓存 {summary.cached}。",
            )
        except (MangaLocalizationError, ValueError) as exc:
            self.refresh_all(select_page_id=page_id)
            self._show_error("OCR 无法运行", exc)
        finally:
            QApplication.restoreOverrideCursor()

    def recognize_all_pages(self) -> None:
        required = self._require_document()
        if required is None:
            return
        pages = [page for page in required[0].project.pages if page.active_regions()]
        if not pages:
            QMessageBox.information(self, "没有文字区域", "请先运行文字检测。")
            return
        dialog = QProgressDialog("正在运行日文 OCR…", "取消", 0, len(pages), self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)

        def progress(index: int, count: int, page_id: str) -> bool:
            dialog.setMaximum(count)
            dialog.setValue(index - 1)
            dialog.setLabelText(f"正在 OCR {index}/{count}：{page_id}")
            QApplication.processEvents()
            return not dialog.wasCanceled()

        try:
            summary = required[1].recognize_all(
                adapter_id=self.m2_panel.ocr_id,
                cross_check_adapter_id=self.m2_panel.cross_check_id,
                progress=progress,
            )
            dialog.setValue(summary.pages_attempted)
            self.refresh_all()
            QMessageBox.information(
                self,
                "批量 OCR 结束",
                f"页面 {summary.pages_attempted}，区域 {summary.regions_attempted}："
                f"OK {summary.ok}，警告 {summary.warnings}，需复核 {summary.review_required}，"
                f"失败 {summary.failed}，缓存 {summary.cached}。\n"
                "单区域失败不会中止整卷；OCR 文本仍应人工检查。",
            )
        except (MangaLocalizationError, ValueError) as exc:
            self._show_error("无法开始批量 OCR", exc)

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
        self._show_page(current.data(Qt.ItemDataRole.UserRole))

    def _show_page(self, page_id: str | None) -> None:
        if self.document is None or page_id is None:
            self.original_view.set_image(None)
            self.clean_view.set_image(None)
            self.m2_panel.set_page(None)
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
            "本地优先的漫画本地化工作流。当前版本完成 M0 + M1 + M2：\n"
            "项目持久化、Original/Clean 页面配对、特征配准、文字检测、\n"
            "可替换日文 OCR 与人工复核。\n\n"
            "本版本不包含翻译、阅读顺序、中文排版或图片导出。",
        )

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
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
