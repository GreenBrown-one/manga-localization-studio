from __future__ import annotations

import json
from pathlib import Path

import pytest

from manga_localization_studio.errors import ProjectValidationError
from manga_localization_studio.models import ImageSize, Page
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.workflow import ProjectWorkflow


def test_project_round_trip_preserves_pages(
    tmp_path: Path, paired_folders: tuple[Path, Path]
) -> None:
    original, clean = paired_folders
    path = tmp_path / "workspace" / "project.json"
    document = ProjectDocument.create(path, "Round Trip")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    workflow.pair()
    ids = [page.id for page in document.project.pages]

    loaded = ProjectDocument.load(path)
    assert loaded.project.name == "Round Trip"
    assert [page.id for page in loaded.project.pages] == ids
    assert all(page.clean_path is not None for page in loaded.project.pages)


def test_save_is_valid_utf8_json(tmp_path: Path) -> None:
    path = tmp_path / "项目" / "project.json"
    ProjectDocument.create(path, "中文项目")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["name"] == "中文项目"


def test_create_refuses_existing_project_without_changing_it(tmp_path: Path) -> None:
    path = tmp_path / "project.json"
    document = ProjectDocument.create(path, "Original")
    document.project.name = "Manually edited"
    document.save()
    before = path.read_bytes()

    with pytest.raises(ProjectValidationError, match="already exists"):
        ProjectDocument.create(path, "Replacement")

    assert path.read_bytes() == before


def test_create_refuses_existing_malformed_file_without_changing_it(tmp_path: Path) -> None:
    path = tmp_path / "project.json"
    path.write_bytes(b"manual data, even if not valid JSON")
    before = path.read_bytes()

    with pytest.raises(ProjectValidationError, match="already exists"):
        ProjectDocument.create(path, "Replacement")

    assert path.read_bytes() == before


def test_invalid_project_is_reported_as_typed_error(tmp_path: Path) -> None:
    path = tmp_path / "project.json"
    path.write_text('{"schema_version": "999"}', encoding="utf-8")
    with pytest.raises(ProjectValidationError, match="Cannot open project"):
        ProjectDocument.load(path)


def test_paths_inside_project_are_stored_relatively(tmp_path: Path) -> None:
    path = tmp_path / "book" / "project.json"
    document = ProjectDocument.create(path, "Portable")
    nested = tmp_path / "book" / "original" / "001.png"
    nested.parent.mkdir(parents=True)
    nested.touch()
    assert document.store_path(nested) == "original/001.png"
    assert document.resolve_path("original/001.png") == nested.resolve()


def test_invalid_nested_edit_does_not_replace_saved_project(tmp_path: Path) -> None:
    path = tmp_path / "project.json"
    document = ProjectDocument.create(path, "Safe save")
    original = path.read_bytes()
    page = Page(id="page_1", source_path="original/001.png", source_size=ImageSize(width=10, height=10))
    document.project.pages.append(page)
    page.reading_order.append("missing_region")

    with pytest.raises(ProjectValidationError, match="Cannot save invalid project"):
        document.save()
    assert path.read_bytes() == original
