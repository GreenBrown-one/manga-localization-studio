"""Resumable local batch orchestration with explicit review and model-call limits."""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .adapters import AdapterRegistry, default_registry
from .cache import file_sha256
from .errors import ImageLoadError
from .imaging import list_images
from .models import OCRStatus, ProcessingStatus, TranslationStatus
from .persistence import ProjectDocument
from .workflow import ProjectWorkflow


@dataclass(frozen=True, slots=True)
class BatchOptions:
    project: Path
    name: str | None = None
    original: Path | None = None
    clean: Path | None = None
    report_dir: Path | None = None
    report_only: bool = False
    ocr_adapter: str | None = None
    max_ocr_regions: int = 30
    translate: bool = False
    max_translations: int = 30
    allow_unreviewed_ocr: bool = False
    preview_dir: Path | None = None
    export_dir: Path | None = None


def _append(events: list[dict], stage: str, status: str, *, page: str | None = None,
            detail: object | None = None) -> None:
    event = {"stage": stage, "status": status}
    if page is not None:
        event["page"] = page
    if detail is not None:
        event["detail"] = detail
    events.append(event)


def _review_rows(document: ProjectDocument) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for page_number, page in enumerate(document.project.pages, start=1):
        bubbles = {bubble.id: bubble for bubble in page.bubbles}
        source_path = document.resolve_path(page.source_path)
        try:
            source_hash = file_sha256(source_path) if source_path is not None else ""
        except ImageLoadError:
            source_hash = ""
        for region in page.active_regions():
            actions: list[str] = []
            if not source_hash:
                actions.append("检查原图路径")
            if not region.source_text.strip():
                actions.append("录入日文")
            elif region.ocr_status is not OCRStatus.MANUAL_CONFIRMED:
                actions.append("复核日文")
            if region.bubble_id is None or region.bubble_id not in bubbles:
                actions.append("核对气泡/位置")
            translation = region.translation
            if translation is None or not translation.text.strip():
                actions.append("翻译中文")
            elif translation.status is not TranslationStatus.MANUAL_CONFIRMED:
                actions.append("复核中文")
            if region.layout is None or region.layout.status not in {
                ProcessingStatus.SUCCESS, ProcessingStatus.MANUAL_CONFIRMED
            }:
                actions.append("检查排版")
            if not actions:
                continue
            rows.append({
                "page": f"{page_number:03d}",
                "page_id": page.id,
                "region_id": region.id,
                "source_path": str(source_path) if source_path is not None else "",
                "source_sha256": source_hash,
                "source_bbox": ",".join(map(str, region.source_bbox.as_tuple())),
                "orientation": region.orientation.value,
                "source_text": region.source_text,
                "ocr_draft": "",
                "confirmed_text": "",
                "approved": "",
                "ocr_status": region.ocr_status.value,
                "bubble_id": region.bubble_id or "",
                "translation": "" if translation is None else translation.text,
                "translation_status": "" if translation is None else translation.status.value,
                "layout_status": "" if region.layout is None else region.layout.status.value,
                "action": "；".join(actions),
            })
    return rows


def _page_review(document: ProjectDocument) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    trusted = {ProcessingStatus.SUCCESS, ProcessingStatus.MANUAL_CONFIRMED}
    for index, page in enumerate(document.project.pages, start=1):
        actions = []
        if page.clean_path is None or page.pairing_status not in trusted:
            actions.append("核对 Original/Clean 配对")
        if page.registration is None or page.registration.status not in trusted:
            actions.append("核对配准")
        if not page.active_regions():
            actions.append("检查文字检测")
        if page.structure_input_hash is None or any(
            warning.startswith("Structure: ") for warning in page.warnings
        ):
            actions.append("核对分格、气泡与阅读顺序")
        if actions:
            rows.append({"page": f"{index:03d}", "page_id": page.id, "actions": actions})
    return rows


