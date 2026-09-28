from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import write_png

from manga_localization_studio.cache import file_sha256
from manga_localization_studio.layout import find_cjk_font
from manga_localization_studio.models import (
    BoundingBox,
    BubbleKind,
    ImageSize,
    LayoutRecord,
    Page,
    PairingMethod,
    ProcessingStatus,
    RegistrationMethod,
    RegistrationRecord,
    TextRegion,
    TransformKind,
    TranslationRecord,
    TranslationStatus,
)
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.rendering import render_page
from manga_localization_studio.structure import (
    StructureError,
    add_bubble,
    analyze_structure,
    assign_region,
    set_bubble_polygon,
    set_panel_bbox,
    set_reading_order,
)


def _identity_registration(width: int, height: int) -> RegistrationRecord:
    return RegistrationRecord(
        method=RegistrationMethod.SIFT,
        transform_kind=TransformKind.AFFINE,
        matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        source_size=ImageSize(width=width, height=height),
        clean_size=ImageSize(width=width, height=height),
        match_count=20,
        inlier_count=20,
        median_reprojection_error=0.0,
        status=ProcessingStatus.SUCCESS,
    )


def _project(tmp_path: Path, *, four_panels: bool = True) -> ProjectDocument:
    width, height = 500, 600
    clean = np.full((height, width), 255, dtype=np.uint8)
    centers = [
        (370, 150),  # top right
        (130, 150),  # top left
        (370, 450),  # bottom right
        (130, 450),  # bottom left
    ]
    if four_panels:
        for x1, y1, x2, y2 in (
            (260, 20, 480, 280),
            (20, 20, 240, 280),
            (260, 320, 480, 580),
            (20, 320, 240, 580),
        ):
            cv2.rectangle(clean, (x1, y1), (x2, y2), 175, -1)
            cv2.rectangle(clean, (x1, y1), (x2, y2), 25, 3)
        for center in centers:
            cv2.ellipse(clean, center, (65, 85), 0, 0, 360, 255, -1)
            cv2.ellipse(clean, center, (65, 85), 0, 0, 360, 20, 3)
    source = clean.copy()
    regions: list[TextRegion] = []
    for index, (x, y) in enumerate(centers):
        box = BoundingBox(x1=x - 20, y1=y - 35, x2=x + 20, y2=y + 35)
        regions.append(
            TextRegion(
                id=f"r{index + 1}",
                source_bbox=box,
                clean_bbox=box,
                detection_status=ProcessingStatus.SUCCESS,
            )
        )
        cv2.line(source, (x, y - 30), (x, y + 30), 15, 4)
    write_png(tmp_path / "Original" / "001.png", source)
    write_png(tmp_path / "Clean" / "001.png", clean)
    document = ProjectDocument.create(tmp_path / "project.json", "M3 synthetic")
    document.project.pages = [
        Page(
            id="page_test",
            source_path="Original/001.png",
            source_size=ImageSize(width=width, height=height),
            clean_path="Clean/001.png",
            clean_size=ImageSize(width=width, height=height),
            pairing_method=PairingMethod.FILENAME,
            pairing_confidence=1.0,
            pairing_status=ProcessingStatus.SUCCESS,
            registration=_identity_registration(width, height),
            regions=regions,
        )
    ]
    document.save()
    return document


def test_structure_finds_four_panels_bubbles_and_japanese_order(tmp_path: Path) -> None:
    document = _project(tmp_path)
    source_path = tmp_path / "Original" / "001.png"
    clean_path = tmp_path / "Clean" / "001.png"
    before = (file_sha256(source_path), file_sha256(clean_path))

    result = analyze_structure(document, "page_test")

    assert result.status is ProcessingStatus.SUCCESS
    assert result.panels == 4
    assert result.bubbles == 4
    page = document.project.page_by_id("page_test")
    assert page.reading_order == ["r1", "r2", "r3", "r4"]
    assert [page.region_by_id(name).reading_order_index for name in page.reading_order] == list(
        range(4)
    )
    assert all(region.panel_id and region.bubble_id for region in page.active_regions())
    assert all(bubble.safe_polygon for bubble in page.bubbles)
    assert all(bubble.kind is BubbleKind.SPEECH for bubble in page.bubbles)
    assert (file_sha256(source_path), file_sha256(clean_path)) == before

    ids = ([panel.id for panel in page.panels], [bubble.id for bubble in page.bubbles])
    assert analyze_structure(document, "page_test").cached
    assert not analyze_structure(document, "page_test", force=True).cached
    assert ([panel.id for panel in page.panels], [bubble.id for bubble in page.bubbles]) == ids
    loaded = ProjectDocument.load(document.path).project.page_by_id("page_test")
    assert loaded.reading_order == page.reading_order
    assert loaded.bubbles[0].safe_polygon


