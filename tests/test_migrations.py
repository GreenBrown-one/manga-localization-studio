from __future__ import annotations

import json
from pathlib import Path

from manga_localization_studio.models import PROJECT_SCHEMA_VERSION
from manga_localization_studio.persistence import ProjectDocument


def test_schema_1_project_migrates_explicitly_through_schema_3(tmp_path: Path) -> None:
    path = tmp_path / "project.json"
    old_project = {
        "schema_version": "1.0",
        "app_version": "0.1.0",
        "id": "d3bda76d-38bb-4f36-9e12-ea63ecfb46f4",
        "name": "Old project",
        "created_at": "2026-08-12T00:00:00Z",
        "updated_at": "2026-08-12T00:00:00Z",
        "original_dir": None,
        "clean_dir": None,
        "pages": [],
        "settings": {
            "phash_accept_threshold": 0.84,
            "phash_review_threshold": 0.68,
            "feature_accept_threshold": 0.3,
            "registration_max_error": 5.0,
            "recurse_folders": True,
        },
    }
    path.write_text(json.dumps(old_project), encoding="utf-8")

    document = ProjectDocument.load(path)
    assert document.migrated_from == "1.0"
    assert document.project.schema_version == PROJECT_SCHEMA_VERSION
    assert document.project.settings.detector_adapter_id == "original_clean_diff"

    document.save()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == PROJECT_SCHEMA_VERSION
    assert saved["settings"]["ocr_adapter_id"] == "manga_ocr"
    assert saved["settings"]["translator_adapter_id"] == "local_openai"


def test_schema_2_sample_keeps_m2_evidence_after_migration(tmp_path: Path) -> None:
    """A captured schema-2.0 sample migrates without losing M2 region evidence.

    The fixture stays at schema 2.0 on purpose: examples/sample-project is
    regenerated with the current schema, so it cannot exercise older migrations.
    """

    sample = Path(__file__).parents[1] / "tests" / "fixtures" / "schema2-sample-project.json"
    original = json.loads(sample.read_text(encoding="utf-8"))
    assert original["schema_version"] == "2.0"
    path = tmp_path / "project.json"
    path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")

    document = ProjectDocument.load(path)
    assert document.migrated_from == "2.0"
    assert document.project.schema_version == PROJECT_SCHEMA_VERSION
    assert [region.id for region in document.project.pages[0].regions] == [
        region["id"] for region in original["pages"][0]["regions"]
    ]
    document.save()
    reopened = ProjectDocument.load(path)
    assert reopened.migrated_from is None
    assert reopened.project.pages[0].regions[0].source_text == original["pages"][0]["regions"][0]["source_text"]


def test_current_sample_loads_without_migration() -> None:
    sample = Path(__file__).parents[1] / "examples" / "sample-project" / "project.json"
    document = ProjectDocument.load(sample)
    assert document.migrated_from is None
    assert document.project.schema_version == PROJECT_SCHEMA_VERSION
    assert document.project.pages
