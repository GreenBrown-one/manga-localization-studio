"""Shared downstream invalidation rules for inspectable M2 state."""

from __future__ import annotations

from .models import OCRStatus, Page, ProcessingStatus, TextRegion, TranslationStatus, utc_now


def invalidate_translation(region: TextRegion, reason: str) -> None:
    """Keep editable text while making a stale translation and layout visible."""

    if region.translation is not None:
        region.translation.input_hash = None
        region.translation.status = (
            TranslationStatus.REVIEW_REQUIRED
            if region.translation.text
            else TranslationStatus.PENDING
        )
        warning = f"Translation: upstream changed ({reason}); review or translate again"
        if warning not in region.translation.warnings:
            region.translation.warnings.append(warning)
        region.translation.updated_at = utc_now()
    region.layout = None


def invalidate_downstream(page: Page, reason: str) -> None:
    """Discard computed geometry and layout after M2 inputs change."""

    page.reading_order = []
    for region in page.regions:
        region.panel_id = None
        region.bubble_id = None
        region.reading_order_index = None
        invalidate_translation(region, reason)
    page.bubbles = []
    page.panels = []
    page.structure_input_hash = None


def invalidate_m2(page: Page, reason: str) -> None:
    """Retain region data while making stale geometry and automatic OCR explicit."""

    page.detection_run = None
    page.ocr_run = None
    invalidate_downstream(page, reason)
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
