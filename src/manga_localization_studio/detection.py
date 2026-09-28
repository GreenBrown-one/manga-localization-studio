"""Provider-neutral detection orchestration, cache and permanent-ID reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor

import cv2
import numpy as np

from .adapters.contracts import DetectionProposal, DetectionRequest, TextDetectorAdapter
from .cache import file_sha256, stable_hash, write_png_atomic
from .errors import DetectionError, RegistrationError
from .imaging import read_image
from .invalidation import invalidate_downstream
from .models import (
    BoundingBox,
    DetectionRunRecord,
    OCRStatus,
    Page,
    ProcessingStatus,
    TextRegion,
    utc_now,
)
from .persistence import ProjectDocument
from .registration import transform_bbox


@dataclass(frozen=True, slots=True)
class PageDetectionResult:
    page_id: str
    status: ProcessingStatus
    active_regions: int
    archived_regions: int
    cached: bool = False


def _input_hash(
    document: ProjectDocument,
    page: Page,
    adapter: TextDetectorAdapter,
    settings: dict[str, int | float | bool],
) -> str:
    source_path = document.resolve_path(page.source_path)
    clean_path = document.resolve_path(page.clean_path)
    if source_path is None or clean_path is None or page.registration is None:
        raise DetectionError(f"Page {page.id} must be paired and registered before detection")
    return stable_hash(
        file_sha256(source_path),
        file_sha256(clean_path),
        page.registration.matrix,
        adapter.info.id,
        adapter.info.version,
        settings,
    )


def _aligned_images(
    document: ProjectDocument, page: Page
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    source_path = document.resolve_path(page.source_path)
    clean_path = document.resolve_path(page.clean_path)
    if source_path is None or clean_path is None or page.registration is None:
        raise DetectionError(f"Page {page.id} must be paired and registered before detection")
    source = read_image(source_path, cv2.IMREAD_COLOR)
    clean = read_image(clean_path, cv2.IMREAD_COLOR)
    try:
        inverse = np.linalg.inv(np.asarray(page.registration.matrix, dtype=np.float64))
    except np.linalg.LinAlgError as exc:
        raise RegistrationError(f"Page {page.id} has a singular registration matrix") from exc
    height, width = source.shape[:2]
    aligned = cv2.warpPerspective(
        clean,
        inverse,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    clean_valid = np.full(clean.shape[:2], 255, dtype=np.uint8)
    valid = cv2.warpPerspective(
        clean_valid,
        inverse,
        (width, height),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    return source, aligned, valid


def _iou(left: BoundingBox, right: BoundingBox) -> float:
    x1 = max(left.x1, right.x1)
    y1 = max(left.y1, right.y1)
    x2 = min(left.x2, right.x2)
    y2 = min(left.y2, right.y2)
    intersection = max(0, x2 - x1) * max(0, y2 - y1)
    union = left.area + right.area - intersection
    return 0.0 if union <= 0 else intersection / union


def _validated_bbox(
    proposal: DetectionProposal, source_width: int, source_height: int
) -> BoundingBox:
    x1, y1, x2, y2 = proposal.bbox
    x1 = max(0, min(source_width - 1, int(x1)))
    y1 = max(0, min(source_height - 1, int(y1)))
    x2 = max(x1 + 1, min(source_width, int(x2)))
    y2 = max(y1 + 1, min(source_height, int(y2)))
    return BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2)


def _clean_bbox(page: Page, source_bbox: BoundingBox) -> BoundingBox | None:
    if page.registration is None:
        return None
    mapped = transform_bbox(
        page.registration.matrix,
        tuple(float(value) for value in source_bbox.as_tuple()),
        clip_size=page.registration.clean_size,
    )
    x1, y1, x2, y2 = mapped
    left = max(0, floor(x1))
    top = max(0, floor(y1))
    right = min(page.registration.clean_size.width, ceil(x2))
    bottom = min(page.registration.clean_size.height, ceil(y2))
    if right <= left or bottom <= top:
        return None
    return BoundingBox(x1=left, y1=top, x2=right, y2=bottom)


def _matching_pairs(
    old_regions: list[TextRegion],
    new_boxes: list[BoundingBox],
    threshold: float,
) -> dict[int, int]:
    candidates = sorted(
        (
            (_iou(region.source_bbox, box), old_index, new_index)
            for old_index, region in enumerate(old_regions)
            for new_index, box in enumerate(new_boxes)
        ),
        reverse=True,
    )
    matches: dict[int, int] = {}
    used_old: set[int] = set()
    used_new: set[int] = set()
    for overlap, old_index, new_index in candidates:
        if overlap < threshold:
            break
        if old_index in used_old or new_index in used_new:
            continue
        matches[new_index] = old_index
        used_old.add(old_index)
        used_new.add(new_index)
    return matches


def _save_mask(
    document: ProjectDocument,
    page: Page,
    region_id: str,
    bbox: BoundingBox,
    proposal: DetectionProposal,
    input_hash: str,
) -> str:
    if proposal.mask.shape[:2] != (page.source_size.height, page.source_size.width):
        raise DetectionError(f"Detector mask for {region_id} does not match the source page")
    local = proposal.mask[bbox.y1 : bbox.y2, bbox.x1 : bbox.x2]
    mask_hash = stable_hash(local, bbox.model_dump(mode="json"))[:12]
    filename = f"{region_id}-{input_hash[:12]}-{mask_hash}.png"
    target = document.root / "cache" / "detection" / page.id / filename
    write_png_atomic(target, local)
    return document.store_path(target)


def _reconcile(
    document: ProjectDocument,
    page: Page,
    proposals: list[DetectionProposal],
    adapter: TextDetectorAdapter,
    input_hash: str,
    match_iou: float,
) -> tuple[int, int]:
    boxes = [
        _validated_bbox(proposal, page.source_size.width, page.source_size.height)
        for proposal in proposals
    ]
    active_old = [region for region in page.regions if region.active]
    matches = _matching_pairs(active_old, boxes, match_iou)
    matched_old_indices = set(matches.values())

    for old_index, region in enumerate(active_old):
        if old_index in matched_old_indices:
            continue
        region.active = False
        region.detection_status = ProcessingStatus.NEEDS_REVIEW
        region.updated_at = utc_now()
        region.warnings = [item for item in region.warnings if not item.startswith("Detection:")]
        region.warnings.append(
            "Detection: region was not found by the latest run; retained as archived"
        )

    for new_index, (proposal, box) in enumerate(zip(proposals, boxes, strict=True)):
        if new_index in matches:
            region = active_old[matches[new_index]]
            detection_changed = (
                region.source_bbox != box
                or region.orientation != proposal.orientation
                or region.detection_input_hash != input_hash
            )
            region.source_bbox = box
            region.clean_bbox = _clean_bbox(page, box)
            region.active = True
            if detection_changed:
                region.ocr_input_hash = None
                if region.ocr_status is not OCRStatus.MANUAL_CONFIRMED:
                    region.ocr_status = (
                        OCRStatus.WARNING if region.source_text else OCRStatus.PENDING
                    )
                    warning = (
                        "OCR: detector input changed; retained text should be checked or rerun"
                    )
                    if region.source_text and warning not in region.warnings:
                        region.warnings.append(warning)
                elif not any(
                    item == "OCR: detector input changed; manually confirmed text was retained"
                    for item in region.warnings
                ):
                    region.warnings.append(
                        "OCR: detector input changed; manually confirmed text was retained"
                    )
        else:
            region = TextRegion(
                id=page.allocate_region_id(),
                source_bbox=box,
                clean_bbox=_clean_bbox(page, box),
            )
            page.regions.append(region)

        region.mask_path = _save_mask(
            document,
            page,
            region.id,
            box,
            proposal,
            input_hash,
        )
        region.orientation = proposal.orientation
        region.orientation_confidence = proposal.orientation_confidence
        region.detection_confidence = proposal.confidence
        region.detection_status = (
            ProcessingStatus.WARNING if proposal.warnings else ProcessingStatus.SUCCESS
        )
        region.detector_id = adapter.info.id
        region.detector_version = adapter.info.version
        region.detection_input_hash = input_hash
        region.updated_at = utc_now()
        region.warnings = [item for item in region.warnings if not item.startswith("Detection:")]
        region.warnings.extend(f"Detection: {warning}" for warning in proposal.warnings)

    active_count = len(proposals)
    archived_count = sum(not region.active for region in page.regions)
    return active_count, archived_count


def detect_page(
    document: ProjectDocument,
    page_id: str,
    adapter: TextDetectorAdapter,
    *,
    force: bool = False,
) -> PageDetectionResult:
    page = document.project.page_by_id(page_id)
    page_before = page.model_copy(deep=True)
    settings = document.project.settings
    adapter_settings: dict[str, int | float | bool] = {
        "diff_threshold": settings.detection_diff_threshold,
        "min_component_area": settings.detection_min_component_area,
        "min_region_area": settings.detection_min_region_area,
        "grouping_gap": settings.detection_grouping_gap,
        "padding": settings.detection_padding,
    }
    fingerprint = ""
    try:
        fingerprint = _input_hash(document, page, adapter, adapter_settings)
        if (
            not force
            and page.detection_run is not None
            and page.detection_run.input_hash == fingerprint
            and page.detection_run.adapter_id == adapter.info.id
        ):
            return PageDetectionResult(
                page_id=page.id,
                status=page.detection_run.status,
                active_regions=len(page.active_regions()),
                archived_regions=sum(not region.active for region in page.regions),
                cached=True,
            )
        source, clean, valid = _aligned_images(document, page)
        proposals = adapter.detect(
            DetectionRequest(
                source_image=source,
                clean_image_in_source_space=clean,
                valid_mask=valid,
                settings=adapter_settings,
            )
        )
        active_count, archived_count = _reconcile(
            document,
            page,
            proposals,
            adapter,
            fingerprint,
            settings.detection_match_iou,
        )
        def region_signature(item: TextRegion) -> tuple:
            return (
                item.id,
                item.active,
                item.source_bbox.as_tuple(),
                None if item.clean_bbox is None else item.clean_bbox.as_tuple(),
                item.orientation,
                item.detection_input_hash,
            )

        if (
            page_before.detection_run is None
            or page_before.detection_run.input_hash != fingerprint
            or [region_signature(item) for item in page_before.regions]
            != [region_signature(item) for item in page.regions]
        ):
            invalidate_downstream(page, "detection changed")
        warnings = [] if proposals else ["No text regions were detected; review this page"]
        status = ProcessingStatus.SUCCESS if proposals else ProcessingStatus.NEEDS_REVIEW
        page.detection_run = DetectionRunRecord(
            adapter_id=adapter.info.id,
            adapter_version=adapter.info.version,
            input_hash=fingerprint,
            status=status,
            region_count=active_count,
            warnings=warnings,
        )
        page.warnings = [item for item in page.warnings if not item.startswith("Detection:")]
        page.warnings.extend(f"Detection: {warning}" for warning in warnings)
        document.save()
        return PageDetectionResult(page.id, status, active_count, archived_count)
    except Exception as exc:
        # A detector proposal or cache write can fail after earlier proposals were
        # reconciled. Restore all page-owned M2 state before recording the failed run.
        page.panels = page_before.panels
        page.bubbles = page_before.bubbles
        page.regions = page_before.regions
        page.reading_order = page_before.reading_order
        page.structure_input_hash = page_before.structure_input_hash
        page.next_region_index = page_before.next_region_index
        page.ocr_run = page_before.ocr_run
        page.warnings = page_before.warnings
        if not fingerprint:
            fingerprint = stable_hash(page.id, adapter.info.id, adapter.info.version, str(exc))
        page.detection_run = DetectionRunRecord(
            adapter_id=adapter.info.id,
            adapter_version=adapter.info.version,
            input_hash=fingerprint,
            status=ProcessingStatus.FAILED,
            region_count=len(page.active_regions()),
            warnings=[str(exc)],
        )
        page.warnings = [item for item in page.warnings if not item.startswith("Detection:")]
        page.warnings.append(f"Detection: {exc}")
        document.save()
        raise DetectionError(f"Detection failed for {page.id}: {exc}") from exc
