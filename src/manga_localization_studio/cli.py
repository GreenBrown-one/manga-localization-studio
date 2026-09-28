"""GUI launcher and headless project automation interface."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .adapters import default_registry
from .errors import MangaLocalizationError, RegistrationError
from .models import APP_VERSION, OCRStatus, project_json_schema
from .persistence import ProjectDocument
from .workflow import ProjectWorkflow


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mls",
        description="Manga Localization Studio local manga workflow",
    )
    parser.add_argument("--version", action="version", version=APP_VERSION)
    commands = parser.add_subparsers(dest="command")

    gui = commands.add_parser("gui", help="launch the desktop interface")
    gui.add_argument("project", nargs="?", type=Path)

    batch = commands.add_parser("batch", help="resume local stages and write a review queue")
    batch.add_argument("project", type=Path)
    batch.add_argument("--name", help="required only when creating a project")
    batch.add_argument("--original", type=Path, help="Original folder for a new project")
    batch.add_argument("--clean", type=Path, help="Clean folder for a new project")
    batch.add_argument("--report-dir", type=Path)
    batch.add_argument("--report-only", action="store_true", help="read project without changing it")
    batch.add_argument("--ocr-adapter", help="opt in to automatic OCR")
    batch.add_argument("--max-ocr-regions", type=int, default=30)
    batch.add_argument("--translate", action="store_true", help="opt in to local model calls")
    batch.add_argument("--max-translations", type=int, default=30)
    batch.add_argument("--allow-unreviewed-ocr", action="store_true")
    batch.add_argument("--preview-dir", type=Path, help="write partial draft PNGs")
    batch.add_argument("--export-dir", type=Path, help="write only complete reviewed PNGs")
    batch.add_argument("--verbose", action="store_true", help="also print per-page events")

    reviewed = commands.add_parser(
        "import-text-csv", help="apply explicitly approved Japanese text from a review CSV"
    )
    reviewed.add_argument("project", type=Path)
    reviewed.add_argument("--csv", required=True, type=Path)

    init = commands.add_parser("init", help="create a new project and optionally pair folders")
    init.add_argument("project", type=Path)
    init.add_argument("--name", required=True)
    init.add_argument("--original", type=Path)
    init.add_argument("--clean", type=Path)
    init.add_argument("--pair", action="store_true")

    pair = commands.add_parser("pair", help="run filename, pHash, and feature pairing")
    pair.add_argument("project", type=Path)

    register = commands.add_parser("register", help="register one page or every paired page")
    register.add_argument("project", type=Path)
    register.add_argument("--page")

    detect = commands.add_parser("detect", help="detect text regions on one or every page")
    detect.add_argument("project", type=Path)
    detect.add_argument("--page")
    detect.add_argument("--detector")
    detect.add_argument("--force", action="store_true")

    ocr = commands.add_parser("ocr", help="recognise Japanese text for one region, page, or volume")
    ocr.add_argument("project", type=Path)
    ocr.add_argument("--page")
    ocr.add_argument("--region")
    ocr.add_argument("--adapter")
    ocr.add_argument("--cross-check")
    ocr.add_argument("--force", action="store_true")

    regions = commands.add_parser("regions", help="print persisted M2 region data")
    regions.add_argument("project", type=Path)
    regions.add_argument("--page")

    set_text = commands.add_parser("set-text", help="manually confirm Japanese source text")
    set_text.add_argument("project", type=Path)
    set_text.add_argument("--page", required=True)
    set_text.add_argument("--region", required=True)
    set_text.add_argument("--text", required=True)

    analyze = commands.add_parser("analyze", help="detect panels, bubbles and Japanese reading order")
    analyze.add_argument("project", type=Path)
    analyze.add_argument("--page")
    analyze.add_argument("--force", action="store_true")

    translate = commands.add_parser("translate", help="translate Japanese text with a local model")
    translate.add_argument("project", type=Path)
    translate.add_argument("--page")
    translate.add_argument("--region")
    translate.add_argument("--adapter")
    translate.add_argument("--model", help="local server model name")
    translate.add_argument("--force", action="store_true")

    set_translation = commands.add_parser(
        "set-translation", help="save an editable Chinese translation"
    )
    set_translation.add_argument("project", type=Path)
    set_translation.add_argument("--page", required=True)
    set_translation.add_argument("--region", required=True)
    set_translation.add_argument("--text", required=True)
    set_translation.add_argument("--draft", action="store_true")

    validate = commands.add_parser("validate", help="check translation structure and review rules")
    validate.add_argument("project", type=Path)
    validate.add_argument("--page")

    layout = commands.add_parser("layout", help="fit translated text to Clean-page bubbles")
    layout.add_argument("project", type=Path)
    layout.add_argument("--page")
    layout.add_argument("--font", type=Path)

    render = commands.add_parser("render", help="render a single translated Clean page")
    render.add_argument("project", type=Path)
    render.add_argument("--page", required=True)
    render.add_argument("--output", required=True, type=Path)
    render.add_argument("--draft", action="store_true", help="preview unreviewed work")

    export = commands.add_parser("export", help="export every reviewed translated page")
    export.add_argument("project", type=Path)
    export.add_argument("--output-dir", required=True, type=Path)
    export.add_argument("--draft", action="store_true", help="preview unreviewed work")

    settings = commands.add_parser("settings", help="show or validate/update project settings")
    settings.add_argument("project", type=Path)
    settings.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=JSON_VALUE",
        help="may be repeated; values use JSON syntax where possible",
    )

    inspect = commands.add_parser("inspect", help="print a project status summary")
    inspect.add_argument("project", type=Path)
    inspect.add_argument("--json", action="store_true")

    commands.add_parser("schema", help="print the project JSON Schema")
    commands.add_parser("adapters", help="list detector/OCR/translator adapters and availability")
    return parser


def _summary(document: ProjectDocument) -> dict:
    pages = document.project.pages
    return {
        "name": document.project.name,
        "schema_version": document.project.schema_version,
        "project": str(document.path),
        "pages": len(pages),
        "paired": sum(page.clean_path is not None for page in pages),
        "needs_pairing_review": sum(page.pairing_status.value == "needs_review" for page in pages),
        "registered": sum(page.registration is not None for page in pages),
        "registration_review": sum(
            page.registration is not None and page.registration.status.value == "needs_review"
            for page in pages
        ),
        "active_regions": sum(len(page.active_regions()) for page in pages),
        "archived_regions": sum(
            sum(not region.active for region in page.regions) for page in pages
        ),
        "ocr_ok": sum(
            region.ocr_status in {OCRStatus.OK, OCRStatus.MANUAL_CONFIRMED}
            for page in pages
            for region in page.active_regions()
        ),
        "ocr_review": sum(
            region.ocr_status in {OCRStatus.WARNING, OCRStatus.REVIEW_REQUIRED, OCRStatus.FAILED}
            for page in pages
            for region in page.active_regions()
        ),
        "structured_pages": sum(bool(page.structure_input_hash) for page in pages),
        "translated_regions": sum(
            bool(region.translation and region.translation.text)
            for page in pages
            for region in page.active_regions()
        ),
        "translation_review": sum(
            bool(
                region.translation
                and region.translation.status.value in {"warning", "review_required", "failed"}
            )
            for page in pages
            for region in page.active_regions()
        ),
        "laid_out_regions": sum(
            region.layout is not None for page in pages for region in page.active_regions()
        ),
    }


def _adapter_summary() -> dict:
    def serialise(items) -> list[dict]:
        return [
            {
                **asdict(item.info),
                "available": item.available,
                "unavailable_reason": item.reason,
            }
            for item in items
        ]

    return {
        "detectors": serialise(default_registry.list_detectors()),
        "ocr": serialise(default_registry.list_ocr()),
        "translators": serialise(default_registry.list_translators()),
    }


def _regions(document: ProjectDocument, page_id: str | None) -> list[dict]:
    pages = (
        [document.project.page_by_id(page_id)] if page_id is not None else document.project.pages
    )
    return [
        {
            "page_id": page.id,
            "regions": [region.model_dump(mode="json") for region in page.regions],
        }
        for page in pages
    ]


def _update_settings(document: ProjectDocument, assignments: list[str]) -> dict:
    settings = document.project.settings
    for assignment in assignments:
        key, separator, raw_value = assignment.partition("=")
        if not separator or not key:
            raise ValueError(f"invalid setting {assignment!r}; expected KEY=JSON_VALUE")
        if key not in type(settings).model_fields:
            choices = ", ".join(sorted(type(settings).model_fields))
            raise ValueError(f"unknown setting {key!r}; choices: {choices}")
        try:
            value = json.loads(raw_value)
        except json.JSONDecodeError:
            value = raw_value
        setattr(settings, key, value)
    if assignments:
        document.save()
    return settings.model_dump(mode="json")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command in (None, "gui"):
        from .app import run_gui

        return run_gui(getattr(args, "project", None))
    try:
        if args.command == "schema":
            print(json.dumps(project_json_schema(), indent=2))
            return 0
        if args.command == "adapters":
            print(json.dumps(_adapter_summary(), indent=2, ensure_ascii=False))
            return 0
        if args.command == "batch":
            from .batch import BatchOptions, run_local_batch

            result = run_local_batch(BatchOptions(
                project=args.project,
                name=args.name,
                original=args.original,
                clean=args.clean,
                report_dir=args.report_dir,
                report_only=args.report_only,
                ocr_adapter=args.ocr_adapter,
                max_ocr_regions=args.max_ocr_regions,
                translate=args.translate,
                max_translations=args.max_translations,
                allow_unreviewed_ocr=args.allow_unreviewed_ocr,
                preview_dir=args.preview_dir,
                export_dir=args.export_dir,
            ))
            output = {
                "project": result["project"],
                "pages": result["pages"],
                "regions": result["regions"],
                "review_rows": result["review_rows"],
                "pages_needing_review": result["pages_needing_review"],
                "failed_events": result["failed_events"],
                "unavailable_events": result["unavailable_events"],
                "event_counts": result["event_counts"],
                "report": result["report"],
                "review_csv": result["review_csv"],
            }
            if args.verbose:
                output["events"] = result["events"]
            print(json.dumps(output, indent=2, ensure_ascii=False))
            return 1 if result["failed_events"] or result["unavailable_events"] else 0
        if args.command == "init":
            document = ProjectDocument.create(args.project, args.name)
            workflow = ProjectWorkflow(document)
            if args.original:
                workflow.load_original(args.original)
            if args.clean:
                workflow.load_clean(args.clean)
            if args.pair:
                workflow.pair()
            print(json.dumps(_summary(document), indent=2, ensure_ascii=False))
            return 0

        document = ProjectDocument.load(args.project)
        workflow = ProjectWorkflow(document)
        if args.command == "pair":
            result = workflow.pair()
            print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "register":
            if args.page:
                status = workflow.register_page(args.page)
                print(json.dumps({"page": args.page, "status": status.value}, indent=2))
            else:
                result = workflow.register_all()
                print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "detect":
            if args.page:
                result = workflow.detect_page(
                    args.page,
                    adapter_id=args.detector,
                    force=args.force,
                )
            else:
                result = workflow.detect_all(
                    adapter_id=args.detector,
                    force=args.force,
                )
            print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "ocr":
            if args.region and not args.page:
                raise ValueError("--region requires --page")
            if args.region:
                options = {"adapter_id": args.adapter, "force": args.force}
                if args.cross_check is not None:
                    options["cross_check_adapter_id"] = args.cross_check
                status = workflow.recognize_region(args.page, args.region, **options)
                result = {"page": args.page, "region": args.region, "status": status.value}
            elif args.page:
                options = {"adapter_id": args.adapter, "force": args.force}
                if args.cross_check is not None:
                    options["cross_check_adapter_id"] = args.cross_check
                result = asdict(workflow.recognize_page(args.page, **options))
            else:
                options = {"adapter_id": args.adapter, "force": args.force}
                if args.cross_check is not None:
                    options["cross_check_adapter_id"] = args.cross_check
                result = asdict(workflow.recognize_all(**options))
            print(json.dumps(result, indent=2, ensure_ascii=False))
        elif args.command == "regions":
            print(json.dumps(_regions(document, args.page), indent=2, ensure_ascii=False))
        elif args.command == "set-text":
            workflow.set_region_text(args.page, args.region, args.text, confirmed=True)
            print(
                json.dumps(
                    {"page": args.page, "region": args.region, "status": "manual_confirmed"},
                    indent=2,
                    ensure_ascii=False,
                )
            )
        elif args.command == "import-text-csv":
            from .review_import import import_reviewed_text

            print(json.dumps(import_reviewed_text(document, args.csv), indent=2, ensure_ascii=False))
        elif args.command == "analyze":
            result = (
                workflow.analyze_structure(args.page, force=args.force)
                if args.page
                else workflow.analyze_all(force=args.force)
            )
            print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "translate":
            if args.region and not args.page:
                raise ValueError("--region requires --page")
            if args.model is not None:
                document.project.settings.translator_model = args.model
                document.save()
            result = (
                workflow.translate_page(
                    args.page,
                    adapter_id=args.adapter,
                    force=args.force,
                    region_ids=(args.region,) if args.region else None,
                )
                if args.page
                else workflow.translate_all(adapter_id=args.adapter, force=args.force)
            )
            print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "set-translation":
            workflow.set_translation(
                args.page, args.region, args.text, confirmed=not args.draft
            )
            print(json.dumps({"page": args.page, "region": args.region, "saved": True}))
        elif args.command == "validate":
            result = workflow.validate_page(args.page) if args.page else workflow.validate_all()
            print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "layout":
            result = (
                workflow.plan_layout_page(args.page, font_path=args.font)
                if args.page
                else workflow.layout_all(font_path=args.font)
            )
            print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "render":
            result = workflow.render_page(
                args.page, args.output, allow_unreviewed=args.draft
            )
            print(json.dumps({"path": str(result.path), "rendered_regions": result.rendered_regions}, indent=2))
        elif args.command == "export":
            result = workflow.export_all(args.output_dir, allow_unreviewed=args.draft)
            print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
        elif args.command == "settings":
            print(
                json.dumps(
                    _update_settings(document, args.set),
                    indent=2,
                    ensure_ascii=False,
                )
            )
        elif args.command == "inspect":
            summary = _summary(document)
            if args.json:
                print(json.dumps(summary, indent=2, ensure_ascii=False))
            else:
                for key, value in summary.items():
                    print(f"{key}: {value}")
        return 0
    except (MangaLocalizationError, RegistrationError, KeyError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
