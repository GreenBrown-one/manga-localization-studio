"""Provider-neutral, review-first page translation orchestration."""

from __future__ import annotations

from dataclasses import dataclass

from .adapters.contracts import (
    TranslationAdapter,
    TranslationBatchResult,
    TranslationItem,
    TranslationRequest,
)
from .cache import stable_hash
from .context import _ordered_regions, build_context
from .models import OCRStatus, TranslationRecord, TranslationStatus, utc_now
from .persistence import ProjectDocument

MAX_SOURCE_CHARS = 4_000
DEFAULT_BATCH_SIZE = 20


@dataclass(frozen=True, slots=True)
class RegionTranslationResult:
    page_id: str
    region_id: str
    status: TranslationStatus
    cached: bool = False
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PageTranslationSummary:
    page_id: str
    attempted: int
    translated: int
    warnings: int
    review_required: int
    failed: int
    cached: int
    results: tuple[RegionTranslationResult, ...]


def _fingerprint(
    source_text: str,
    context: dict,
    context_warnings: tuple[str, ...],
    model: str,
    base_url: str,
    adapter: TranslationAdapter,
) -> str:
    return stable_hash(
        "translation-v1",
        source_text,
        context,
        context_warnings,
        model,
        base_url,
        adapter.info.id,
        adapter.info.version,
    )


def _failed_record(
    region,
    adapter: TranslationAdapter,
    model: str,
    fingerprint: str,
    warning: str,
    *,
    status: TranslationStatus = TranslationStatus.FAILED,
) -> None:
    previous = region.translation
    # Retain a visible draft on failure, but never imply it matches current OCR.
    text = previous.text if previous is not None else ""
    source_snapshot = (
        previous.source_text_snapshot if previous is not None and text else region.source_text
    )
    region.translation = TranslationRecord(
        text=text,
        status=status,
        adapter_id=adapter.info.id,
        adapter_version=adapter.info.version,
        model=model or None,
        input_hash=fingerprint,
        source_text_snapshot=source_snapshot,
        warnings=[warning],
    )
    region.updated_at = utc_now()


