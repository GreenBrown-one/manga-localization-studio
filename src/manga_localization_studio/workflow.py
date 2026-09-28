"""Project operations shared by CLI and desktop UI."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .adapters import AdapterRegistry, default_registry
from .adapters.contracts import OCRAdapter, TextDetectorAdapter, TranslationAdapter
from .detection import PageDetectionResult, detect_page
from .errors import DetectionError, RegistrationError
from .invalidation import invalidate_m2
from .layout import PageLayoutSummary, plan_page_layout
from .models import OCRStatus, ProcessingStatus
from .ocr import PageOCRSummary, recognize_page, recognize_region, set_region_text
from .pairing import PairingSummary, auto_pair, import_original_folder, set_clean_folder
from .persistence import ProjectDocument
from .registration import register_files
from .rendering import RenderResult, render_page
from .structure import StructureSummary, analyze_structure
from .translation import PageTranslationSummary, set_translation, translate_page
from .validation import ValidationSummary, validate_page_translations


class _UseProjectSetting:
    """Sentinel that distinguishes an omitted cross-check choice from explicit None."""


_USE_PROJECT_SETTING = _UseProjectSetting()


@dataclass(frozen=True, slots=True)
class RegistrationSummary:
    attempted: int
    succeeded: int
    needs_review: int
    failed: int


@dataclass(frozen=True, slots=True)
class DetectionSummary:
    attempted: int
    processed: int
    cached: int
    needs_review: int
    failed: int
    active_regions: int


@dataclass(frozen=True, slots=True)
class OCRSummary:
    pages_attempted: int
    regions_attempted: int
    ok: int
    warnings: int
    review_required: int
    failed: int
    cached: int


@dataclass(frozen=True, slots=True)
class BatchSummary:
    attempted: int
    succeeded: int
    needs_review: int
    failed: int
    details: tuple[str, ...] = ()


class ProjectWorkflow:
    def __init__(
        self,
        document: ProjectDocument,
        registry: AdapterRegistry | None = None,
    ):
        self.document = document
        self.registry = registry or default_registry
        self._detector_instances: dict[str, TextDetectorAdapter] = {}
        self._ocr_instances: dict[str, OCRAdapter] = {}
        self._translator_instances: dict[str, TranslationAdapter] = {}

    def _detector(self, adapter_id: str) -> TextDetectorAdapter:
        if adapter_id not in self._detector_instances:
            self._detector_instances[adapter_id] = self.registry.create_detector(adapter_id)
        return self._detector_instances[adapter_id]

    def _ocr(self, adapter_id: str) -> OCRAdapter:
        if adapter_id not in self._ocr_instances:
            self._ocr_instances[adapter_id] = self.registry.create_ocr(adapter_id)
        return self._ocr_instances[adapter_id]

    def _translator(self, adapter_id: str) -> TranslationAdapter:
        if adapter_id not in self._translator_instances:
            self._translator_instances[adapter_id] = self.registry.create_translator(adapter_id)
        return self._translator_instances[adapter_id]

    def load_original(self, folder: Path | str) -> int:
        count = import_original_folder(self.document, folder)
        self.document.save()
        return count

    def load_clean(self, folder: Path | str) -> int:
        count = set_clean_folder(self.document, folder)
        self.document.save()
        return count

    def pair(self) -> PairingSummary:
        summary = auto_pair(self.document)
        self.document.save()
        return summary

    def register_page(self, page_id: str) -> ProcessingStatus:
        page = self.document.project.page_by_id(page_id)
        previous_matrix = None if page.registration is None else page.registration.matrix
        source_path = self.document.resolve_path(page.source_path)
        clean_path = self.document.resolve_path(page.clean_path)
        if source_path is None or clean_path is None:
            raise RegistrationError(f"Page {page_id} is not paired")
        try:
            record = register_files(
                source_path,
                clean_path,
                max_error=self.document.project.settings.registration_max_error,
            )
            page.registration = record
            page.warnings = [item for item in page.warnings if not item.startswith("Registration:")]
            if record.warning:
                page.warnings.append(f"Registration: {record.warning}")
            if previous_matrix != record.matrix and page.regions:
                invalidate_m2(page, "registration changed")
        except RegistrationError as exc:
            page.registration = None
            invalidate_m2(page, "registration failed")
            page.warnings = [item for item in page.warnings if not item.startswith("Registration:")]
            page.warnings.append(f"Registration: {exc}")
            self.document.save()
            raise
        self.document.save()
        return record.status

    def register_all(
        self,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> RegistrationSummary:
        pages = [page for page in self.document.project.pages if page.clean_path is not None]
        succeeded = 0
        needs_review = 0
        failed = 0
        for index, page in enumerate(pages, start=1):
            if progress is not None and not progress(index, len(pages), page.id):
                break
            try:
                status = self.register_page(page.id)
                if status is ProcessingStatus.SUCCESS:
                    succeeded += 1
                else:
                    needs_review += 1
            except RegistrationError:
                failed += 1
        return RegistrationSummary(
            attempted=succeeded + needs_review + failed,
            succeeded=succeeded,
            needs_review=needs_review,
            failed=failed,
        )

    def detect_page(
        self,
        page_id: str,
        *,
        adapter_id: str | None = None,
        force: bool = False,
    ) -> PageDetectionResult:
        selected = adapter_id or self.document.project.settings.detector_adapter_id
        self.document.project.settings.detector_adapter_id = selected
        result = detect_page(
            self.document,
            page_id,
            self._detector(selected),
            force=force,
        )
        return result

    def detect_all(
        self,
        *,
        adapter_id: str | None = None,
        force: bool = False,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> DetectionSummary:
        pages = list(self.document.project.pages)
        processed = cached = needs_review = failed = active_regions = 0
        attempted = 0
        for index, page in enumerate(pages, start=1):
            if progress is not None and not progress(index, len(pages), page.id):
                break
            attempted += 1
            try:
                result = self.detect_page(page.id, adapter_id=adapter_id, force=force)
                active_regions += result.active_regions
                if result.cached:
                    cached += 1
                else:
                    processed += 1
                if result.status is ProcessingStatus.NEEDS_REVIEW:
                    needs_review += 1
            except DetectionError:
                failed += 1
        return DetectionSummary(
            attempted=attempted,
            processed=processed,
            cached=cached,
            needs_review=needs_review,
            failed=failed,
            active_regions=active_regions,
        )

    def recognize_region(
        self,
        page_id: str,
        region_id: str,
        *,
        adapter_id: str | None = None,
        cross_check_adapter_id: str | None | _UseProjectSetting = _USE_PROJECT_SETTING,
        force: bool = False,
    ) -> OCRStatus:
        settings = self.document.project.settings
        selected = adapter_id or settings.ocr_adapter_id
        secondary_id = (
            settings.cross_check_ocr_adapter_id
            if cross_check_adapter_id is _USE_PROJECT_SETTING
            else cross_check_adapter_id
        )
        if secondary_id == selected:
            raise ValueError("cross-check OCR adapter must differ from the primary adapter")
        settings.ocr_adapter_id = selected
        settings.cross_check_ocr_adapter_id = secondary_id
        result = recognize_region(
            self.document,
            page_id,
            region_id,
            self._ocr(selected),
            secondary=None if secondary_id is None else self._ocr(secondary_id),
            force=force,
        )
        return result.status

    def recognize_page(
        self,
        page_id: str,
        *,
        adapter_id: str | None = None,
        cross_check_adapter_id: str | None | _UseProjectSetting = _USE_PROJECT_SETTING,
        force: bool = False,
    ) -> PageOCRSummary:
        settings = self.document.project.settings
        selected = adapter_id or settings.ocr_adapter_id
        secondary_id = (
            settings.cross_check_ocr_adapter_id
            if cross_check_adapter_id is _USE_PROJECT_SETTING
            else cross_check_adapter_id
        )
        if secondary_id == selected:
            raise ValueError("cross-check OCR adapter must differ from the primary adapter")
        settings.ocr_adapter_id = selected
        settings.cross_check_ocr_adapter_id = secondary_id
        return recognize_page(
            self.document,
            page_id,
            self._ocr(selected),
            secondary=None if secondary_id is None else self._ocr(secondary_id),
            force=force,
        )

    def recognize_all(
        self,
        *,
        adapter_id: str | None = None,
        cross_check_adapter_id: str | None | _UseProjectSetting = _USE_PROJECT_SETTING,
        force: bool = False,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> OCRSummary:
        pages = [page for page in self.document.project.pages if page.active_regions()]
        totals = {
            "regions_attempted": 0,
            "ok": 0,
            "warnings": 0,
            "review_required": 0,
            "failed": 0,
            "cached": 0,
        }
        pages_attempted = 0
        for index, page in enumerate(pages, start=1):
            if progress is not None and not progress(index, len(pages), page.id):
                break
            pages_attempted += 1
            result = self.recognize_page(
                page.id,
                adapter_id=adapter_id,
                cross_check_adapter_id=cross_check_adapter_id,
                force=force,
            )
            totals["regions_attempted"] += result.attempted
            totals["ok"] += result.ok
            totals["warnings"] += result.warnings
            totals["review_required"] += result.review_required
            totals["failed"] += result.failed
            totals["cached"] += result.cached
        return OCRSummary(pages_attempted=pages_attempted, **totals)

    def set_region_text(
        self,
        page_id: str,
        region_id: str,
        text: str,
        *,
        confirmed: bool = True,
    ) -> None:
        set_region_text(
            self.document,
            page_id,
            region_id,
            text,
            confirmed=confirmed,
        )

    def analyze_structure(self, page_id: str, *, force: bool = False) -> StructureSummary:
        return analyze_structure(self.document, page_id, force=force)

    def translate_page(
        self,
        page_id: str,
        *,
        adapter_id: str | None = None,
        force: bool = False,
        region_ids: tuple[str, ...] | None = None,
    ) -> PageTranslationSummary:
        settings = self.document.project.settings
        selected = adapter_id or settings.translator_adapter_id
        if not settings.translator_model.strip():
            raise ValueError("No local translation model selected; set translator_model first")
        settings.translator_adapter_id = selected
        return translate_page(
            self.document,
            page_id,
            self._translator(selected),
            force=force,
            region_ids=region_ids,
        )

    def set_translation(
        self,
        page_id: str,
        region_id: str,
        text: str,
        *,
        confirmed: bool = True,
    ) -> None:
        set_translation(self.document, page_id, region_id, text, confirmed=confirmed)

    def validate_page(self, page_id: str) -> ValidationSummary:
        return validate_page_translations(self.document, page_id)

    def plan_layout_page(
        self, page_id: str, *, font_path: Path | str | None = None
    ) -> PageLayoutSummary:
        return plan_page_layout(self.document, page_id, font_path)

    def render_page(
        self,
        page_id: str,
        output_path: Path | str,
        *,
        allow_unreviewed: bool = False,
    ) -> RenderResult:
        return render_page(self.document, page_id, output_path, allow_unreviewed)

    def _batch_pages(
        self,
        label: str,
        page_ids: list[str],
        operation: Callable[[str], bool],
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> BatchSummary:
        succeeded = needs_review = failed = attempted = 0
        details: list[str] = []
        for index, page_id in enumerate(page_ids, start=1):
            if progress is not None and not progress(index, len(page_ids), page_id):
                break
            attempted += 1
            try:
                if operation(page_id):
                    needs_review += 1
                    details.append(f"{page_id}: needs review")
                else:
                    succeeded += 1
            except Exception as exc:
                failed += 1
                details.append(f"{page_id}: {exc}")
                page = self.document.project.page_by_id(page_id)
                warning = f"{label}: {exc}"
                if warning not in page.warnings:
                    page.warnings.append(warning)
                self.document.save()
        return BatchSummary(attempted, succeeded, needs_review, failed, tuple(details))

    def analyze_all(
        self,
        *,
        force: bool = False,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> BatchSummary:
        page_ids = [page.id for page in self.document.project.pages if page.active_regions()]
        return self._batch_pages(
            "Structure",
            page_ids,
            lambda page_id: self.analyze_structure(page_id, force=force).status
            is not ProcessingStatus.SUCCESS,
            progress,
        )

    def translate_all(
        self,
        *,
        adapter_id: str | None = None,
        force: bool = False,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> BatchSummary:
        if not self.document.project.settings.translator_model.strip():
            raise ValueError("No local translation model selected; set translator_model first")
        page_ids = [page.id for page in self.document.project.pages if page.active_regions()]
        return self._batch_pages(
            "Translation",
            page_ids,
            lambda page_id: (
                lambda result: bool(result.warnings or result.review_required or result.failed)
            )(self.translate_page(page_id, adapter_id=adapter_id, force=force)),
            progress,
        )

    def validate_all(
        self,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> BatchSummary:
        page_ids = [page.id for page in self.document.project.pages if page.active_regions()]
        return self._batch_pages(
            "Validation",
            page_ids,
            lambda page_id: (
                lambda result: bool(result.needs_review or result.skipped)
            )(self.validate_page(page_id)),
            progress,
        )

    def layout_all(
        self,
        *,
        font_path: Path | str | None = None,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> BatchSummary:
        page_ids = [page.id for page in self.document.project.pages if page.active_regions()]
        return self._batch_pages(
            "Layout",
            page_ids,
            lambda page_id: self.plan_layout_page(page_id, font_path=font_path).needs_review > 0,
            progress,
        )

    def export_all(
        self,
        output_dir: Path | str,
        *,
        allow_unreviewed: bool = False,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> BatchSummary:
        destination = Path(output_dir).expanduser().resolve()
        page_ids = [page.id for page in self.document.project.pages if page.clean_path is not None]
        filenames = {
            page.id: f"{index:04d}-{page.id}.png"
            for index, page in enumerate(self.document.project.pages, start=1)
        }
        return self._batch_pages(
            "Export",
            page_ids,
            lambda page_id: self.render_page(
                page_id,
                destination / filenames[page_id],
                allow_unreviewed=allow_unreviewed,
            ).rendered_regions == 0,
            progress,
        )
