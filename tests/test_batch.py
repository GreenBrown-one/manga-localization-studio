from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from manga_localization_studio.adapters.contracts import (
    AdapterInfo,
    AdapterKind,
    TranslationRequest,
)
from manga_localization_studio.adapters.detectors.difference import INFO as DIFFERENCE_INFO
from manga_localization_studio.adapters.detectors.difference import DifferenceDetector
from manga_localization_studio.adapters.registry import AdapterRegistry
from manga_localization_studio.batch import BatchOptions, run_local_batch
from manga_localization_studio.cli import main
from manga_localization_studio.models import OCRStatus
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.review_import import import_reviewed_text
from manga_localization_studio.workflow import ProjectWorkflow


def test_batch_creates_review_queue_and_resumes_without_erasing_edits(
    paired_folders: tuple[Path, Path], tmp_path: Path
) -> None:
    original, clean = paired_folders
    project = tmp_path / "project.json"
    first = run_local_batch(BatchOptions(
        project=project, name="Batch sample", original=original, clean=clean
    ))
    assert first["pages"] == 3
    assert first["regions"] > 0
    assert first["review_rows"] == first["regions"]
    assert Path(first["report"]).is_file()
    assert Path(first["review_csv"]).is_file()
    assert all(event["stage"] != "translate" for event in first["events"])

    document = ProjectDocument.load(project)
    region = document.project.pages[0].active_regions()[0]
    region_id = region.id
    ProjectWorkflow(document).set_region_text(document.project.pages[0].id, region_id, "おはよう")

    second = run_local_batch(BatchOptions(project=project))
    assert any(event["stage"] == "register" and event["status"] == "cached"
               for event in second["events"])
    assert all(event["stage"] != "pair" for event in second["events"])
    reopened = ProjectDocument.load(project)
    edited = reopened.project.pages[0].region_by_id(region_id)
    assert edited.source_text == "おはよう"
    assert edited.ocr_status is OCRStatus.MANUAL_CONFIRMED

    before = project.read_bytes()
    report = run_local_batch(BatchOptions(project=project, report_only=True))
    assert report["review_rows"] > 0
    assert project.read_bytes() == before
    with pytest.raises(ValueError, match="separate from Original/Clean"):
        run_local_batch(BatchOptions(project=project, report_only=True, report_dir=original))


def test_batch_cli_reports_unavailable_ocr_without_dumping_every_region(
    paired_folders: tuple[Path, Path], tmp_path: Path, capsys
) -> None:
    original, clean = paired_folders
    project = tmp_path / "project.json"
    code = main([
        "batch", str(project), "--name", "CLI batch", "--original", str(original),
        "--clean", str(clean), "--ocr-adapter", "manual_entry",
    ])
    output = json.loads(capsys.readouterr().out)
    assert code == 1
    assert output["unavailable_events"] == 1
    assert "events" not in output
    assert Path(output["report"]).is_file()


def test_review_csv_validates_all_rows_before_import_and_keeps_backup(
    paired_folders: tuple[Path, Path], tmp_path: Path
) -> None:
    original, clean = paired_folders
    project = tmp_path / "project.json"
    report = run_local_batch(BatchOptions(
        project=project, name="Review import", original=original, clean=clean
    ))
    with Path(report["review_csv"]).open(encoding="utf-8-sig", newline="") as input_file:
        reader = csv.DictReader(input_file)
        headers = reader.fieldnames
        rows = list(reader)
    assert headers is not None and len(rows) >= 2
    rows[0]["approved"] = "yes"
    rows[0]["confirmed_text"] = "おはよう"
    rows[1]["approved"] = "yes"
    rows[1]["confirmed_text"] = "ありがとう"
    rows[1]["source_sha256"] = "0" * 64
    reviewed = tmp_path / "reviewed.csv"

    def write_review() -> None:
        with reviewed.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=headers)
            writer.writeheader()
            writer.writerows(rows)

    write_review()
    before = project.read_bytes()
    with pytest.raises(ValueError, match="Original image changed"):
        import_reviewed_text(ProjectDocument.load(project), reviewed)
    assert project.read_bytes() == before

    rows[1]["approved"] = "no"
    write_review()
    result = import_reviewed_text(ProjectDocument.load(project), reviewed)
    assert result["applied"] == 1
    assert Path(result["backup"]).read_bytes() == before
    loaded = ProjectDocument.load(project)
    confirmed = loaded.project.page_by_id(rows[0]["page_id"]).region_by_id(rows[0]["region_id"])
    assert confirmed.source_text == "おはよう"
    assert confirmed.ocr_status is OCRStatus.MANUAL_CONFIRMED


def test_batch_reports_local_translation_failure_as_nonzero_work(
    paired_folders: tuple[Path, Path], tmp_path: Path
) -> None:
    original, clean = paired_folders
    project = tmp_path / "project.json"
    run_local_batch(BatchOptions(project=project, name="Failure gate", original=original, clean=clean))
    document = ProjectDocument.load(project)
    page = document.project.pages[0]
    ProjectWorkflow(document).set_region_text(page.id, page.active_regions()[0].id, "ありがとう")
    document.project.settings.translator_model = "synthetic"
    document.project.settings.translator_adapter_id = "fail_local"
    document.save()

    class FailingTranslator:
        info = AdapterInfo(
            id="fail_local", name="Failing local model", kind=AdapterKind.TRANSLATOR,
            version="1", description="Synthetic failure", license="MIT",
        )

        def translate(self, request: TranslationRequest):
            raise RuntimeError("model server is offline")

    registry = AdapterRegistry()
    registry.register_detector(DIFFERENCE_INFO, DifferenceDetector)
    registry.register_translator(FailingTranslator.info, FailingTranslator)
    report = run_local_batch(BatchOptions(project=project, translate=True), registry=registry)
    assert report["failed_events"] == 1
    assert any(event["stage"] == "translate" and event["status"] == "failed"
               for event in report["events"])