def _write_report(document: ProjectDocument, options: BatchOptions,
                  events: list[dict]) -> dict:
    target_dir = (options.report_dir or document.path.parent / "reports").expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    stem = f"batch-{stamp}-{uuid4().hex[:8]}"
    report_path = target_dir / f"{stem}.json"
    review_path = target_dir / f"{stem}-review.csv"
    rows = _review_rows(document)
    page_review = _page_review(document)
    headers = [
        "page", "page_id", "region_id", "source_path", "source_sha256",
        "source_bbox", "orientation", "source_text", "ocr_draft", "confirmed_text", "approved",
        "ocr_status", "bubble_id", "translation", "translation_status", "layout_status", "action",
    ]
    with review_path.open("x", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    project = document.project
    payload = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "project": str(document.path),
        "schema_version": project.schema_version,
        "pages": len(project.pages),
        "regions": sum(len(page.active_regions()) for page in project.pages),
        "review_rows": len(rows),
        "pages_needing_review": len(page_review),
        "page_review": page_review,
        "failed_events": sum(event["status"] == "failed" for event in events),
        "unavailable_events": sum(event["status"] == "unavailable" for event in events),
        "event_counts": dict(sorted(Counter(
            f'{event["stage"]}.{event["status"]}' for event in events
        ).items())),
        "model_call_limits": {
            "ocr": options.max_ocr_regions if options.ocr_adapter else 0,
            "translation": options.max_translations if options.translate else 0,
        },
        "events": events,
        "review_csv": str(review_path),
    }
    with report_path.open("x", encoding="utf-8") as output:
        json.dump(payload, output, ensure_ascii=False, indent=2)
        output.write("\n")
    return {"report": str(report_path), "review_csv": str(review_path), **payload}


def _check_output_folders(
    image_folders: tuple[Path, ...], options: BatchOptions, project_path: Path
) -> None:
    destinations = (
        options.report_dir or project_path.parent / "reports",
        options.preview_dir,
        options.export_dir,
    )
    for destination in destinations:
        if destination is None:
            continue
        target = destination.expanduser().resolve()
        for folder in image_folders:
            if target == folder or target in folder.parents or folder in target.parents:
                raise ValueError(f"output folder must be separate from Original/Clean: {target}")