def translate_page(
    document: ProjectDocument,
    page_id: str,
    adapter: TranslationAdapter,
    *,
    force: bool = False,
    region_ids: tuple[str, ...] | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> PageTranslationSummary:
    """Translate active regions in page batches and persist per-region outcomes.

    Confirmed human translations remain protected even when ``force`` is true.
    One bad page/batch/model response is recorded without losing other regions.
    """

    if batch_size < 1 or batch_size > 100:
        raise ValueError("batch_size must be between 1 and 100")
    page = document.project.page_by_id(page_id)
    if region_ids is not None:
        if len(region_ids) != len(set(region_ids)):
            raise ValueError("region_ids cannot contain duplicates")
        unknown = set(region_ids) - {region.id for region in page.active_regions()}
        if unknown:
            raise KeyError(f"Unknown or archived region IDs: {sorted(unknown)}")
    selected = [
        region
        for region in _ordered_regions(page)
        if region_ids is None or region.id in region_ids
    ]
    settings = document.project.settings
    model = settings.translator_model.strip()
    base_url = settings.translator_base_url.strip()
    results: list[RegionTranslationResult] = []

    for start in range(0, len(selected), batch_size):
        batch = selected[start : start + batch_size]
        ids = tuple(region.id for region in batch)
        capsule = build_context(document.project, page_id, ids)
        candidates = []
        fingerprints: dict[str, str] = {}
        for region in batch:
            previous = region.translation
            if previous is not None and previous.status is TranslationStatus.MANUAL_CONFIRMED:
                error = None
                if previous.source_text_snapshot != region.source_text:
                    error = "Source text changed since manual confirmation"
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, TranslationStatus.MANUAL_CONFIRMED, cached=True, error=error
                    )
                )
                continue
            source_text = region.source_text.strip()
            fingerprint = _fingerprint(
                region.source_text, capsule.payload, capsule.warnings, model, base_url, adapter
            )
            fingerprints[region.id] = fingerprint
            if not source_text:
                _failed_record(
                    region,
                    adapter,
                    model,
                    fingerprint,
                    "Source OCR text is empty; review or enter the Japanese text first",
                    status=TranslationStatus.REVIEW_REQUIRED,
                )
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, TranslationStatus.REVIEW_REQUIRED,
                        error="Source OCR text is empty",
                    )
                )
                continue
            if len(source_text) > MAX_SOURCE_CHARS:
                _failed_record(
                    region,
                    adapter,
                    model,
                    fingerprint,
                    f"Source text exceeds {MAX_SOURCE_CHARS} characters",
                )
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, TranslationStatus.FAILED,
                        error="Source text exceeds local translation limit",
                    )
                )
                continue
            if (
                not force
                and previous is not None
                and previous.input_hash == fingerprint
                and previous.text.strip()
                and previous.status
                in {
                    TranslationStatus.TRANSLATED,
                    TranslationStatus.VALIDATED,
                    TranslationStatus.WARNING,
                    TranslationStatus.REVIEW_REQUIRED,
                }
            ):
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, previous.status, cached=True
                    )
                )
                continue
            candidates.append(region)

        if not candidates:
            document.save()
            continue
        request = TranslationRequest(
            model=model,
            base_url=base_url,
            items=tuple(
                TranslationItem(region_id=region.id, source_text=region.source_text.strip())
                for region in candidates
            ),
            context=capsule.payload,
        )
        try:
            translated = adapter.translate(request)
            if not isinstance(translated, TranslationBatchResult):
                raise ValueError("Translator returned an invalid result container")
            returned_ids = [item.region_id for item in translated.items]
            if len(returned_ids) != len(set(returned_ids)):
                raise ValueError("Translator returned duplicate region IDs")
            unexpected = set(returned_ids) - {region.id for region in candidates}
            if unexpected:
                raise ValueError("Translator returned unknown region IDs")
            by_id = {item.region_id: item for item in translated.items}
        except Exception as exc:
            for region in candidates:
                _failed_record(region, adapter, model, fingerprints[region.id], str(exc))
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, TranslationStatus.FAILED, error=str(exc)
                    )
                )
            document.save()
            continue

        for region in candidates:
            item = by_id.get(region.id)
            if item is None:
                warning = "Translator omitted this region ID"
                _failed_record(region, adapter, model, fingerprints[region.id], warning)
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, TranslationStatus.FAILED, error=warning
                    )
                )
                continue
            if not isinstance(item.text, str) or not item.text.strip():
                warning = "Translator returned an empty or invalid translation"
                _failed_record(
                    region, adapter, model, fingerprints[region.id], warning,
                    status=TranslationStatus.REVIEW_REQUIRED,
                )
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, TranslationStatus.REVIEW_REQUIRED, error=warning
                    )
                )
                continue
            if not isinstance(item.warnings, (tuple, list)) or any(
                not isinstance(warning, str) for warning in item.warnings
            ):
                warning = "Translator returned malformed warnings"
                _failed_record(region, adapter, model, fingerprints[region.id], warning)
                results.append(
                    RegionTranslationResult(
                        page_id, region.id, TranslationStatus.FAILED, error=warning
                    )
                )
                continue
            warnings = list(capsule.warnings)
            warnings.extend(item.warnings)
            if region.ocr_status in {
                OCRStatus.PENDING,
                OCRStatus.WARNING,
                OCRStatus.REVIEW_REQUIRED,
                OCRStatus.FAILED,
            }:
                warnings.append(f"Source OCR status is {region.ocr_status.value}")
            status = TranslationStatus.WARNING if warnings else TranslationStatus.TRANSLATED
            if region.translation is None or region.translation.text != item.text.strip():
                region.layout = None
            region.translation = TranslationRecord(
                text=item.text.strip(),
                status=status,
                adapter_id=adapter.info.id,
                adapter_version=adapter.info.version,
                model=model or None,
                input_hash=fingerprints[region.id],
                source_text_snapshot=region.source_text,
                warnings=warnings,
            )
            region.updated_at = utc_now()
            results.append(RegionTranslationResult(page_id, region.id, status))
        document.save()

    counts = {
        "translated": sum(
            item.status in {TranslationStatus.TRANSLATED, TranslationStatus.VALIDATED}
            for item in results
        ),
        "warnings": sum(item.status is TranslationStatus.WARNING for item in results),
        "review_required": sum(
            item.status is TranslationStatus.REVIEW_REQUIRED for item in results
        ),
        "failed": sum(item.status is TranslationStatus.FAILED for item in results),
        "cached": sum(item.cached for item in results),
    }
    return PageTranslationSummary(
        page_id=page_id,
        attempted=len(selected),
        results=tuple(results),
        **counts,
    )


def set_translation(
    document: ProjectDocument,
    page_id: str,
    region_id: str,
    text: str,
    *,
    confirmed: bool = True,
) -> None:
    """Save a human edit; confirmed text is never overwritten by model reruns."""

    region = document.project.page_by_id(page_id).region_by_id(region_id)
    if not region.active:
        raise ValueError("Cannot translate an archived region")
    value = text.strip()
    if not value:
        raise ValueError("Translation text cannot be empty")
    if region.translation is None or region.translation.text != value:
        region.layout = None
    region.translation = TranslationRecord(
        text=value,
        status=(
            TranslationStatus.MANUAL_CONFIRMED if confirmed else TranslationStatus.REVIEW_REQUIRED
        ),
        adapter_id="manual_entry",
        adapter_version="1.0",
        source_text_snapshot=region.source_text,
    )
    region.updated_at = utc_now()
    document.save()
