"""Central adapter registry; this is the only place built-ins are wired together."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar, cast

from ..errors import AdapterUnavailableError
from .contracts import AdapterInfo, OCRAdapter, TextDetectorAdapter, TranslationAdapter

AdapterT = TypeVar("AdapterT", TextDetectorAdapter, OCRAdapter, TranslationAdapter)
Factory = Callable[[], AdapterT]
AvailabilityCheck = Callable[[], tuple[bool, str | None]]


@dataclass(frozen=True, slots=True)
class AdapterAvailability:
    info: AdapterInfo
    available: bool
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class _Entry:
    info: AdapterInfo
    factory: Callable[[], object]
    availability: AvailabilityCheck


def _always_available() -> tuple[bool, str | None]:
    return True, None


class AdapterRegistry:
    """Mutable registry so tests and downstream forks can add adapters cleanly."""

    def __init__(self) -> None:
        self._detectors: dict[str, _Entry] = {}
        self._ocr: dict[str, _Entry] = {}
        self._translators: dict[str, _Entry] = {}

    def register_detector(
        self,
        info: AdapterInfo,
        factory: Factory[TextDetectorAdapter],
        availability: AvailabilityCheck = _always_available,
        *,
        replace: bool = False,
    ) -> None:
        self._register(self._detectors, info, factory, availability, replace)

    def register_ocr(
        self,
        info: AdapterInfo,
        factory: Factory[OCRAdapter],
        availability: AvailabilityCheck = _always_available,
        *,
        replace: bool = False,
    ) -> None:
        self._register(self._ocr, info, factory, availability, replace)

    def register_translator(
        self,
        info: AdapterInfo,
        factory: Factory[TranslationAdapter],
        availability: AvailabilityCheck = _always_available,
        *,
        replace: bool = False,
    ) -> None:
        self._register(self._translators, info, factory, availability, replace)

    @staticmethod
    def _register(
        destination: dict[str, _Entry],
        info: AdapterInfo,
        factory: Callable[[], object],
        availability: AvailabilityCheck,
        replace: bool,
    ) -> None:
        if info.id in destination and not replace:
            raise ValueError(f"adapter {info.id!r} is already registered")
        destination[info.id] = _Entry(info, factory, availability)

    def list_detectors(self) -> list[AdapterAvailability]:
        return self._list(self._detectors)

    def list_ocr(self) -> list[AdapterAvailability]:
        return self._list(self._ocr)

    def list_translators(self) -> list[AdapterAvailability]:
        return self._list(self._translators)

    @staticmethod
    def _list(entries: dict[str, _Entry]) -> list[AdapterAvailability]:
        result = []
        for entry in entries.values():
            available, reason = entry.availability()
            result.append(AdapterAvailability(entry.info, available, reason))
        return sorted(result, key=lambda item: item.info.id)

    def create_detector(self, adapter_id: str) -> TextDetectorAdapter:
        return cast(TextDetectorAdapter, self._create(self._detectors, adapter_id, "detector"))

    def create_ocr(self, adapter_id: str) -> OCRAdapter:
        return cast(OCRAdapter, self._create(self._ocr, adapter_id, "OCR"))

    def create_translator(self, adapter_id: str) -> TranslationAdapter:
        return cast(TranslationAdapter, self._create(self._translators, adapter_id, "translator"))

    @staticmethod
    def _create(entries: dict[str, _Entry], adapter_id: str, label: str) -> object:
        entry = entries.get(adapter_id)
        if entry is None:
            choices = ", ".join(sorted(entries)) or "none"
            raise AdapterUnavailableError(
                f"Unknown {label} adapter {adapter_id!r}. Registered adapters: {choices}"
            )
        available, reason = entry.availability()
        if not available:
            hint = f" {entry.info.install_hint}" if entry.info.install_hint else ""
            detail = f" ({reason})" if reason else ""
            raise AdapterUnavailableError(
                f"{entry.info.name} is unavailable{detail}.{hint}".strip()
            )
        try:
            return entry.factory()
        except Exception as exc:
            raise AdapterUnavailableError(f"Could not load {entry.info.name}: {exc}") from exc


def _build_default_registry() -> AdapterRegistry:
    from .detectors.difference import INFO as difference_info
    from .detectors.difference import DifferenceDetector
    from .ocr.manga_ocr import INFO as manga_ocr_info
    from .ocr.manga_ocr import MangaOCRAdapter, manga_ocr_availability
    from .ocr.manual import INFO as manual_info
    from .ocr.manual import ManualEntryOCR
    from .translators.local_openai import INFO as local_openai_info
    from .translators.local_openai import LocalOpenAITranslator

    registry = AdapterRegistry()
    registry.register_detector(difference_info, DifferenceDetector)
    registry.register_ocr(manual_info, ManualEntryOCR)
    registry.register_ocr(manga_ocr_info, MangaOCRAdapter, manga_ocr_availability)
    registry.register_translator(local_openai_info, LocalOpenAITranslator)
    return registry


default_registry = _build_default_registry()
