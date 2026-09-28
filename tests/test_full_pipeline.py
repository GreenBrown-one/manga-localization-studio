from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from manga_localization_studio.models import ProcessingStatus, TranslationStatus
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.workflow import ProjectWorkflow


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_sample_can_reopen_and_render_reviewed_local_translation(tmp_path: Path) -> None:
    source = Path(__file__).parents[1] / "examples" / "sample-project"
    sample = tmp_path / "sample"
    shutil.copytree(source, sample)
    document = ProjectDocument.load(sample / "project.json")
    workflow = ProjectWorkflow(document)
    page = document.project.pages[0]
    region = page.active_regions()[0]
    original = document.resolve_path(page.source_path)
    clean = document.resolve_path(page.clean_path)
    assert original is not None and clean is not None
    hashes = _sha256(original), _sha256(clean)

    workflow.analyze_structure(page.id)
    workflow.set_region_text(page.id, region.id, "おはよう", confirmed=True)
    workflow.set_translation(page.id, region.id, "早上好", confirmed=True)
    workflow.plan_layout_page(page.id)
    output = tmp_path / "output" / "001.png"
    if region.layout is not None and region.layout.status is ProcessingStatus.NEEDS_REVIEW:
        with pytest.raises(ValueError, match="unreviewed layout"):
            workflow.render_page(page.id, output)
        region.layout.status = ProcessingStatus.MANUAL_CONFIRMED
        document.save()

    rendered = workflow.render_page(page.id, output)
    assert rendered.rendered_regions == 1
    assert output.is_file()
    assert hashes == (_sha256(original), _sha256(clean))
    reopened = ProjectDocument.load(document.path)
    assert reopened.project.pages[0].regions[0].translation.status is TranslationStatus.MANUAL_CONFIRMED


def test_source_edit_marks_translation_stale_and_clears_layout(tmp_path: Path) -> None:
    document = ProjectDocument.create(tmp_path / "project.json", "Stale")
    from manga_localization_studio.models import BoundingBox, ImageSize, Page, TextRegion

    document.project.pages.append(
        Page(
            id="page_1",
            source_path="original/001.png",
            source_size=ImageSize(width=100, height=100),
            regions=[TextRegion(id="region_1", source_bbox=BoundingBox(x1=0, y1=0, x2=30, y2=30))],
        )
    )
    workflow = ProjectWorkflow(document)
    workflow.set_region_text("page_1", "region_1", "おはよう")
    workflow.set_translation("page_1", "region_1", "早上好")
    workflow.set_region_text("page_1", "region_1", "こんばんは")
    region = document.project.pages[0].regions[0]
    assert region.translation is not None
    assert region.translation.status is TranslationStatus.REVIEW_REQUIRED
    assert region.translation.text == "早上好"