def test_unframed_and_unenclosed_regions_remain_explicit_review(tmp_path: Path) -> None:
    document = _project(tmp_path, four_panels=False)
    result = analyze_structure(document, "page_test")
    page = document.project.page_by_id("page_test")

    assert result.status is ProcessingStatus.NEEDS_REVIEW
    assert result.panels == 1
    assert result.bubbles == 0
    assert set(page.reading_order) == {"r1", "r2", "r3", "r4"}
    assert any("no enclosed bubble" in warning for warning in result.warnings)
    assert all(region.bubble_id is None for region in page.active_regions())


def test_tall_right_panel_precedes_higher_left_panel(tmp_path: Path) -> None:
    document = _project(tmp_path)
    page = document.project.page_by_id("page_test")
    clean = np.full((600, 500), 255, dtype=np.uint8)
    for x1, y1, x2, y2 in (
        (260, 20, 480, 580),
        (20, 20, 240, 280),
        (20, 320, 240, 580),
    ):
        cv2.rectangle(clean, (x1, y1), (x2, y2), 175, -1)
        cv2.rectangle(clean, (x1, y1), (x2, y2), 25, 3)
    centers = [(370, 450), (130, 150), (130, 450)]
    source = clean.copy()
    page.regions = []
    for index, (x, y) in enumerate(centers):
        cv2.ellipse(clean, (x, y), (60, 75), 0, 0, 360, 255, -1)
        cv2.ellipse(clean, (x, y), (60, 75), 0, 0, 360, 20, 3)
        box = BoundingBox(x1=x - 15, y1=y - 25, x2=x + 15, y2=y + 25)
        page.regions.append(
            TextRegion(id=f"r{index + 1}", source_bbox=box, clean_bbox=box)
        )
        cv2.line(source, (x, y - 20), (x, y + 20), 15, 4)
    write_png(tmp_path / "Original" / "001.png", source)
    write_png(tmp_path / "Clean" / "001.png", clean)
    document.save()

    result = analyze_structure(document, page.id)

    assert result.panels == 3
    assert page.reading_order == ["r1", "r2", "r3"]


def test_white_panel_interior_is_not_mistaken_for_bubble(tmp_path: Path) -> None:
    document = _project(tmp_path)
    page = document.project.page_by_id("page_test")
    clean = np.full((600, 500), 255, dtype=np.uint8)
    for x1, y1, x2, y2 in (
        (260, 20, 480, 280),
        (20, 20, 240, 280),
        (260, 320, 480, 580),
        (20, 320, 240, 580),
    ):
        cv2.rectangle(clean, (x1, y1), (x2, y2), 15, 4)
    source = clean.copy()
    for region in page.regions:
        box = region.source_bbox
        cv2.line(source, (box.x1 + 5, box.y1 + 5), (box.x2 - 5, box.y2 - 5), 15, 3)
    write_png(tmp_path / "Original" / "001.png", source)
    write_png(tmp_path / "Clean" / "001.png", clean)

    result = analyze_structure(document, page.id)

    assert result.panels == 4
    assert result.bubbles == 0
    assert result.status is ProcessingStatus.NEEDS_REVIEW
    assert all(region.bubble_id is None for region in page.active_regions())


