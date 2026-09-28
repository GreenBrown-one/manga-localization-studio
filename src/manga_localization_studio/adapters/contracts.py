"""Small, provider-neutral contracts implemented by M2 adapters."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

import numpy as np

from ..models import TextOrientation


class AdapterKind(StrEnum):
    DETECTOR = "detector"
    OCR = "ocr"
    TRANSLATOR = "translator"


@dataclass(frozen=True, slots=True)
class AdapterInfo:
    id: str
    name: str
    kind: AdapterKind
    version: str
    description: str
    license: str
    homepage: str | None = None
    install_hint: str | None = None


@dataclass(frozen=True, slots=True)
class DetectionRequest:
    source_image: np.ndarray
    clean_image_in_source_space: np.ndarray
    valid_mask: np.ndarray
    settings: Mapping[str, int | float | bool]


@dataclass(frozen=True, slots=True)
class DetectionProposal:
    bbox: tuple[int, int, int, int]
    mask: np.ndarray
    confidence: float
    orientation: TextOrientation
    orientation_confidence: float
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OCRRequest:
    image: np.ndarray
    region_id: str
    orientation: TextOrientation
    settings: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OCRResult:
    text: str
    confidence: float | None = None
    warnings: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


class TextDetectorAdapter(Protocol):
    @property
    def info(self) -> AdapterInfo: ...

    def detect(self, request: DetectionRequest) -> list[DetectionProposal]: ...


class OCRAdapter(Protocol):
    @property
    def info(self) -> AdapterInfo: ...

    def recognize(self, request: OCRRequest) -> OCRResult: ...


@dataclass(frozen=True, slots=True)
class TranslationItem:
    region_id: str
    source_text: str


@dataclass(frozen=True, slots=True)
class TranslationRequest:
    """Only text and bounded context cross the translator boundary; never images."""

    model: str
    base_url: str
    items: tuple[TranslationItem, ...]
    context: Mapping[str, Any] = field(default_factory=dict)
    source_language: str = "ja"
    target_language: str = "zh-Hans"


@dataclass(frozen=True, slots=True)
class TranslatedItem:
    region_id: str
    text: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TranslationBatchResult:
    items: tuple[TranslatedItem, ...]


class TranslationAdapter(Protocol):
    @property
    def info(self) -> AdapterInfo: ...

    def translate(self, request: TranslationRequest) -> TranslationBatchResult: ...
