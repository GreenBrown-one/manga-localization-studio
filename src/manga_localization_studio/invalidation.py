"""Shared downstream invalidation rules for inspectable M2 state."""

from __future__ import annotations

from .models import OCRStatus, Page, ProcessingStatus, utc_now


def invalidate_m2(page: Page, reason: str) -> None:
    """Retain region data while making stale geometry and automatic OCR explicit."""

    page.detection_run = None
    page.ocr_run = None
    detection_warning = f"Detection: upstream changed ({reason}); rerun detection"
    ocr_warning = "OCR: upstream geometry changed; retained text must be checked"
    for region in page.active_regions():
        region.detection_status = ProcessingStatus.NEEDS_REVIEW
        region.ocr_input_hash = None
        if region.ocr_status is not OCRStatus.MANUAL_CONFIRMED:
            region.ocr_status = OCRStatus.WARNING if region.source_text else OCRStatus.PENDING
        region.warnings = [
            warning
            for warning in region.warnings
            if not warning.startswith("Detection: upstream changed (")
        ]
        region.warnings.append(detection_warning)
        if region.source_text and ocr_warning not in region.warnings:
            region.warnings.append(ocr_warning)
        region.updated_at = utc_now()
