from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import write_png

from manga_localization_studio.errors import DetectionError
from manga_localization_studio.models import (
    ImageSize,
    PairingMethod,
    ProcessingStatus,
    RegistrationMethod,
    RegistrationRecord,
    TransformKind,
)
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.workflow import ProjectWorkflow


def _m2_project(tmp_path: Path) -> tuple[ProjectDocument, ProjectWorkflow]:
    clean = np.full((500, 400), 242, dtype=np.uint8)
    cv2.ellipse(clean, (285, 150), (80, 105), 0, 0, 360, 255, -1)
    cv2.ellipse(clean, (285, 150), (80, 105), 0, 0, 360, 30, 3)
    source = clean.copy()
    for column in range(3):
        x = 260 + column * 22
        for row in range(4):
            y = 95 + row * 32
            cv2.line(source, (x, y), (x, y + 19), 15, 5)
            cv2.line(source, (x - 6, y + 8), (x + 7, y + 8), 15, 3)

    original_dir = tmp_path / "original"
    clean_dir = tmp_path / "clean"
    write_png(original_dir / "001.png", source)
    write_png(clean_dir / "001.png", clean)
    document = ProjectDocument.create(tmp_path / "project.json", "M2 detection")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original_dir)
    workflow.load_clean(clean_dir)
    workflow.pair()
    page = document.project.pages[0]
    page.registration = RegistrationRecord(
        method=RegistrationMethod.SIFT,
        transform_kind=TransformKind.AFFINE,
        matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        source_size=ImageSize(width=400, height=500),
        clean_size=ImageSize(width=400, height=500),
        match_count=20,
        inlier_count=20,
        median_reprojection_error=0.0,
        status=ProcessingStatus.SUCCESS,
    )
    page.pairing_method = PairingMethod.FILENAME
    document.save()
    return document, workflow


def test_difference_detection_persists_mask_and_stable_region_id(tmp_path: Path) -> None:
    document, workflow = _m2_project(tmp_path)
    first = workflow.detect_page(document.project.pages[0].id)
    assert first.active_regions == 1
    region = document.project.pages[0].active_regions()[0]
    original_id = region.id
    assert region.source_bbox.x1 <= 260
    assert region.source_bbox.x2 >= 304
    assert region.orientation.value == "vertical"
    assert region.mask_path is not None
    assert document.resolve_path(region.mask_path).is_file()

    cached = workflow.detect_page(document.project.pages[0].id)
    assert cached.cached
    rerun = workflow.detect_page(document.project.pages[0].id, force=True)
    assert not rerun.cached
    assert document.project.pages[0].active_regions()[0].id == original_id


def test_detection_failure_is_recorded_without_deleting_old_regions(tmp_path: Path) -> None:
    document, workflow = _m2_project(tmp_path)
    page = document.project.pages[0]
    workflow.detect_page(page.id)
    old_ids = [region.id for region in page.regions]
    page.registration = None
    document.save()

    summary = workflow.detect_all(force=True)
    assert summary.failed == 1
    assert [region.id for region in page.regions] == old_ids
    assert page.detection_run is not None
    assert page.detection_run.status is ProcessingStatus.FAILED


def test_changed_detection_input_marks_existing_ocr_for_review(tmp_path: Path) -> None:
    document, workflow = _m2_project(tmp_path)
    page = document.project.pages[0]
    workflow.detect_page(page.id)
    region = page.active_regions()[0]
    region.source_text = "以前の文字"
    region.ocr_status = "ok"
    region.ocr_input_hash = "old-ocr"
    region.detection_input_hash = "different-detector-input"
    document.save()

    workflow.detect_page(page.id, force=True)

    assert region.ocr_status.value == "warning"
    assert region.ocr_input_hash is None
    assert any("detector input changed" in warning for warning in region.warnings)


def test_failed_mask_write_rolls_back_all_region_mutations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, workflow = _m2_project(tmp_path)
    page = document.project.pages[0]
    workflow.detect_page(page.id)
    before = [region.model_dump(mode="json") for region in page.regions]

    def fail_write(*_args, **_kwargs) -> None:
        raise OSError("deliberate cache failure")

    monkeypatch.setattr("manga_localization_studio.detection.write_png_atomic", fail_write)
    with pytest.raises(DetectionError, match="deliberate cache failure"):
        workflow.detect_page(page.id, force=True)

    assert [region.model_dump(mode="json") for region in page.regions] == before
    assert page.detection_run is not None
    assert page.detection_run.status is ProcessingStatus.FAILED
