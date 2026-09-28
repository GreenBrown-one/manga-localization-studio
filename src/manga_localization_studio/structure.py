"""Conservative M3 panel, bubble and Japanese reading-order analysis.

All geometry in this module is in Clean space. Original and Clean are only read;
the proposed geometry and its review state are saved in project.json. The
heuristics deliberately abstain when a gutter or bubble boundary is unclear.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import ceil, floor
from typing import TypeVar

import cv2
import numpy as np

from .cache import file_sha256, stable_hash
from .imaging import read_image
from .models import (
    BoundingBox,
    Bubble,
    BubbleKind,
    Page,
    Panel,
    ProcessingStatus,
    TextRegion,
)
from .persistence import ProjectDocument
from .registration import transform_bbox

STRUCTURE_VERSION = "m3-gutter-bubble-4"
_MAX_AUTOMATIC_BUBBLE_PAGE_FRACTION = 0.10
_MANUAL_ORDER = "Structure: manual reading order confirmed"
_MANUAL_LINK = "Structure: manual panel/bubble association confirmed"


class StructureError(ValueError):
    """The page cannot be analysed without risking misleading structure."""


@dataclass(frozen=True, slots=True)
class StructureSummary:
    page_id: str
    status: ProcessingStatus
    panels: int
    bubbles: int
    ordered_regions: int
    cached: bool = False
    warnings: tuple[str, ...] = ()


def _bbox(x1: int, y1: int, x2: int, y2: int) -> BoundingBox:
    return BoundingBox(x1=int(x1), y1=int(y1), x2=int(x2), y2=int(y2))


def _intersection(left: BoundingBox, right: BoundingBox) -> int:
    return max(0, min(left.x2, right.x2) - max(left.x1, right.x1)) * max(
        0, min(left.y2, right.y2) - max(left.y1, right.y1)
    )


def _iou(left: BoundingBox, right: BoundingBox) -> float:
    intersect = _intersection(left, right)
    union = left.area + right.area - intersect
    return intersect / union if union else 0.0


def _polygon_bbox(polygon: list[tuple[int, int]]) -> BoundingBox:
    return _bbox(
        min(point[0] for point in polygon),
        min(point[1] for point in polygon),
        max(point[0] for point in polygon) + 1,
        max(point[1] for point in polygon) + 1,
    )


def _center(box: BoundingBox) -> tuple[float, float]:
    return (box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2


def _inside(polygon: list[tuple[int, int]], point: tuple[float, float]) -> bool:
    if len(polygon) < 3:
        return False
    contour = np.asarray(polygon, dtype=np.int32).reshape(-1, 1, 2)
    return cv2.pointPolygonTest(contour, point, False) >= 0


def _clean_box(page: Page, region: TextRegion) -> BoundingBox | None:
    if region.clean_bbox is not None:
        return region.clean_bbox
    if page.registration is None or page.clean_size is None:
        return None
    try:
        mapped = transform_bbox(
            page.registration.matrix,
            tuple(float(value) for value in region.source_bbox.as_tuple()),
            clip_size=page.clean_size,
        )
        x1, y1, x2, y2 = mapped
        left, top = max(0, floor(x1)), max(0, floor(y1))
        right = min(page.clean_size.width, ceil(x2))
        bottom = min(page.clean_size.height, ceil(y2))
        return _bbox(left, top, right, bottom) if left < right and top < bottom else None
    except (cv2.error, ValueError):
        return None


def _source_box(page: Page, clean_box: BoundingBox) -> BoundingBox | None:
    if page.registration is None:
        return None
    try:
        inverse = np.linalg.inv(np.asarray(page.registration.matrix, dtype=np.float64))
        x1, y1, x2, y2 = transform_bbox(
            inverse,
            tuple(float(value) for value in clean_box.as_tuple()),
            clip_size=page.source_size,
        )
        left, top = max(0, floor(x1)), max(0, floor(y1))
        right = min(page.source_size.width, ceil(x2))
        bottom = min(page.source_size.height, ceil(y2))
        return _bbox(left, top, right, bottom) if left < right and top < bottom else None
    except (cv2.error, np.linalg.LinAlgError, ValueError):
        return None


def _ink_mask(clean: np.ndarray) -> np.ndarray:
    background = int(np.percentile(clean, 90))
    threshold = min(246, max(180, background - 12))
    return clean < threshold


def _trim_to_ink(ink: np.ndarray, box: BoundingBox) -> BoundingBox | None:
    ys, xs = np.nonzero(ink[box.y1 : box.y2, box.x1 : box.x2])
    if len(xs) < 40:
        return None
    return _bbox(
        box.x1 + int(xs.min()),
        box.y1 + int(ys.min()),
        box.x1 + int(xs.max()) + 1,
        box.y1 + int(ys.max()) + 1,
    )


def _runs(values: np.ndarray) -> list[tuple[int, int]]:
    padded = np.pad(values.astype(np.int8), (1, 1))
    changes = np.diff(padded)
    return list(zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1), strict=True))


def _gutter_cut(ink: np.ndarray, box: BoundingBox, horizontal: bool) -> tuple[int, int] | None:
    crop = ink[box.y1 : box.y2, box.x1 : box.x2]
    length = box.height if horizontal else box.width
    cross = box.width if horizontal else box.height
    if length < 45 or cross < 40:
        return None
    projection = crop.sum(axis=1 if horizontal else 0) / cross
    low = projection <= 0.035
    min_gap = max(5, round(length * 0.012))
    candidates: list[tuple[float, int, int]] = []
    for start, end in _runs(low):
        if end - start < min_gap or start < length * 0.14 or end > length * 0.86:
            continue
        # A true gutter normally has long, dark panel edges on both sides.
        # Bubble interiors and empty areas rarely have this pair of edges.
        near_left = projection[max(0, start - 5) : start]
        near_right = projection[end : min(length, end + 5)]
        if not len(near_left) or not len(near_right):
            continue
        left_edge = float(np.max(near_left))
        right_edge = float(np.max(near_right))
        if min(left_edge, right_edge) < 0.22:
            continue
        if horizontal:
            first = _bbox(box.x1, box.y1, box.x2, box.y1 + start)
            second = _bbox(box.x1, box.y1 + end, box.x2, box.y2)
        else:
            first = _bbox(box.x1, box.y1, box.x1 + start, box.y2)
            second = _bbox(box.x1 + end, box.y1, box.x2, box.y2)
        first_ink = _trim_to_ink(ink, first)
        second_ink = _trim_to_ink(ink, second)
        if first_ink is None or second_ink is None:
            continue
        min_fraction = 0.12
        if horizontal and min(first_ink.height, second_ink.height) < min_fraction * box.height:
            continue
        if not horizontal and min(first_ink.width, second_ink.width) < min_fraction * box.width:
            continue
        score = (end - start) / length + min(left_edge, right_edge) * 0.1
        candidates.append((score, start, end))
    if not candidates:
        return None
    _, start, end = max(candidates, key=lambda item: (item[0], -item[1]))
    offset = box.y1 if horizontal else box.x1
    return offset + start, offset + end


def _panel_boxes(clean: np.ndarray) -> tuple[list[BoundingBox], bool]:
    height, width = clean.shape
    ink = _ink_mask(clean)
    content = _trim_to_ink(ink, _bbox(0, 0, width, height))
    if content is None:
        return [_bbox(0, 0, width, height)], False
    leaves: list[BoundingBox] = []
    split_found = False

    def recurse(box: BoundingBox, depth: int) -> None:
        nonlocal split_found
        if depth >= 5 or len(leaves) >= 16:
            leaves.append(box)
            return
        # Top/bottom rows precede right/left columns. A tall panel spanning
        # several rows prevents a horizontal cut and is handled as a column.
        for horizontal in (True, False):
            cut = _gutter_cut(ink, box, horizontal)
            if cut is None:
                continue
            start, end = cut
            if horizontal:
                halves = (
                    _bbox(box.x1, box.y1, box.x2, start),
                    _bbox(box.x1, end, box.x2, box.y2),
                )
            else:
                halves = (
                    _bbox(box.x1, box.y1, start, box.y2),
                    _bbox(end, box.y1, box.x2, box.y2),
                )
            trimmed = [_trim_to_ink(ink, part) for part in halves]
            if any(part is None for part in trimmed):
                continue
            split_found = True
            for part in trimmed:
                assert part is not None
                recurse(part, depth + 1)
            return
        leaves.append(box)

    recurse(content, 0)
    return leaves, split_found


def _framed(clean: np.ndarray, box: BoundingBox) -> bool:
    ink = _ink_mask(clean)
    rim = max(2, min(box.width, box.height) // 100)
    top = float(ink[box.y1 : min(box.y2, box.y1 + rim), box.x1 : box.x2].mean())
    bottom = float(ink[max(box.y1, box.y2 - rim) : box.y2, box.x1 : box.x2].mean())
    left = float(ink[box.y1 : box.y2, box.x1 : min(box.x2, box.x1 + rim)].mean())
    right = float(ink[box.y1 : box.y2, max(box.x1, box.x2 - rim) : box.x2].mean())
    return min(top, bottom, left, right) >= 0.2


def _contour_polygon(mask: np.ndarray, x_offset: int, y_offset: int) -> list[tuple[int, int]]:
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    contour = max(contours, key=cv2.contourArea)
    epsilon = max(1.0, 0.005 * cv2.arcLength(contour, True))
    outline = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2)
    return [(int(x) + x_offset, int(y) + y_offset) for x, y in outline]


@dataclass(frozen=True, slots=True)
class _BubbleProposal:
    polygon: list[tuple[int, int]]
    safe_polygon: list[tuple[int, int]]
    kind: BubbleKind
    confidence: float
    region_ids: frozenset[str]


def _bubble_proposals(clean: np.ndarray, page: Page) -> list[_BubbleProposal]:
    height, width = clean.shape
    page_area = width * height
    proposals: list[_BubbleProposal] = []
    # Several thresholds allow white or lightly tinted Clean bubbles. A
    # candidate must contain the former text location and be enclosed.
    unmatched = page.active_regions()
    for level in (250, 242, 230):
        if not unmatched:
            break
        count, labels, stats, _ = cv2.connectedComponentsWithStats(
            (clean >= level).astype(np.uint8), connectivity=8
        )
        next_unmatched: list[TextRegion] = []
        for region in unmatched:
            box = _clean_box(page, region)
            if box is None:
                continue
            cx = max(0, min(width - 1, int((box.x1 + box.x2) / 2)))
            cy = max(0, min(height - 1, int((box.y1 + box.y2) / 2)))
            label = int(labels[cy, cx])
            if label <= 0 or label >= count:
                next_unmatched.append(region)
                continue
            x, y, w, h, area = (int(value) for value in stats[label])
            if x <= 0 or y <= 0 or x + w >= width or y + h >= height:
                next_unmatched.append(region)
                continue
            if area < max(70, box.area * 1.08) or area > page_area * 0.35:
                next_unmatched.append(region)
                continue
            # A disconnected fragment of panel background can be much less
            # than 35% of the page by *pixel* area, yet have a large outline.
            # Large genuine balloons also require manual confirmation because
            # this threshold cannot distinguish them from white artwork.
            if w * h > page_area * _MAX_AUTOMATIC_BUBBLE_PAGE_FRACTION:
                next_unmatched.append(region)
                continue
            if w < box.width * 0.85 or h < box.height * 0.85:
                next_unmatched.append(region)
                continue
            # A white panel interior is also an enclosed light component.
            # Its frame is not a usable speech-bubble boundary.
            panel_id, _ = _best_panel(page, box)
            if panel_id is not None:
                panel = next(item for item in page.panels if item.id == panel_id)
                component_box = _bbox(x, y, x + w, y + h)
                # Artwork can occupy much of a panel while its remaining
                # white space still reaches almost every edge. Pixel area
                # alone then makes the panel interior look like a balloon.
                # A near-panel-sized component is unsafe to associate with
                # any text, even if a truly large balloon is thereby missed.
                if (
                    area >= panel.clean_bbox.area * 0.72
                    or _iou(component_box, panel.clean_bbox) >= 0.75
                ):
                    next_unmatched.append(region)
                    continue
            local = (labels[y : y + h, x : x + w] == label).astype(np.uint8) * 255
            polygon = _contour_polygon(local, x, y)
            if len(polygon) < 3:
                next_unmatched.append(region)
                continue
            margin = max(2, min(10, round(min(w, h) * 0.025)))
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margin + 1,) * 2)
            safe = cv2.erode(local, kernel)
            safe_polygon = _contour_polygon(safe, x, y)
            if len(safe_polygon) < 3:
                next_unmatched.append(region)
                continue
            contour = np.asarray(polygon, dtype=np.int32).reshape(-1, 1, 2)
            approx = cv2.approxPolyDP(contour, 0.025 * cv2.arcLength(contour, True), True)
            rectangularity = float(cv2.contourArea(contour)) / max(1, w * h)
            kind = (
                BubbleKind.NARRATION
                if len(approx) <= 6 and rectangularity >= 0.82
                else BubbleKind.SPEECH
            )
            confidence = min(0.9, max(0.55, 0.55 + rectangularity * 0.35))
            candidate = _BubbleProposal(
                polygon, safe_polygon, kind, confidence, frozenset({region.id})
            )
            candidate_box = _polygon_bbox(candidate.polygon)
            match = next(
                (
                    index
                    for index, existing in enumerate(proposals)
                    if _iou(_polygon_bbox(existing.polygon), candidate_box) >= 0.7
                ),
                None,
            )
            if match is None:
                proposals.append(candidate)
            else:
                existing = proposals[match]
                proposals[match] = _BubbleProposal(
                    existing.polygon,
                    existing.safe_polygon,
                    existing.kind,
                    existing.confidence,
                    existing.region_ids | {region.id},
                )
        unmatched = next_unmatched
    return proposals


def _allocate_id(page: Page, kind: str, used: set[str]) -> str:
    index = 1
    while True:
        candidate = f"{page.id}_{kind}_{index:04d}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        index += 1


T = TypeVar("T")


def _japanese_order(
    objects: list[T], box_of: Callable[[T], BoundingBox], *, horizontal_first: bool = True
) -> tuple[list[T], bool]:
    """Sort non-overlapping rectangles by spatial cuts, then flag ambiguous overlap."""
    if len(objects) < 2:
        return objects[:], False
    boxes = [box_of(item) for item in objects]
    axes = ("y", "x") if horizontal_first else ("x", "y")
    for axis in axes:
        coordinates = sorted(
            {value for box in boxes for value in ((box.y1, box.y2) if axis == "y" else (box.x1, box.x2))}
        )
        candidates: list[tuple[int, int, list[T], list[T]]] = []
        for left_edge, right_edge in zip(coordinates, coordinates[1:], strict=False):
            if left_edge >= right_edge:
                continue
            first: list[T] = []
            second: list[T] = []
            for item, box in zip(objects, boxes, strict=True):
                start, end = (box.y1, box.y2) if axis == "y" else (box.x1, box.x2)
                if end <= left_edge:
                    first.append(item)
                elif start >= right_edge:
                    second.append(item)
                else:
                    break
            else:
                if first and second:
                    candidates.append((right_edge - left_edge, left_edge, first, second))
        if candidates:
            _, _, first, second = max(candidates, key=lambda entry: (entry[0], -entry[1]))
            first_order, first_ambiguous = _japanese_order(
                first, box_of, horizontal_first=horizontal_first
            )
            second_order, second_ambiguous = _japanese_order(
                second, box_of, horizontal_first=horizontal_first
            )
            if axis == "x":
                return second_order + first_order, first_ambiguous or second_ambiguous
            return first_order + second_order, first_ambiguous or second_ambiguous
    # Overlapping or touching bounds do not support a reliable geometric order.
    return sorted(objects, key=lambda item: (box_of(item).y1, -box_of(item).x1)), True


def _best_panel(page: Page, box: BoundingBox) -> tuple[str | None, bool]:
    candidates = sorted(
        ((_intersection(panel.clean_bbox, box) / box.area, panel.id) for panel in page.panels),
        reverse=True,
    )
    if not candidates or candidates[0][0] < 0.2:
        return None, True
    ambiguous = len(candidates) > 1 and candidates[1][0] >= candidates[0][0] * 0.75
    return candidates[0][1], ambiguous


def _refresh_links_and_order(page: Page, *, preserve_manual_order: bool = True) -> list[str]:
    warnings: list[str] = []
    panel_ids = {panel.id for panel in page.panels}
    bubble_ids = {bubble.id for bubble in page.bubbles}
    for bubble in page.bubbles:
        if bubble.status is ProcessingStatus.MANUAL_CONFIRMED and bubble.panel_id in panel_ids:
            assigned = next(panel for panel in page.panels if panel.id == bubble.panel_id)
            if _intersection(assigned.clean_bbox, _polygon_bbox(bubble.polygon)) == 0:
                warnings.append(f"manual bubble {bubble.id} lies outside its assigned panel")
            continue
        bubble.panel_id, ambiguous = _best_panel(page, _polygon_bbox(bubble.polygon))
        if ambiguous:
            bubble.status = ProcessingStatus.NEEDS_REVIEW
            warnings.append(f"bubble {bubble.id} has an uncertain panel")
    for region in page.active_regions():
        if (
            _MANUAL_LINK in region.warnings
            and (region.panel_id is None or region.panel_id in panel_ids)
            and (region.bubble_id is None or region.bubble_id in bubble_ids)
        ):
            continue
        if _MANUAL_LINK in region.warnings:
            region.warnings.remove(_MANUAL_LINK)
            warnings.append(f"region {region.id} manual association needs review after geometry changed")
        box = _clean_box(page, region)
        if box is None:
            region.panel_id = None
            region.bubble_id = None
            warnings.append(f"region {region.id} has no valid Clean-space box")
            continue
        point = _center(box)
        containing = [bubble for bubble in page.bubbles if _inside(bubble.polygon, point)]
        if containing:
            containing.sort(key=lambda bubble: (_polygon_bbox(bubble.polygon).area, bubble.id))
            region.bubble_id = containing[0].id
            region.panel_id = containing[0].panel_id
            if not _inside(containing[0].safe_polygon, point):
                warnings.append(f"region {region.id} lies outside its bubble's safe area")
            if len(containing) > 1:
                warnings.append(f"region {region.id} overlaps several bubbles")
        else:
            region.bubble_id = None
            region.panel_id, ambiguous = _best_panel(page, box)
            warnings.append(f"region {region.id} has no enclosed bubble")
            if ambiguous:
                warnings.append(f"region {region.id} has an uncertain panel")
    active_ids = {region.id for region in page.active_regions()}
    if preserve_manual_order and _MANUAL_ORDER in page.warnings and set(page.reading_order) == active_ids:
        order = page.reading_order[:]
    else:
        panel_order, ambiguous = _japanese_order(page.panels, lambda panel: panel.clean_bbox)
        if ambiguous:
            warnings.append("panel reading order is geometrically ambiguous")
        order = []
        seen: set[str] = set()
        for panel in panel_order:
            bubbles = [bubble for bubble in page.bubbles if bubble.panel_id == panel.id]
            loose = [
                region
                for region in page.active_regions()
                if region.panel_id == panel.id and region.bubble_id is None
            ]
            nodes: list[tuple[BoundingBox, Bubble | TextRegion]] = [
                (_polygon_bbox(bubble.polygon), bubble) for bubble in bubbles
            ] + [(_clean_box(page, region) or region.source_bbox, region) for region in loose]
            node_order, node_ambiguous = _japanese_order(nodes, lambda item: item[0])
            if node_ambiguous:
                warnings.append(f"panel {panel.id} contains overlapping reading-order nodes")
            for _, node in node_order:
                if isinstance(node, TextRegion):
                    if node.id not in seen:
                        order.append(node.id)
                        seen.add(node.id)
                else:
                    members = [
                        region
                        for region in page.active_regions()
                        if region.bubble_id == node.id
                    ]
                    region_order, region_ambiguous = _japanese_order(
                        members,
                        lambda region: _clean_box(page, region) or region.source_bbox,
                        horizontal_first=False,
                    )
                    if region_ambiguous:
                        warnings.append(f"bubble {node.id} contains ambiguous text order")
                    for member in region_order:
                        if member.id not in seen:
                            order.append(member.id)
                            seen.add(member.id)
        remaining = [region for region in page.active_regions() if region.id not in seen]
        if remaining:
            warnings.append("some regions could not be placed in a panel; fallback order used")
            fallback, _ = _japanese_order(
                remaining,
                lambda region: _clean_box(page, region) or region.source_bbox,
            )
            order.extend(region.id for region in fallback)
        if _MANUAL_ORDER in page.warnings:
            warnings.append("manual reading order needs review after region changes")
    page.reading_order = order
    index_by_id = {region_id: index for index, region_id in enumerate(order)}
    for region in page.regions:
        region.reading_order_index = index_by_id.get(region.id)
        if not region.active:
            region.panel_id = None
            region.bubble_id = None
    return warnings


def _summary(page: Page, warnings: list[str], *, cached: bool = False) -> StructureSummary:
    review = bool(warnings) or any(
        item.status is ProcessingStatus.NEEDS_REVIEW for item in [*page.panels, *page.bubbles]
    )
    return StructureSummary(
        page_id=page.id,
        status=ProcessingStatus.NEEDS_REVIEW if review else ProcessingStatus.SUCCESS,
        panels=len(page.panels),
        bubbles=len(page.bubbles),
        ordered_regions=len(page.reading_order),
        cached=cached,
        warnings=tuple(warnings),
    )


def _fingerprint(document: ProjectDocument, page: Page) -> str:
    source_path = document.resolve_path(page.source_path)
    clean_path = document.resolve_path(page.clean_path)
    if source_path is None or clean_path is None:
        raise StructureError(f"page {page.id} needs an Original/Clean pair")
    if page.registration is None:
        raise StructureError(f"page {page.id} needs Original-to-Clean registration")
    regions = [
        (region.id, region.active, region.source_bbox.as_tuple(),
         region.clean_bbox.as_tuple() if region.clean_bbox else None)
        for region in page.regions
    ]
    return stable_hash(
        STRUCTURE_VERSION,
        file_sha256(source_path),
        file_sha256(clean_path),
        page.registration.matrix,
        regions,
    )


def _layout_geometry(page: Page, region: TextRegion) -> tuple[object, ...]:
    """Capture the Clean-space geometry a saved placement relies on."""
    bubble = next((item for item in page.bubbles if item.id == region.bubble_id), None)
    panel = next((item for item in page.panels if item.id == region.panel_id), None)
    return (
        _clean_box(page, region),
        region.panel_id,
        panel.clean_bbox if panel is not None else None,
        region.bubble_id,
        tuple(bubble.polygon) if bubble is not None else None,
        tuple(bubble.safe_polygon) if bubble is not None else None,
        bubble.status if bubble is not None else None,
    )


def analyze_structure(
    document: ProjectDocument, page_id: str, *, force: bool = False
) -> StructureSummary:
    """Analyze one page and save structure; uncertain geometry remains reviewable."""
    page = document.project.page_by_id(page_id)
    previous = page.model_copy(deep=True)
    fingerprint = _fingerprint(document, page)
    if not force and page.structure_input_hash == fingerprint:
        warnings = [item.removeprefix("Structure: ") for item in page.warnings if item.startswith("Structure: ") and item != _MANUAL_ORDER]
        return _summary(page, warnings, cached=True)
    try:
        source = read_image(document.resolve_path(page.source_path), cv2.IMREAD_GRAYSCALE)
        clean = read_image(document.resolve_path(page.clean_path), cv2.IMREAD_GRAYSCALE)
        if source.shape != (page.source_size.height, page.source_size.width):
            raise StructureError("Original dimensions changed after import")
        if page.clean_size is None or clean.shape != (page.clean_size.height, page.clean_size.width):
            raise StructureError("Clean dimensions changed after import")
        panel_boxes, split_found = _panel_boxes(clean)
        old_panels = page.panels[:]
        panel_ids = {panel.id for panel in old_panels}
        new_panels = [panel for panel in old_panels if panel.status is ProcessingStatus.MANUAL_CONFIRMED]
        for box in panel_boxes:
            if any(_iou(box, panel.clean_bbox) >= 0.5 for panel in new_panels):
                continue
            match = next((panel for panel in old_panels if _iou(box, panel.clean_bbox) >= 0.5 and panel not in new_panels), None)
            frame = _framed(clean, box)
            confidence = 0.82 if split_found else (0.7 if frame else 0.35)
            status = ProcessingStatus.SUCCESS if split_found or frame else ProcessingStatus.NEEDS_REVIEW
            new_panels.append(
                Panel(
                    id=match.id if match else _allocate_id(page, "panel", panel_ids),
                    clean_bbox=box,
                    source_bbox=_source_box(page, box),
                    confidence=confidence,
                    status=status,
                )
            )
        # Panel and bubble IDs are cross-validated with region links on every
        # assignment. Replace the graph together, then let document.save()
        # validate the complete, refreshed graph before writing it to disk.
        object.__setattr__(page, "panels", new_panels)
        proposals = _bubble_proposals(clean, page)
        old_bubbles = page.bubbles[:]
        bubble_ids = {bubble.id for bubble in old_bubbles}
        new_bubbles = [bubble for bubble in old_bubbles if bubble.status is ProcessingStatus.MANUAL_CONFIRMED]
        for proposal in proposals:
            box = _polygon_bbox(proposal.polygon)
            if any(_iou(box, _polygon_bbox(bubble.polygon)) >= 0.5 for bubble in new_bubbles):
                continue
            match = next((bubble for bubble in old_bubbles if _iou(box, _polygon_bbox(bubble.polygon)) >= 0.5 and bubble not in new_bubbles), None)
            new_bubbles.append(
                Bubble(
                    id=match.id if match else _allocate_id(page, "bubble", bubble_ids),
                    panel_id=None,
                    polygon=proposal.polygon,
                    safe_polygon=proposal.safe_polygon,
                    kind=proposal.kind,
                    confidence=proposal.confidence,
                    status=ProcessingStatus.SUCCESS,
                )
            )
        object.__setattr__(page, "bubbles", new_bubbles)
        warnings = _refresh_links_and_order(page)
        previous_regions = {region.id: region for region in previous.active_regions()}
        for region in page.active_regions():
            old_region = previous_regions.get(region.id)
            if old_region is None or _layout_geometry(previous, old_region) != _layout_geometry(page, region):
                region.layout = None
        if page.registration.status is ProcessingStatus.NEEDS_REVIEW:
            warnings.append("registration needs review; mapped structure may be inaccurate")
        if not split_found and len(page.panels) == 1 and page.panels[0].status is ProcessingStatus.NEEDS_REVIEW:
            warnings.append("no reliable panel boundary was found")
        page.warnings = [
            item for item in page.warnings
            if not item.startswith("Structure: ") or item in {_MANUAL_ORDER}
        ]
        page.warnings.extend(f"Structure: {warning}" for warning in dict.fromkeys(warnings))
        page.structure_input_hash = fingerprint
        document.save()
        return _summary(page, warnings)
    except Exception as exc:
        # Restore the previously valid graph without interim cross-field
        # validation against partially replaced panel/bubble IDs.
        for field in (
            "panels", "bubbles", "reading_order", "structure_input_hash", "regions", "warnings"
        ):
            object.__setattr__(page, field, getattr(previous, field))
        raise StructureError(f"structure analysis failed for {page_id}: {exc}") from exc


def _validate_box(page: Page, box: BoundingBox) -> None:
    if page.clean_size is None or box.x2 > page.clean_size.width or box.y2 > page.clean_size.height:
        raise StructureError("geometry exceeds the Clean image bounds")


def _validate_polygon(page: Page, polygon: list[tuple[int, int]]) -> None:
    if page.clean_size is None or len(polygon) < 3:
        raise StructureError("a polygon needs at least three Clean-space points")
    if any(
        x < 0 or y < 0 or x >= page.clean_size.width or y >= page.clean_size.height
        for x, y in polygon
    ):
        raise StructureError("polygon exceeds the Clean image bounds")
    if cv2.contourArea(np.asarray(polygon, dtype=np.int32).reshape(-1, 1, 2)) < 1:
        raise StructureError("polygon area must be positive")


def _save_manual_change(document: ProjectDocument, page: Page) -> None:
    warnings = _refresh_links_and_order(page)
    # Manual geometry and associations can move text or change its clipping
    # area. Replanning is required before a layout can be exported again.
    for region in page.active_regions():
        region.layout = None
    if page.registration is not None and page.registration.status is ProcessingStatus.NEEDS_REVIEW:
        warnings.append("registration needs review; mapped structure may be inaccurate")
    if len(page.panels) == 1 and page.panels[0].status is ProcessingStatus.NEEDS_REVIEW:
        warnings.append("no reliable panel boundary was found")
    page.warnings = [
        item
        for item in page.warnings
        if not item.startswith("Structure: ") or item == _MANUAL_ORDER
    ]
    page.warnings.extend(f"Structure: {warning}" for warning in dict.fromkeys(warnings))
    document.save()


def set_panel_bbox(
    document: ProjectDocument, page_id: str, panel_id: str, clean_bbox: BoundingBox
) -> Panel:
    """Manually correct a panel while retaining its durable ID."""
    page = document.project.page_by_id(page_id)
    _validate_box(page, clean_bbox)
    panel = next(panel for panel in page.panels if panel.id == panel_id)
    panel.clean_bbox = clean_bbox
    panel.source_bbox = _source_box(page, clean_bbox)
    panel.confidence = 1.0
    panel.status = ProcessingStatus.MANUAL_CONFIRMED
    _save_manual_change(document, page)
    return panel


def add_panel(document: ProjectDocument, page_id: str, clean_bbox: BoundingBox) -> Panel:
    page = document.project.page_by_id(page_id)
    _validate_box(page, clean_bbox)
    panel = Panel(
        id=_allocate_id(page, "panel", {item.id for item in page.panels}),
        clean_bbox=clean_bbox,
        source_bbox=_source_box(page, clean_bbox),
        confidence=1.0,
        status=ProcessingStatus.MANUAL_CONFIRMED,
    )
    page.panels.append(panel)
    _save_manual_change(document, page)
    return panel


def set_bubble_polygon(
    document: ProjectDocument,
    page_id: str,
    bubble_id: str,
    polygon: list[tuple[int, int]],
    safe_polygon: list[tuple[int, int]],
    *,
    kind: BubbleKind | None = None,
) -> Bubble:
    """Manually set an enclosed bubble and its safe text area."""
    page = document.project.page_by_id(page_id)
    _validate_polygon(page, polygon)
    _validate_polygon(page, safe_polygon)
    if not all(_inside(polygon, (float(x), float(y))) for x, y in safe_polygon):
        raise StructureError("safe polygon must lie inside the bubble")
    bubble = next(bubble for bubble in page.bubbles if bubble.id == bubble_id)
    bubble.polygon = polygon
    bubble.safe_polygon = safe_polygon
    if kind is not None:
        bubble.kind = kind
    bubble.panel_id = None
    bubble.confidence = 1.0
    bubble.status = ProcessingStatus.MANUAL_CONFIRMED
    _save_manual_change(document, page)
    return bubble


def add_bubble(
    document: ProjectDocument,
    page_id: str,
    polygon: list[tuple[int, int]],
    safe_polygon: list[tuple[int, int]],
    *,
    kind: BubbleKind = BubbleKind.UNKNOWN,
) -> Bubble:
    page = document.project.page_by_id(page_id)
    _validate_polygon(page, polygon)
    _validate_polygon(page, safe_polygon)
    if not all(_inside(polygon, (float(x), float(y))) for x, y in safe_polygon):
        raise StructureError("safe polygon must lie inside the bubble")
    bubble = Bubble(
        id=_allocate_id(page, "bubble", {item.id for item in page.bubbles}),
        panel_id=None,
        polygon=polygon,
        safe_polygon=safe_polygon,
        kind=kind,
        confidence=1.0,
        status=ProcessingStatus.MANUAL_CONFIRMED,
    )
    page.bubbles.append(bubble)
    _save_manual_change(document, page)
    return bubble


def assign_region(
    document: ProjectDocument,
    page_id: str,
    region_id: str,
    *,
    panel_id: str | None,
    bubble_id: str | None,
) -> TextRegion:
    """Confirm a region's panel/bubble association, including a deliberate None."""
    page = document.project.page_by_id(page_id)
    region = page.region_by_id(region_id)
    if not region.active:
        raise StructureError("an archived text region cannot be assigned")
    if panel_id is not None and panel_id not in {panel.id for panel in page.panels}:
        raise StructureError(f"unknown panel {panel_id}")
    bubble = next((item for item in page.bubbles if item.id == bubble_id), None)
    if bubble_id is not None and bubble is None:
        raise StructureError(f"unknown bubble {bubble_id}")
    if bubble is not None and panel_id != bubble.panel_id:
        raise StructureError("region panel must match its bubble's panel")
    region.panel_id = panel_id
    region.bubble_id = bubble_id
    if _MANUAL_LINK not in region.warnings:
        region.warnings.append(_MANUAL_LINK)
    _save_manual_change(document, page)
    return region


def set_reading_order(
    document: ProjectDocument, page_id: str, region_ids: list[str]
) -> None:
    """Persist an explicit, complete order of active text-region IDs (zero-based indices)."""
    page = document.project.page_by_id(page_id)
    active_ids = {region.id for region in page.active_regions()}
    if len(region_ids) != len(active_ids) or set(region_ids) != active_ids:
        raise StructureError("reading order must contain each active region exactly once")
    page.reading_order = region_ids[:]
    positions = {region_id: index for index, region_id in enumerate(region_ids)}
    for region in page.regions:
        region.reading_order_index = positions.get(region.id)
    if _MANUAL_ORDER not in page.warnings:
        page.warnings.append(_MANUAL_ORDER)
    document.save()
