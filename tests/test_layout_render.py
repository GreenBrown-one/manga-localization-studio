from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest
from conftest import write_png
from PIL import Image

from manga_localization_studio.layout import plan_page_layout
from manga_localization_studio.models import (
    BoundingBox,
    Bubble,
    ImageSize,
    Page,
    PairingMethod,
    ProcessingStatus,
    TextOrientation,
    TextRegion,
    TranslationRecord,
    TranslationStatus,
)
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.rendering import render_page
from manga_localization_studio.translation import set_translation


def _project(
    tmp_path: Path,
    *,
    text: str = "Hello there",
    translation_status: TranslationStatus = TranslationStatus.MANUAL_CONFIRMED,
    bubble_box: tuple[int, int, int, int] | None = (45, 35, 180, 130),
    orientation: TextOrientation = TextOrientation.HORIZONTAL,
) -> tuple[ProjectDocument, Path, Path]:
    original = tmp_path / "Original" / "001.png"
    clean = tmp_path / "Clean" / "001.png"
    clean_pixels = np.full((160, 220, 3), 255, dtype=np.uint8)
    original_pixels = clean_pixels.copy()
    original_pixels[3:20, 3:20] = 0
    write_png(original, original_pixels)
    write_png(clean, clean_pixels)
    document = ProjectDocument.create(tmp_path / "project.json", "layout test")
    bubble = None
    if bubble_box is not None:
        x1, y1, x2, y2 = bubble_box
        bubble = Bubble(
            id="bubble_1",
            polygon=[(x1, y1), (x2, y1), (x2, y2), (x1, y2)],
            safe_polygon=[(x1 + 2, y1 + 2), (x2 - 2, y1 + 2), (x2 - 2, y2 - 2), (x1 + 2, y2 - 2)],
            status=ProcessingStatus.SUCCESS,
        )
    region = TextRegion(
        id="region_1",
        source_bbox=BoundingBox(x1=55, y1=48, x2=140, y2=104),
        clean_bbox=BoundingBox(x1=55, y1=48, x2=140, y2=104),
        bubble_id=None if bubble is None else bubble.id,
        orientation=orientation,
        translation=TranslationRecord(text=text, status=translation_status),
    )
    page = Page(
        id="page_1",
        source_path=document.store_path(original),
        source_size=ImageSize(width=220, height=160),
        clean_path=document.store_path(clean),
        clean_size=ImageSize(width=220, height=160),
        pairing_method=PairingMethod.FILENAME,
        pairing_status=ProcessingStatus.SUCCESS,
        bubbles=[] if bubble is None else [bubble],
        regions=[region],
    )
    document.project.pages = [page]
    document.save()
    return document, original, clean


def test_render_uses_clean_and_preserves_both_input_images(tmp_path: Path) -> None:
    document, original, clean = _project(tmp_path)
    original_hash = sha256(original.read_bytes()).digest()
    clean_hash = sha256(clean.read_bytes()).digest()

    summary = plan_page_layout(document, "page_1")
    assert (summary.attempted, summary.ready, summary.needs_review) == (1, 1, 0)
    region = document.project.page_by_id("page_1").region_by_id("region_1")
    assert region.layout is not None
    assert region.layout.status is ProcessingStatus.SUCCESS
    output = tmp_path / "exports" / "001.png"
    result = render_page(document, "page_1", output)
    assert result.rendered_regions == 1
    assert result.path == output
    assert sha256(original.read_bytes()).digest() == original_hash
    assert sha256(clean.read_bytes()).digest() == clean_hash

    with Image.open(clean) as clean_image, Image.open(output) as rendered_image:
        clean_pixels = np.asarray(clean_image.convert("RGB"))
        rendered_pixels = np.asarray(rendered_image.convert("RGB"))
    assert np.array_equal(rendered_pixels[5:18, 5:18], clean_pixels[5:18, 5:18])
    assert np.count_nonzero(rendered_pixels != clean_pixels) > 0
    assert np.array_equal(rendered_pixels[:30], clean_pixels[:30])


def test_tiny_bubble_marks_overflow_and_blocks_final_render(tmp_path: Path) -> None:
    document, _, _ = _project(
        tmp_path,
        text="Long translated dialogue " * 20,
        bubble_box=(60, 55, 85, 80),
    )
    summary = plan_page_layout(document, "page_1")
    assert (summary.ready, summary.needs_review) == (0, 1)
    layout = document.project.page_by_id("page_1").region_by_id("region_1").layout
    assert layout is not None
    assert layout.status is ProcessingStatus.NEEDS_REVIEW
    assert "overflows" in layout.warning
    output = tmp_path / "exports" / "blocked.png"
    with pytest.raises(ValueError, match="unreviewed layout"):
        render_page(document, "page_1", output)
    assert not output.exists()


