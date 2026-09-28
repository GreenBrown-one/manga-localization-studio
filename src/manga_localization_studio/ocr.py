"""Provider-neutral OCR orchestration, cross-checking and manual confirmation."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

import cv2

from .adapters.contracts import OCRAdapter, OCRRequest
from .cache import stable_hash
from .errors import OCRError
from .imaging import read_image
from .invalidation import invalidate_translation
from .models import OCRRunRecord, OCRStatus, ProcessingStatus, TextRegion, utc_now
from .persistence import ProjectDocument


@dataclass(frozen=True, slots=True)
class RegionOCRResult:
    page_id: str
    region_id: str
    status: OCRStatus
    cached: bool = False
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PageOCRSummary:
    page_id: str
    attempted: int
    ok: int
    warnings: int
    review_required: int
    failed: int
    cached: int


def _normalise_for_comparison(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def _similarity(left: str, right: str) -> float:
    return SequenceMatcher(
        None, _normalise_for_comparison(left), _normalise_for_comparison(right)
    ).ratio()


def _crop_hash(
    crop,
    region: TextRegion,
    primary: OCRAdapter,
    secondary: OCRAdapter | None,
    threshold: float,
) -> str:
    return stable_hash(
        crop,
        region.source_bbox.model_dump(mode="json"),
        region.orientation.value,
        primary.info.id,
        primary.info.version,
        None if secondary is None else secondary.info.id,
        None if secondary is None else secondary.info.version,
        threshold,
    )


def recognize_region(
    document: ProjectDocument,
    page_id: str,
    region_id: str,
    primary: OCRAdapter,
    *,
    secondary: OCRAdapter | None = None,
    force: bool = False,
) -> RegionOCRResult:
    page = document.project.page_by_id(page_id)
    region = page.region_by_id(region_id)
    if not region.active:
        raise OCRError(f"Region {region_id} is archived and cannot be recognised")
    if not force and region.ocr_status is OCRStatus.MANUAL_CONFIRMED:
        return RegionOCRResult(page_id, region_id, region.ocr_status, cached=True)

    warnings: list[str] = []
    fingerprint = ""
    try:
        source_path = document.resolve_path(page.source_path)
        if source_path is None:
            raise OCRError(f"Page {page_id} has no source image")
        source = read_image(source_path, cv2.IMREAD_COLOR)
        bbox = region.source_bbox
        crop = source[bbox.y1 : bbox.y2, bbox.x1 : bbox.x2]
        if crop.size == 0:
            raise OCRError(f"Region {region_id} has an empty source crop")

        threshold = document.project.settings.ocr_cross_check_threshold
        fingerprint = _crop_hash(crop, region, primary, secondary, threshold)
        if (
            not force
            and region.ocr_input_hash == fingerprint
            and region.ocr_adapter_id == primary.info.id
            and region.ocr_status not in {OCRStatus.PENDING, OCRStatus.FAILED}
        ):
            return RegionOCRResult(page_id, region_id, region.ocr_status, cached=True)

        request = OCRRequest(
            image=crop,
            region_id=region.id,
            orientation=region.orientation,
            settings={},
        )
        result = primary.recognize(request)
        warnings.extend(result.warnings)
        cross_text = None
        if secondary is not None:
            cross_result = secondary.recognize(request)
            cross_text = cross_result.text.strip()
            warnings.extend(f"Cross-check: {item}" for item in cross_result.warnings)
            agreement = _similarity(result.text, cross_text)
            if agreement < threshold:
                warnings.append(f"OCR cross-check disagreement ({agreement:.0%} < {threshold:.0%})")

        text = result.text.strip()
        if not text:
            status = OCRStatus.REVIEW_REQUIRED
        elif any(item.startswith("OCR cross-check disagreement") for item in warnings):
            status = OCRStatus.REVIEW_REQUIRED
        elif result.confidence is not None and result.confidence < 0.5:
            warnings.append(f"Low OCR confidence: {result.confidence:.0%}")
            status = OCRStatus.WARNING
        elif warnings:
            status = OCRStatus.WARNING
        else:
            status = OCRStatus.OK

        if text != region.source_text:
            invalidate_translation(region, "OCR text changed")
        region.source_text = text
        region.ocr_status = status
        region.ocr_adapter_id = primary.info.id
        region.ocr_adapter_version = primary.info.version
        region.ocr_input_hash = fingerprint
        region.ocr_confidence = result.confidence
        region.cross_check_adapter_id = None if secondary is None else secondary.info.id
        region.cross_check_text = cross_text
        region.warnings = [item for item in region.warnings if not item.startswith("OCR:")]
        region.warnings.extend(f"OCR: {warning}" for warning in warnings)
        region.updated_at = utc_now()
        document.save()
        return RegionOCRResult(page_id, region_id, status)
    except Exception as exc:
        if not fingerprint:
            fingerprint = stable_hash(region.id, primary.info.id, primary.info.version, str(exc))
        region.ocr_status = OCRStatus.FAILED
        region.ocr_adapter_id = primary.info.id
        region.ocr_adapter_version = primary.info.version
        region.ocr_input_hash = fingerprint
        region.warnings = [item for item in region.warnings if not item.startswith("OCR:")]
        region.warnings.append(f"OCR: {exc}")
        region.updated_at = utc_now()
        document.save()
        return RegionOCRResult(page_id, region_id, OCRStatus.FAILED, error=str(exc))


def recognize_page(
    document: ProjectDocument,
    page_id: str,
    primary: OCRAdapter,
    *,
    secondary: OCRAdapter | None = None,
    force: bool = False,
) -> PageOCRSummary:
    page = document.project.page_by_id(page_id)
    counts = {
        "ok": 0,
        "warnings": 0,
        "review_required": 0,
        "failed": 0,
        "cached": 0,
    }
    active_regions = page.active_regions()
    for region in active_regions:
        result = recognize_region(
            document,
            page_id,
            region.id,
            primary,
            secondary=secondary,
            force=force,
        )
        if result.cached:
            counts["cached"] += 1
        if result.status in {OCRStatus.OK, OCRStatus.MANUAL_CONFIRMED}:
            counts["ok"] += 1
        elif result.status is OCRStatus.WARNING:
            counts["warnings"] += 1
        elif result.status is OCRStatus.REVIEW_REQUIRED:
            counts["review_required"] += 1
        elif result.status is OCRStatus.FAILED:
            counts["failed"] += 1

    if not active_regions or counts["review_required"]:
        page_status = ProcessingStatus.NEEDS_REVIEW
    elif counts["failed"] and counts["failed"] == len(active_regions):
        page_status = ProcessingStatus.FAILED
    elif counts["failed"] or counts["warnings"]:
        page_status = ProcessingStatus.WARNING
    else:
        page_status = ProcessingStatus.SUCCESS
    page.ocr_run = OCRRunRecord(
        adapter_id=primary.info.id,
        adapter_version=primary.info.version,
        cross_check_adapter_id=None if secondary is None else secondary.info.id,
        status=page_status,
        attempted=len(active_regions),
        **counts,
    )
    document.save()
    return PageOCRSummary(page_id=page.id, attempted=len(active_regions), **counts)


def set_region_text(
    document: ProjectDocument,
    page_id: str,
    region_id: str,
    text: str,
    *,
    confirmed: bool = True,
    save: bool = True,
) -> None:
    region = document.project.page_by_id(page_id).region_by_id(region_id)
    cleaned = text.strip()
    if cleaned != region.source_text:
        invalidate_translation(region, "source text edited")
    region.source_text = cleaned
    region.ocr_status = OCRStatus.MANUAL_CONFIRMED if confirmed else OCRStatus.WARNING
    region.ocr_input_hash = None
    region.updated_at = utc_now()
    region.warnings = [item for item in region.warnings if not item.startswith(("Manual:", "OCR:"))]
    if confirmed:
        region.warnings.append("Manual: source text was reviewed and confirmed")
    if save:
        document.save()
