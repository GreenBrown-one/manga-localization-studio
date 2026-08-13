from __future__ import annotations

import pytest
from pydantic import ValidationError

from manga_localization_studio.models import (
    ImageSize,
    Page,
    PairingMethod,
    ProcessingStatus,
    Project,
    ProjectSettings,
    make_page_id,
    project_json_schema,
)


def test_page_ids_are_stable_and_project_scoped() -> None:
    project = Project(name="Volume 1")
    first = make_page_id(project.id, "chapter/001.png")
    assert first == make_page_id(project.id, "chapter/001.png")
    assert first.startswith("page_")
    assert first != make_page_id(Project(name="Other").id, "chapter/001.png")


def test_project_rejects_duplicate_page_ids() -> None:
    page = Page(id="page_duplicate", source_path="original/001.png", source_size=ImageSize(width=10, height=20))
    with pytest.raises(ValidationError, match="page IDs must be unique"):
        Project(name="Bad", pages=[page, page.model_copy(deep=True)])


def test_unpaired_page_cannot_claim_a_method() -> None:
    with pytest.raises(ValidationError):
        Page(
            id="page_invalid",
            source_path="original/001.png",
            source_size=ImageSize(width=10, height=20),
            pairing_method=PairingMethod.PHASH,
            pairing_status=ProcessingStatus.SUCCESS,
        )


def test_settings_enforce_review_accept_order() -> None:
    with pytest.raises(ValidationError):
        ProjectSettings(phash_review_threshold=0.9, phash_accept_threshold=0.8)


def test_json_schema_has_required_project_structure() -> None:
    schema = project_json_schema()
    assert schema["title"] == "Project"
    assert "pages" in schema["properties"]
    assert "ProjectSettings" in schema["$defs"]
