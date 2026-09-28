from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from ..models import OCRStatus, TextRegion


class ImageView(QGraphicsView):
    """Zoomable, pannable image preview that handles Unicode Windows paths."""

    region_selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._pixmap_item = QGraphicsPixmapItem()
        self._scene.addItem(self._pixmap_item)
        self._scene.selectionChanged.connect(self._selection_changed)
        self.setScene(self._scene)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QBrush(QColor("#202124")))
        self.setMinimumSize(260, 320)
        self._has_image = False
        self._region_items: dict[str, QGraphicsRectItem] = {}

    def set_image(self, path: Path | str | None) -> bool:
        self.resetTransform()
        self.clear_regions()
        if path is None:
            self._pixmap_item.setPixmap(QPixmap())
            self._scene.setSceneRect(0, 0, 1, 1)
            self._has_image = False
            return False
        image = QImage(str(path))
        if image.isNull():
            self._pixmap_item.setPixmap(QPixmap())
            self._has_image = False
            return False
        pixmap = QPixmap.fromImage(image)
        self._pixmap_item.setPixmap(pixmap)
        self._scene.setSceneRect(self._pixmap_item.boundingRect())
        self._has_image = True
        self.fit_image()
        return True

    def clear_regions(self) -> None:
        for item in self._region_items.values():
            self._scene.removeItem(item)
        self._region_items.clear()

    def set_regions(
        self,
        regions: list[TextRegion],
        selected_id: str | None = None,
        *,
        coordinates: str = "source",
    ) -> None:
        if coordinates not in {"source", "clean"}:
            raise ValueError("coordinates must be 'source' or 'clean'")
        self.clear_regions()
        colors = {
            OCRStatus.PENDING: QColor("#4aa3ff"),
            OCRStatus.OK: QColor("#42b883"),
            OCRStatus.WARNING: QColor("#f0ad4e"),
            OCRStatus.REVIEW_REQUIRED: QColor("#ff8c42"),
            OCRStatus.FAILED: QColor("#e55353"),
            OCRStatus.MANUAL_CONFIRMED: QColor("#24c96b"),
        }
        for index, region in enumerate(regions, start=1):
            bbox = region.source_bbox if coordinates == "source" else region.clean_bbox
            if bbox is None:
                continue
            item = QGraphicsRectItem(bbox.x1, bbox.y1, bbox.width, bbox.height)
            pen = QPen(colors[region.ocr_status], 2)
            pen.setCosmetic(True)
            item.setPen(pen)
            item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
            item.setData(0, region.id)
            item.setToolTip(
                f"{region.id}\n{region.orientation.value} / {region.ocr_status.value}\n"
                f"{region.source_text or '尚无 OCR 文本'}"
            )
            item.setZValue(2)
            self._scene.addItem(item)
            label = QGraphicsSimpleTextItem(str(index), item)
            label.setBrush(QBrush(colors[region.ocr_status]))
            label.setPos(2, 2)
            label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            self._region_items[region.id] = item
        if selected_id is not None:
            self.select_region(selected_id)

    def select_region(self, region_id: str) -> None:
        item = self._region_items.get(region_id)
        if item is None:
            return
        self._scene.blockSignals(True)
        self._scene.clearSelection()
        item.setSelected(True)
        self._scene.blockSignals(False)
        self.ensureVisible(item, 24, 24)

    def _selection_changed(self) -> None:
        for item in self._scene.selectedItems():
            region_id = item.data(0)
            if region_id:
                self.region_selected.emit(str(region_id))
                return

    def fit_image(self) -> None:
        if self._has_image:
            self.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.fit_image()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if not self._has_image:
            return super().wheelEvent(event)
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        current = self.transform().m11()
        if (factor > 1 and current < 20) or (factor < 1 and current > 0.03):
            self.scale(factor, factor)