def run_local_batch(options: BatchOptions, *, registry: AdapterRegistry | None = None) -> dict:
    """Advance cached stages; spend OCR/model work only when explicitly requested.

    Existing projects are resumed without reimporting or repairing pairings, so
    human changes remain intact. Every page-level failure is recorded and the
    rest of the volume continues.
    """

    if options.max_ocr_regions < 0 or options.max_translations < 0:
        raise ValueError("model-call limits must be non-negative")
    path = options.project.expanduser().resolve()
    events: list[dict] = []
    if path.exists():
        document = ProjectDocument.load(path)
        if options.original is not None or options.clean is not None:
            raise ValueError("existing projects retain their image folders; omit --original/--clean")
        image_folders = tuple(
            folder for stored in (document.project.original_dir, document.project.clean_dir)
            if (folder := document.resolve_path(stored)) is not None
        )
        if not image_folders:
            image_folders = tuple({
                path.parent for page in document.project.pages
                for stored in (page.source_path, page.clean_path)
                if (path := document.resolve_path(stored)) is not None
            })
        _check_output_folders(image_folders, options, path)
    else:
        if options.report_only:
            raise ValueError("--report-only requires an existing project")
        if not options.name or options.original is None or options.clean is None:
            raise ValueError("new projects require --name, --original and --clean")
        original = options.original.expanduser().resolve()
        clean = options.clean.expanduser().resolve()
        if original == clean or original in clean.parents or clean in original.parents:
            raise ValueError("Original and Clean must be separate, non-overlapping folders")
        if not list_images(original) or not list_images(clean):
            raise ValueError("Original and Clean must each contain supported images")
        _check_output_folders((original, clean), options, path)
        document = ProjectDocument.create(path, options.name)
        workflow = ProjectWorkflow(document, registry=registry or default_registry)
        workflow.load_original(original)
        workflow.load_clean(clean)
        pairing = workflow.pair()
        _append(events, "pair", "needs_review" if pairing.needs_review or pairing.unpaired else "done",
                detail=asdict(pairing))
    if options.report_only:
        return _write_report(document, options, events)

    selected_registry = registry or default_registry
    workflow = ProjectWorkflow(document, registry=selected_registry)
    trusted = {ProcessingStatus.SUCCESS, ProcessingStatus.MANUAL_CONFIRMED}
    for page in document.project.pages:
        if page.clean_path is None or page.pairing_status not in trusted:
            _append(events, "register", "skipped_review", page=page.id)
            continue
        if page.registration is None:
            try:
                status = workflow.register_page(page.id)
                _append(events, "register", status.value, page=page.id)
            except Exception as exc:
                _append(events, "register", "failed", page=page.id, detail=str(exc))
        else:
            _append(events, "register", "cached", page=page.id)

        if page.registration is None or page.registration.status not in trusted:
            _append(events, "detect", "skipped_review", page=page.id)
            continue
        try:
            result = workflow.detect_page(page.id)
            _append(events, "detect", "cached" if result.cached else result.status.value,
                    page=page.id, detail={"regions": result.active_regions})
        except Exception as exc:
            _append(events, "detect", "failed", page=page.id, detail=str(exc))
            continue
        if not page.active_regions():
            _append(events, "analyze", "skipped_empty", page=page.id)
            continue
        try:
            result = workflow.analyze_structure(page.id)
            _append(events, "analyze", "cached" if result.cached else result.status.value,
                    page=page.id)
        except Exception as exc:
            _append(events, "analyze", "failed", page=page.id, detail=str(exc))

    if options.ocr_adapter is not None:
        if options.ocr_adapter == "manual_entry":
            _append(events, "ocr", "unavailable", detail="manual_entry does not recognise text")
        else:
            available = {item.info.id: item for item in selected_registry.list_ocr()}
            item = available.get(options.ocr_adapter)
            if item is None or not item.available:
                reason = "unknown adapter" if item is None else item.reason
                _append(events, "ocr", "unavailable", detail=reason)
            else:
                attempted = 0
                stop = False
                for page in document.project.pages:
                    for region in page.active_regions():
                        if region.ocr_status is not OCRStatus.PENDING:
                            continue
                        if attempted >= options.max_ocr_regions or stop:
                            break
                        attempted += 1
                        try:
                            status = workflow.recognize_region(
                                page.id, region.id, adapter_id=options.ocr_adapter
                            )
                            _append(events, "ocr", status.value, page=page.id,
                                    detail=region.id)
                            if status is OCRStatus.FAILED:
                                stop = True
                        except Exception as exc:
                            _append(events, "ocr", "failed", page=page.id,
                                    detail=f"{region.id}: {exc}")
                            stop = True
                    if attempted >= options.max_ocr_regions or stop:
                        break
                _append(events, "ocr", "stopped_after_failure" if stop else "complete",
                        detail={"attempted": attempted, "limit": options.max_ocr_regions})

    if options.translate:
        remaining = options.max_translations
        allowed_ocr = {OCRStatus.MANUAL_CONFIRMED}
        if options.allow_unreviewed_ocr:
            allowed_ocr.add(OCRStatus.OK)
        if not document.project.settings.translator_model.strip():
            _append(events, "translate", "unavailable", detail="translator_model is empty")
        else:
            for page in document.project.pages:
                if remaining == 0:
                    break
                ids = tuple(
                    region.id for region in page.active_regions()
                    if region.source_text.strip()
                    and region.ocr_status in allowed_ocr
                    and (region.translation is None
                         or region.translation.status is not TranslationStatus.MANUAL_CONFIRMED)
                )[:remaining]
                if not ids:
                    continue
                remaining -= len(ids)
                try:
                    result = workflow.translate_page(page.id, region_ids=ids)
                    outcome = "failed" if result.failed else (
                        "needs_review" if result.warnings or result.review_required else "done"
                    )
                    _append(events, "translate", outcome, page=page.id,
                            detail={"attempted": result.attempted, "translated": result.translated,
                                    "cached": result.cached, "failed": result.failed})
                    if result.failed:
                        break
                except Exception as exc:
                    _append(events, "translate", "failed", page=page.id, detail=str(exc))
                    break
        _append(events, "translate", "complete", detail={
            "selected": options.max_translations - remaining,
            "limit": options.max_translations,
            "source_gate": "confirmed_or_ok" if options.allow_unreviewed_ocr else "manual_confirmed",
        })

    for page in document.project.pages:
        if not any(region.translation and region.translation.text.strip()
                   for region in page.active_regions()):
            continue
        try:
            validation = workflow.validate_page(page.id)
            _append(events, "validate", "needs_review" if validation.needs_review else "done",
                    page=page.id, detail=asdict(validation))
            layout = workflow.plan_layout_page(page.id)
            _append(events, "layout", "needs_review" if layout.needs_review else "done",
                    page=page.id, detail=asdict(layout))
        except Exception as exc:
            _append(events, "layout", "failed", page=page.id, detail=str(exc))

    for destination, draft, stage in (
        (options.preview_dir, True, "preview"),
        (options.export_dir, False, "export"),
    ):
        if destination is None:
            continue
        target_dir = destination.expanduser().resolve()
        for index, page in enumerate(document.project.pages, start=1):
            if not any(region.translation and region.layout for region in page.active_regions()):
                continue
            if not draft and any(
                region.translation is None
                or region.translation.status is not TranslationStatus.MANUAL_CONFIRMED
                or region.layout is None
                or region.layout.status not in trusted
                for region in page.active_regions()
            ):
                _append(events, stage, "skipped_review", page=page.id)
                continue
            output = target_dir / f"{index:03d}-{page.id}.png"
            try:
                result = workflow.render_page(page.id, output, allow_unreviewed=draft)
                _append(events, stage, "done", page=page.id,
                        detail={"output": str(result.path),
                                "rendered_regions": result.rendered_regions})
            except Exception as exc:
                _append(events, stage, "failed", page=page.id, detail=str(exc))

    return _write_report(document, options, events)
