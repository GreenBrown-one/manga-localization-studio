from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtGui import QUndoCommand

from ..models import Page, TextRegion
from ..ocr import set_region_text
from ..pairing import manual_pair
from ..persistence import ProjectDocument


class ManualPairCommand(QUndoCommand):
    def __init__(
        self,
        document: ProjectDocument,
        page_id: str,
        clean_path: Path,
        on_change: Callable[[], None],
    ):
        super().__init__("人工修正页面配对")
        self.document = document
        self.page_id = page_id
        self.clean_path = clean_path
        self.on_change = on_change
        self.before = document.project.page_by_id(page_id).model_dump(mode="json")
        self.after: dict | None = None

    def _restore(self, snapshot: dict) -> None:
        restored = Page.model_validate(snapshot)
        for index, page in enumerate(self.document.project.pages):
            if page.id == self.page_id:
                self.document.project.pages[index] = restored
                break

    def redo(self) -> None:
        if self.after is None:
            manual_pair(self.document, self.page_id, self.clean_path)
            self.after = self.document.project.page_by_id(self.page_id).model_dump(mode="json")
        else:
            self._restore(self.after)
        self.document.save()
        self.on_change()

    def undo(self) -> None:
        self._restore(self.before)
        self.document.save()
        self.on_change()


class EditRegionTextCommand(QUndoCommand):
    def __init__(
        self,
        document: ProjectDocument,
        page_id: str,
        region_id: str,
        text: str,
        on_change: Callable[[], None],
    ):
        super().__init__("校对并确认日文 OCR 文本")
        self.document = document
        self.page_id = page_id
        self.region_id = region_id
        self.text = text
        self.on_change = on_change
        self.before = (
            document.project.page_by_id(page_id).region_by_id(region_id).model_dump(mode="json")
        )
        self.after: dict | None = None

    def _restore(self, snapshot: dict) -> None:
        restored = TextRegion.model_validate(snapshot)
        page = self.document.project.page_by_id(self.page_id)
        for index, region in enumerate(page.regions):
            if region.id == self.region_id:
                page.regions[index] = restored
                break

    def redo(self) -> None:
        if self.after is None:
            set_region_text(
                self.document,
                self.page_id,
                self.region_id,
                self.text,
                confirmed=True,
            )
            self.after = (
                self.document.project.page_by_id(self.page_id)
                .region_by_id(self.region_id)
                .model_dump(mode="json")
            )
        else:
            self._restore(self.after)
            self.document.save()
        self.on_change()

    def undo(self) -> None:
        self._restore(self.before)
        self.document.save()
        self.on_change()