def test_missing_bubble_needs_review_even_if_text_fits(tmp_path: Path) -> None:
    document, _, _ = _project(tmp_path, bubble_box=None)
    summary = plan_page_layout(document, "page_1")
    assert summary.needs_review == 1
    layout = document.project.page_by_id("page_1").region_by_id("region_1").layout
    assert layout is not None
    assert layout.status is ProcessingStatus.NEEDS_REVIEW
    assert "No associated bubble" in layout.warning


def test_unreviewed_translation_requires_explicit_preview(tmp_path: Path) -> None:
    document, _, clean = _project(tmp_path, translation_status=TranslationStatus.VALIDATED)
    plan_page_layout(document, "page_1")
    output = tmp_path / "preview.png"
    with pytest.raises(ValueError, match="unreviewed translation"):
        render_page(document, "page_1", output)
    assert not output.exists()
    result = render_page(document, "page_1", output, allow_unreviewed=True)
    assert result.path.exists()
    with pytest.raises(ValueError, match="cannot overwrite"):
        render_page(document, "page_1", clean, allow_unreviewed=True)


def test_partial_preview_skips_untranslated_regions_but_final_export_blocks(tmp_path: Path) -> None:
    document, _, _ = _project(tmp_path)
    page = document.project.page_by_id("page_1")
    missing = page.regions[0].model_copy(deep=True)
    missing.id = "region_2"
    missing.translation = None
    missing.layout = None
    page.regions.append(missing)
    plan_page_layout(document, page.id)

    output = tmp_path / "partial.png"
    assert render_page(document, page.id, output, allow_unreviewed=True).rendered_regions == 1
    page.regions[0].layout.status = ProcessingStatus.MANUAL_CONFIRMED
    with pytest.raises(ValueError, match="no translation"):
        render_page(document, page.id, tmp_path / "final.png")


def test_changed_translation_cannot_render_with_stale_layout(tmp_path: Path) -> None:
    document, _, _ = _project(tmp_path)
    plan_page_layout(document, "page_1")
    region = document.project.page_by_id("page_1").region_by_id("region_1")
    region.translation.text = "A different sentence"
    with pytest.raises(ValueError, match="layout is stale"):
        render_page(document, "page_1", tmp_path / "stale.png", allow_unreviewed=True)


def test_batch_layout_preserves_human_placement_until_text_changes(tmp_path: Path) -> None:
    document, _, _ = _project(tmp_path)
    plan_page_layout(document, "page_1")
    region = document.project.page_by_id("page_1").region_by_id("region_1")
    assert region.layout is not None
    region.layout.clean_bbox = BoundingBox(x1=70, y1=50, x2=170, y2=110)
    region.layout.font_size = 17
    region.layout.status = ProcessingStatus.MANUAL_CONFIRMED
    document.save()

    plan_page_layout(document, "page_1")
    preserved = ProjectDocument.load(document.path).project.page_by_id("page_1").region_by_id("region_1")
    assert preserved.layout is not None
    assert preserved.layout.clean_bbox == BoundingBox(x1=70, y1=50, x2=170, y2=110)
    assert preserved.layout.font_size == 17
    assert preserved.layout.status is ProcessingStatus.MANUAL_CONFIRMED

    set_translation(document, "page_1", "region_1", "Changed wording")
    assert region.layout is None
    plan_page_layout(document, "page_1")
    assert region.layout is not None
    assert region.layout.status is ProcessingStatus.SUCCESS


def test_unreviewed_shared_bubble_blocks_layout_approval(tmp_path: Path) -> None:
    document, _, _ = _project(tmp_path)
    page = document.project.page_by_id("page_1")
    other = page.regions[0].model_copy(deep=True)
    other.id = "region_2"
    page.regions.append(other)
    summary = plan_page_layout(document, "page_1")
    assert summary.needs_review == 2
    assert all("may overlap" in region.layout.warning for region in page.regions)


def test_vertical_layout_is_recorded_in_right_to_left_columns(tmp_path: Path) -> None:
    document, _, _ = _project(
        tmp_path,
        text="ABCDEFGHIJKLMNO",
        bubble_box=(65, 15, 145, 145),
        orientation=TextOrientation.VERTICAL,
    )
    summary = plan_page_layout(document, "page_1")
    assert summary.ready == 1
    layout = document.project.page_by_id("page_1").region_by_id("region_1").layout
    assert layout is not None
    assert layout.orientation is TextOrientation.VERTICAL
    assert "".join(layout.lines) == "ABCDEFGHIJKLMNO"
    assert layout.font_size >= 8