def test_partly_inked_panel_interior_is_not_mistaken_for_bubble(tmp_path: Path) -> None:
    """Panel artwork can lower white pixel area without shrinking its outline."""
    document = _project(tmp_path)
    page = document.project.page_by_id("page_test")
    assert analyze_structure(document, page.id).bubbles == 4
    clean = np.full((600, 500), 255, dtype=np.uint8)
    for x1, y1, x2, y2 in (
        (260, 20, 480, 280),
        (20, 20, 240, 280),
        (260, 320, 480, 580),
        (20, 320, 240, 580),
    ):
        cv2.rectangle(clean, (x1, y1), (x2, y2), 15, 4)
        for left in (x1 + 10, x2 - 78):
            for top in (y1 + 10, y2 - 95):
                cv2.rectangle(clean, (left, top), (left + 68, top + 85), 25, -1)
    source = clean.copy()
    for region in page.regions:
        box = region.source_bbox
        cv2.line(source, (box.x1 + 5, box.y1 + 5), (box.x2 - 5, box.y2 - 5), 15, 3)
    write_png(tmp_path / "Original" / "001.png", source)
    write_png(tmp_path / "Clean" / "001.png", clean)

    # The connected white interior contains less than 72% of the panel's
    # pixels, so a pixel-area-only guard cannot identify it as panel space.
    _, labels, stats, _ = cv2.connectedComponentsWithStats(
        (clean >= 250).astype(np.uint8), connectivity=8
    )
    label = int(labels[150, 370])
    assert 0 < label
    assert stats[label, cv2.CC_STAT_AREA] < 0.72 * 220 * 260

    result = analyze_structure(document, page.id)

    assert result.panels == 4
    assert result.bubbles == 0
    assert result.status is ProcessingStatus.NEEDS_REVIEW
    assert all(region.bubble_id is None for region in page.active_regions())


def test_page_scale_white_artwork_remains_unassigned(tmp_path: Path) -> None:
    document = _project(tmp_path, four_panels=False)
    page = document.project.page_by_id("page_test")
    page.regions = [page.regions[0]]
    clean = np.full((600, 500), 255, dtype=np.uint8)
    cv2.rectangle(clean, (20, 20), (480, 580), 175, -1)
    cv2.rectangle(clean, (20, 20), (480, 580), 25, 3)
    cv2.rectangle(clean, (260, 70), (460, 300), 255, -1)
    source = clean.copy()
    cv2.line(source, (370, 120), (370, 180), 15, 4)
    write_png(tmp_path / "Original" / "001.png", source)
    write_png(tmp_path / "Clean" / "001.png", clean)
    document.save()

    result = analyze_structure(document, page.id)

    assert result.panels == 1
    assert result.bubbles == 0
    assert result.status is ProcessingStatus.NEEDS_REVIEW
    assert page.regions[0].bubble_id is None


def test_manual_corrections_persist_and_invalid_order_is_rejected(tmp_path: Path) -> None:
    document = _project(tmp_path)
    analyze_structure(document, "page_test")
    page = document.project.page_by_id("page_test")
    panel = next(panel for panel in page.panels if panel.clean_bbox.x1 > 250)
    moved = BoundingBox(x1=255, y1=18, x2=482, y2=285)
    set_panel_bbox(document, page.id, panel.id, moved)
    assert panel.clean_bbox == moved
    assert panel.source_bbox == moved
    assert panel.status is ProcessingStatus.MANUAL_CONFIRMED

    bubble = page.bubbles[0]
    polygon = [(310, 90), (430, 90), (430, 220), (310, 220)]
    safe = [(320, 100), (420, 100), (420, 210), (320, 210)]
    set_bubble_polygon(document, page.id, bubble.id, polygon, safe, kind=BubbleKind.NARRATION)
    assert bubble.kind is BubbleKind.NARRATION
    assert bubble.status is ProcessingStatus.MANUAL_CONFIRMED
    assign_region(document, page.id, "r1", panel_id=bubble.panel_id, bubble_id=bubble.id)
    assert page.region_by_id("r1").bubble_id == bubble.id

    manual_order = ["r2", "r1", "r4", "r3"]
    set_reading_order(document, page.id, manual_order)
    with pytest.raises(StructureError, match="each active region"):
        set_reading_order(document, page.id, ["r2", "r1", "r1", "r3"])
    assert analyze_structure(document, page.id).cached
    assert page.reading_order == manual_order
    loaded = ProjectDocument.load(document.path).project.page_by_id(page.id)
    assert loaded.reading_order == manual_order
    assert any(panel.status is ProcessingStatus.MANUAL_CONFIRMED for panel in loaded.panels)


