from __future__ import annotations

from pathlib import Path

from manga_localization_studio.cli import main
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
