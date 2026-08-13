"""Lazy adapter for the Apache-2.0 manga-ocr package."""

from __future__ import annotations

from importlib import metadata, util

import cv2
from PIL import Image

from ...errors import OCRError
from ..contracts import AdapterInfo, AdapterKind, OCRRequest, OCRResult


def _installed_version() -> str:
    try:
        return metadata.version("manga-ocr")
    except metadata.PackageNotFoundError:
        return "not-installed"


INFO = AdapterInfo(
    id="manga_ocr",
    name="Manga OCR",
    kind=AdapterKind.OCR,
    version=_installed_version(),
    description="Japanese manga OCR with horizontal, vertical, furigana and multi-line support.",
    license="Apache-2.0",
    homepage="https://github.com/kha-white/manga-ocr",
    install_hint='Install the full OCR extra: pip install -e ".[ocr]"',
)


def manga_ocr_availability() -> tuple[bool, str | None]:
    if util.find_spec("manga_ocr") is None:
        return False, "Python package manga-ocr is not installed"
    return True, None


class MangaOCRAdapter:
    def __init__(self) -> None:
        self._engine = None

    @property
    def info(self) -> AdapterInfo:
        if INFO.version == "not-installed":
            return INFO
        return INFO

    def _load_engine(self):
        if self._engine is None:
            try:
                from manga_ocr import MangaOcr

                self._engine = MangaOcr()
            except Exception as exc:
                raise OCRError(f"Manga OCR could not initialise: {exc}") from exc
        return self._engine

    def recognize(self, request: OCRRequest) -> OCRResult:
        if request.image.size == 0:
            raise OCRError(f"Region {request.region_id} has an empty image crop")
        if request.image.ndim == 2:
            pil_image = Image.fromarray(request.image)
        else:
            rgb = cv2.cvtColor(request.image, cv2.COLOR_BGR2RGB)
            pil_image = Image.fromarray(rgb)
        try:
            text = str(self._load_engine()(pil_image)).strip()
        except OCRError:
            raise
        except Exception as exc:
            raise OCRError(f"Manga OCR failed for {request.region_id}: {exc}") from exc
        warnings = () if text else ("OCR returned no text",)
        return OCRResult(text=text, confidence=None, warnings=warnings)
