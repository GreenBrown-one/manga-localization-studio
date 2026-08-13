from __future__ import annotations

from pathlib import Path

import numpy as np
from conftest import synthetic_page, write_png

from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.workflow import ProjectWorkflow


def test_m0_m1_end_to_end_survives_restart(
    tmp_path: Path, paired_folders: tuple[Path, Path]
) -> None:
    original, clean = paired_folders
    project_path = tmp_path / "book" / "project.json"
    document = ProjectDocument.create(project_path, "End to End")
    workflow = ProjectWorkflow(document)
    assert workflow.load_original(original) == 3
    assert workflow.load_clean(clean) == 3
    assert workflow.pair().paired == 3
    first_id = document.project.pages[0].id
    workflow.register_page(first_id)

    reopened = ProjectDocument.load(project_path)
    assert len(reopened.project.pages) == 3
    assert reopened.project.page_by_id(first_id).registration is not None
    assert reopened.project.page_by_id(first_id).registration.matrix


def test_import_and_reopen_300_pages(tmp_path: Path) -> None:
    original = tmp_path / "original"
    original.mkdir()
    tiny = np.full((24, 24), 255, dtype=np.uint8)
    for index in range(300):
        write_png(original / f"{index:04d}.png", tiny)

    project_path = tmp_path / "book" / "project.json"
    document = ProjectDocument.create(project_path, "300 Pages")
    workflow = ProjectWorkflow(document)
    assert workflow.load_original(original) == 300
    assert len({page.id for page in document.project.pages}) == 300
    assert len(ProjectDocument.load(project_path).project.pages) == 300


def test_batch_registration_isolates_featureless_failure(tmp_path: Path) -> None:
    original = tmp_path / "original"
    clean = tmp_path / "clean"
    scene = synthetic_page(77)
    write_png(original / "001.png", scene)
    write_png(clean / "001.png", scene)
    blank = np.full((500, 400), 255, dtype=np.uint8)
    write_png(original / "002.png", blank)
    write_png(clean / "002.png", blank)

    document = ProjectDocument.create(tmp_path / "project.json", "Isolation")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    workflow.pair()
    summary = workflow.register_all()

    assert summary.attempted == 2
    assert summary.succeeded == 1
    assert summary.failed == 1
    assert document.project.pages[0].registration is not None
    assert any(item.startswith("Registration:") for item in document.project.pages[1].warnings)
