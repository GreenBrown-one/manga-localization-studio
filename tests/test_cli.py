from __future__ import annotations

from pathlib import Path

from manga_localization_studio.cli import main
from manga_localization_studio.models import (
    BoundingBox,
    ImageSize,
    Page,
    TextRegion,
    TranslationStatus,
)
from manga_localization_studio.persistence import ProjectDocument


def test_generic_settings_command_validates_and_persists(tmp_path: Path) -> None:
    project_path = tmp_path / "project.json"
    ProjectDocument.create(project_path, "CLI settings")

    assert (
        main(
            [
                "settings",
                str(project_path),
                "--set",
                "detection_diff_threshold=41",
                "--set",
                "detection_grouping_gap=23",
            ]
        )
        == 0
    )
    settings = ProjectDocument.load(project_path).project.settings
    assert settings.detection_diff_threshold == 41
    assert settings.detection_grouping_gap == 23


def test_settings_command_rejects_unknown_key(tmp_path: Path) -> None:
    project_path = tmp_path / "project.json"
    ProjectDocument.create(project_path, "CLI settings")
    assert main(["settings", str(project_path), "--set", "not_a_setting=1"]) == 2


def test_init_refuses_to_replace_existing_project(tmp_path: Path, capsys) -> None:
    project_path = tmp_path / "project.json"
    ProjectDocument.create(project_path, "Existing")
    before = project_path.read_bytes()

    assert main(["init", str(project_path), "--name", "Replacement"]) == 2

    assert project_path.read_bytes() == before
    assert "already exists" in capsys.readouterr().err


def test_localization_commands_keep_manual_translation_editable(tmp_path: Path) -> None:
    project_path = tmp_path / "project.json"
    document = ProjectDocument.create(project_path, "CLI localization")
    document.project.pages.append(
        Page(
            id="page_1",
            source_path="original/001.png",
            source_size=ImageSize(width=80, height=80),
            regions=[TextRegion(id="region_1", source_bbox=BoundingBox(x1=1, y1=1, x2=40, y2=40))],
        )
    )
    document.save()

    assert main(["set-text", str(project_path), "--page", "page_1", "--region", "region_1", "--text", "おはよう"]) == 0
    assert main(["translate", str(project_path), "--page", "page_1"]) == 2
    assert main(["set-translation", str(project_path), "--page", "page_1", "--region", "region_1", "--text", "早上好"]) == 0
    assert main(["validate", str(project_path), "--page", "page_1"]) == 0
    reopened = ProjectDocument.load(project_path)
    assert reopened.project.pages[0].regions[0].translation.status is TranslationStatus.MANUAL_CONFIRMED