def test_manual_bubble_can_supply_missing_boundary(tmp_path: Path) -> None:
    document = _project(tmp_path, four_panels=False)
    page = document.project.page_by_id("page_test")
    analyze_structure(document, page.id)
    bubble = add_bubble(
        document,
        page.id,
        [(325, 100), (415, 100), (415, 200), (325, 200)],
        [(335, 110), (405, 110), (405, 190), (335, 190)],
        kind=BubbleKind.SPEECH,
    )
    assert bubble.status is ProcessingStatus.MANUAL_CONFIRMED
    assert page.region_by_id("r1").bubble_id == bubble.id
    assert analyze_structure(document, page.id, force=True).status is ProcessingStatus.NEEDS_REVIEW
    assert any(item.id == bubble.id for item in page.bubbles)


def _add_exportable_layouts(page: Page) -> None:
    font_path, _ = find_cjk_font()
    for region in page.active_regions():
        region.translation = TranslationRecord(text="hi", status=TranslationStatus.MANUAL_CONFIRMED)
        region.layout = LayoutRecord(
            clean_bbox=region.clean_bbox,
            lines=["hi"],
            font_path=font_path,
            font_size=12,
            status=ProcessingStatus.SUCCESS,
        )


def test_reanalysis_invalidates_only_layouts_with_changed_geometry(tmp_path: Path) -> None:
    document = _project(tmp_path)
    page = document.project.page_by_id("page_test")
    analyze_structure(document, page.id)
    _add_exportable_layouts(page)
    document.save()
    render_page(document, page.id, tmp_path / "before.png")

    clean_path = tmp_path / "Clean" / "001.png"
    clean = cv2.imread(str(clean_path), cv2.IMREAD_GRAYSCALE)
    cv2.ellipse(clean, (370, 150), (68, 88), 0, 0, 360, 175, -1)
    cv2.ellipse(clean, (370, 150), (55, 75), 0, 0, 360, 255, -1)
    cv2.ellipse(clean, (370, 150), (55, 75), 0, 0, 360, 20, 3)
    write_png(clean_path, clean)

    analyze_structure(document, page.id, force=True)

    assert page.region_by_id("r1").layout is None
    assert page.region_by_id("r2").layout is not None
    assert ProjectDocument.load(document.path).project.page_by_id(page.id).region_by_id("r1").layout is None
    with pytest.raises(ValueError, match="no text layout"):
        render_page(document, page.id, tmp_path / "stale.png")
    assert not (tmp_path / "stale.png").exists()


def test_manual_structure_edit_invalidates_previous_layouts(tmp_path: Path) -> None:
    document = _project(tmp_path)
    page = document.project.page_by_id("page_test")
    analyze_structure(document, page.id)
    _add_exportable_layouts(page)
    document.save()
    render_page(document, page.id, tmp_path / "before.png")

    bubble = next(item for item in page.bubbles if page.region_by_id("r1").bubble_id == item.id)
    set_bubble_polygon(
        document,
        page.id,
        bubble.id,
        [(310, 90), (430, 90), (430, 220), (310, 220)],
        [(320, 100), (420, 100), (420, 210), (320, 210)],
    )

    assert all(region.layout is None for region in page.active_regions())
    with pytest.raises(ValueError, match="no text layout"):
        render_page(document, page.id, tmp_path / "stale.png")
    assert not (tmp_path / "stale.png").exists()


@pytest.mark.parametrize("edit", ["panel", "association"])
def test_other_manual_structure_edits_invalidate_layouts(tmp_path: Path, edit: str) -> None:
    document = _project(tmp_path)
    page = document.project.page_by_id("page_test")
    analyze_structure(document, page.id)
    _add_exportable_layouts(page)
    document.save()

    if edit == "panel":
        panel = next(item for item in page.panels if item.id == page.region_by_id("r1").panel_id)
        set_panel_bbox(document, page.id, panel.id, panel.clean_bbox)
    else:
        region = page.region_by_id("r1")
        assign_region(document, page.id, region.id, panel_id=region.panel_id, bubble_id=None)

    assert all(region.layout is None for region in page.active_regions())
    with pytest.raises(ValueError, match="no text layout"):
        render_page(document, page.id, tmp_path / "stale.png")
