"""GUI launcher and a small headless M0/M1 automation interface."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .errors import MangaLocalizationError, RegistrationError
from .models import APP_VERSION, project_json_schema
from .persistence import ProjectDocument
from .workflow import ProjectWorkflow


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mls",
        description="Manga Localization Studio M0/M1",
    )
    parser.add_argument("--version", action="version", version=APP_VERSION)
    commands = parser.add_subparsers(dest="command")

    gui = commands.add_parser("gui", help="launch the desktop interface")
    gui.add_argument("project", nargs="?", type=Path)

    init = commands.add_parser("init", help="create a project and optionally pair folders")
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

    inspect = commands.add_parser("inspect", help="print a project status summary")
    inspect.add_argument("project", type=Path)
    inspect.add_argument("--json", action="store_true")

    commands.add_parser("schema", help="print the project JSON Schema")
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
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command in (None, "gui"):
        from .app import run_gui

        return run_gui(getattr(args, "project", None))
    try:
        if args.command == "schema":
            print(json.dumps(project_json_schema(), indent=2))
            return 0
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
        elif args.command == "inspect":
            summary = _summary(document)
            if args.json:
                print(json.dumps(summary, indent=2, ensure_ascii=False))
            else:
                for key, value in summary.items():
                    print(f"{key}: {value}")
        return 0
    except (MangaLocalizationError, RegistrationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
