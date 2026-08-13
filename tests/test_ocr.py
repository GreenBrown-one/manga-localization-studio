from __future__ import annotations

from pathlib import Path

import numpy as np
from conftest import write_png

from manga_localization_studio.adapters.contracts import (
    AdapterInfo,
    AdapterKind,
    OCRRequest,
    OCRResult,
)
from manga_localization_studio.adapters.registry import AdapterRegistry
from manga_localization_studio.errors import OCRError
from manga_localization_studio.models import (
    BoundingBox,
    ImageSize,
    OCRStatus,
    Page,
    ProcessingStatus,
    TextRegion,
)
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.workflow import ProjectWorkflow


class FakeOCR:
    def __init__(self, adapter_id: str, text: str, *, fail: bool = False):
        self._info = AdapterInfo(
            id=adapter_id,
            name=adapter_id,
            kind=AdapterKind.OCR,
            version="test-1",
            description="test adapter",
            license="MIT",
        )
        self.text = text
        self.fail = fail

    @property
    def info(self) -> AdapterInfo:
        return self._info

    def recognize(self, request: OCRRequest) -> OCRResult:
        if self.fail:
            raise OCRError(f"deliberate failure for {request.region_id}")
        return OCRResult(text=self.text, confidence=0.93)


def _ocr_workflow(tmp_path: Path) -> tuple[ProjectDocument, ProjectWorkflow, str, str]:
    source_path = tmp_path / "original" / "001.png"
    write_png(source_path, np.full((120, 160), 255, dtype=np.uint8))
    region = TextRegion(
        id="page_test_region_0001",
        source_bbox=BoundingBox(x1=10, y1=15, x2=100, y2=95),
        detection_confidence=0.9,
        detection_status=ProcessingStatus.SUCCESS,
    )
    page = Page(
        id="page_test",
        source_path="original/001.png",
        source_size=ImageSize(width=160, height=120),
        regions=[region],
        next_region_index=2,
    )
    document = ProjectDocument.create(tmp_path / "project.json", "OCR")
    document.project.pages = [page]
    document.save()
    registry = AdapterRegistry()
    registry.register_ocr(FakeOCR("primary", "テスト").info, lambda: FakeOCR("primary", "テスト"))
    registry.register_ocr(FakeOCR("other", "別の文").info, lambda: FakeOCR("other", "別の文"))
    registry.register_ocr(
        FakeOCR("broken", "", fail=True).info,
        lambda: FakeOCR("broken", "", fail=True),
    )
    return document, ProjectWorkflow(document, registry), page.id, region.id


def test_ocr_is_cached_cross_checked_and_manually_protected(tmp_path: Path) -> None:
    document, workflow, page_id, region_id = _ocr_workflow(tmp_path)
    status = workflow.recognize_region(page_id, region_id, adapter_id="primary")
    assert status is OCRStatus.OK
    region = document.project.page_by_id(page_id).region_by_id(region_id)
    assert region.source_text == "テスト"
    input_hash = region.ocr_input_hash

    status = workflow.recognize_region(page_id, region_id, adapter_id="primary")
    assert status is OCRStatus.OK
    assert region.ocr_input_hash == input_hash

    status = workflow.recognize_region(
        page_id,
        region_id,
        adapter_id="primary",
        cross_check_adapter_id="other",
        force=True,
    )
    assert status is OCRStatus.REVIEW_REQUIRED
    assert region.cross_check_text == "別の文"

    document.project.settings.cross_check_ocr_adapter_id = "other"
    status = workflow.recognize_region(
        page_id,
        region_id,
        adapter_id="primary",
        cross_check_adapter_id=None,
        force=True,
    )
    assert status is OCRStatus.OK
    assert region.cross_check_adapter_id is None
    assert document.project.settings.cross_check_ocr_adapter_id is None

    workflow.set_region_text(page_id, region_id, "人が確認した文")
    assert region.ocr_status is OCRStatus.MANUAL_CONFIRMED
    assert not any(warning.startswith("OCR:") for warning in region.warnings)
    workflow.recognize_region(page_id, region_id, adapter_id="primary")
    assert region.source_text == "人が確認した文"


def test_ocr_adapter_failure_is_persisted_per_region(tmp_path: Path) -> None:
    document, workflow, page_id, region_id = _ocr_workflow(tmp_path)
    status = workflow.recognize_region(page_id, region_id, adapter_id="broken", force=True)
    region = document.project.page_by_id(page_id).region_by_id(region_id)
    assert status is OCRStatus.FAILED
    assert region.ocr_status is OCRStatus.FAILED
    assert any("deliberate failure" in warning for warning in region.warnings)
