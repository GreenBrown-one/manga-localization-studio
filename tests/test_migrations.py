from __future__ import annotations

import json
from pathlib import Path

from manga_localization_studio.models import PROJECT_SCHEMA_VERSION
from manga_localization_studio.persistence import ProjectDocument


def test_schema_1_project_migrates_explicitly_and_saves_as_schema_2(tmp_path: Path) -> None:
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
    assert saved["schema_version"] == "2.0"
    assert saved["settings"]["ocr_adapter_id"] == "manga_ocr"
