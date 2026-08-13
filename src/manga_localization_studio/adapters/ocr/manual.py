"""Honest no-model fallback for manual source-text entry."""

from __future__ import annotations

from ..contracts import AdapterInfo, AdapterKind, OCRRequest, OCRResult

INFO = AdapterInfo(
    id="manual_entry",
    name="人工录入（不自动识别）",
    kind=AdapterKind.OCR,
    version="1.0",
    description="Creates a review-required result for manual transcription.",
    license="MIT",
    homepage="https://github.com/GreenBrown-one/manga-localization-studio",
)


class ManualEntryOCR:
    @property
    def info(self) -> AdapterInfo:
        return INFO

    def recognize(self, request: OCRRequest) -> OCRResult:
        return OCRResult(
            text="",
            warnings=(f"{request.region_id}: requires manual source-text entry",),
            metadata={"manual": True},
        )
