"""Deterministic Chinese text layout in the Clean image coordinate system.

The planner never modifies pixels. It stores editable measurements and marks a
region for review when the translated text cannot fit or has no trusted bubble
safe area. Rendering is a separate, explicitly requested operation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFont, UnidentifiedImageError

from .errors import ImageLoadError
from .models import BoundingBox, LayoutRecord, ProcessingStatus, TextOrientation
from .persistence import ProjectDocument

MIN_FONT_SIZE = 8
MAX_FONT_SIZE = 72
LINE_SPACING = 1.12


@dataclass(frozen=True, slots=True)
class PageLayoutSummary:
    attempted: int
    ready: int
    needs_review: int


def find_cjk_font(font_path: Path | str | None = None) -> tuple[str, bool]:
    """Choose an installed font, returning whether it is a known CJK face.

    A caller-supplied font is trusted for its glyph coverage. Installed fonts
    remain external to the project, so no third-party font is redistributed.
    """

    if font_path is not None:
        candidate = Path(font_path).expanduser().resolve()
        if not candidate.is_file():
            raise ValueError(f"Font does not exist: {candidate}")
        try:
            ImageFont.truetype(str(candidate), MIN_FONT_SIZE)
        except OSError as exc:
            raise ValueError(f"Cannot load font {candidate}: {exc}") from exc
        return str(candidate), True

    candidates = (
        Path("C:/Windows/Fonts/NotoSansSC-VF.ttf"),
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/Deng.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
        Path("/Library/Fonts/Arial Unicode.ttf"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    )
    for candidate in candidates:
        if candidate.is_file():
            try:
                ImageFont.truetype(str(candidate), MIN_FONT_SIZE)
            except OSError:
                continue
            return str(candidate), True
    # Pillow resolves DejaVu Sans on common platforms. It is deliberately
    # flagged as unsuitable for Chinese instead of silently claiming success.
    try:
        ImageFont.truetype("DejaVuSans.ttf", MIN_FONT_SIZE)
    except OSError as exc:
        raise ValueError("No usable font found; pass an installed font_path") from exc
    return "DejaVuSans.ttf", False


def _polygon_points(polygon: object) -> np.ndarray:
    points: list[tuple[int, int]] = []
    for point in polygon:  # type: ignore[attr-defined]
        if isinstance(point, (tuple, list)):
            x, y = point
        elif isinstance(point, dict):
            x, y = point["x"], point["y"]
        else:
            x, y = point.x, point.y
        points.append((int(x), int(y)))
    return np.asarray(points, dtype=np.int32)


def _largest_rectangle(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    """Return the largest all-nonzero inclusive-exclusive rectangle in a mask."""

    height, width = mask.shape
    histogram = [0] * width
    best_area = 0
    best: tuple[int, int, int, int] | None = None
    for y in range(height):
        row = mask[y]
        for x in range(width):
            histogram[x] = histogram[x] + 1 if row[x] else 0
        stack: list[tuple[int, int]] = []
        for x in range(width + 1):
            current = histogram[x] if x < width else 0
            start = x
            while stack and stack[-1][1] > current:
                left, bar_height = stack.pop()
                area = bar_height * (x - left)
                if area > best_area:
                    best_area = area
                    best = (left, y + 1 - bar_height, x, y + 1)
                start = left
            if current and (not stack or stack[-1][1] < current):
                stack.append((start, current))
    return best


def _safe_rectangle(polygon: object, image_size: tuple[int, int]) -> BoundingBox | None:
    points = _polygon_points(polygon)
    if len(points) < 3:
        return None
    image_width, image_height = image_size
    x_min = max(0, int(points[:, 0].min()))
    y_min = max(0, int(points[:, 1].min()))
    x_max = min(image_width - 1, int(points[:, 0].max()))
    y_max = min(image_height - 1, int(points[:, 1].max()))
    if x_max <= x_min or y_max <= y_min:
        return None

    # Keep the scan bounded for large pages. Eroding in reduced coordinates
    # also reserves a boundary margin so the mapped rectangle stays internal.
    scale = max(1, math.ceil(max(x_max - x_min + 1, y_max - y_min + 1) / 512))
    grid_width = math.ceil((x_max - x_min + 1) / scale)
    grid_height = math.ceil((y_max - y_min + 1) / scale)
    reduced = np.rint((points - np.array([x_min, y_min])) / scale).astype(np.int32)
    mask = np.zeros((grid_height, grid_width), dtype=np.uint8)
    cv2.fillPoly(mask, [reduced], 1)
    inset = max(1, min(8, round(min(grid_width, grid_height) * 0.025)))
    kernel = np.ones((2 * inset + 1, 2 * inset + 1), dtype=np.uint8)
    mask = cv2.erode(mask, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    rectangle = _largest_rectangle(mask)
    if rectangle is None:
        return None
    left, top, right, bottom = rectangle
    x1 = max(0, x_min + left * scale)
    y1 = max(0, y_min + top * scale)
    x2 = min(image_width, x_min + right * scale)
    y2 = min(image_height, y_min + bottom * scale)
    if x2 <= x1 or y2 <= y1:
        return None
    return BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2)


def _horizontal_lines(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str] | None:
    lines: list[str] = []
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for character in paragraph:
            candidate = current + character
            if font.getlength(candidate) <= width:
                current = candidate
            elif current:
                lines.append(current.rstrip())
                current = character.lstrip()
                if font.getlength(current) > width:
                    return None
            else:
                return None
        lines.append(current.rstrip())
    return lines


def _vertical_columns(text: str, rows: int) -> list[str]:
    columns: list[str] = []
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not paragraph:
            columns.append("")
            continue
        for start in range(0, len(paragraph), rows):
            columns.append(paragraph[start : start + rows])
    return columns


def _fit_text(
    text: str,
    box: BoundingBox,
    orientation: TextOrientation,
    font_path: str,
) -> tuple[int, list[str]] | None:
    if not text.strip():
        return None
    # Reserve two pixels on each side for anti-aliasing and optional strokes.
    width = box.width - 4
    height = box.height - 4
    if width <= 0 or height <= 0:
        return None

    def measure(size: int) -> list[str] | None:
        font = ImageFont.truetype(font_path, size)
        ascent, descent = font.getmetrics()
        line_height = ascent + descent
        pitch = max(line_height, math.ceil(line_height * LINE_SPACING))
        if orientation is TextOrientation.VERTICAL:
            # One upright glyph per row; columns run from right to left.
            rows = 1 + (height - line_height) // pitch
            if rows < 1:
                return None
            columns = _vertical_columns(text, rows)
            column_width = math.ceil(size * 1.2)
            if len(columns) * column_width > width:
                return None
            if any(font.getlength(char) > column_width for column in columns for char in column):
                return None
            return columns
        if line_height > height:
            return None
        lines = _horizontal_lines(text, font, width)
        if lines is None:
            return None
        block_height = line_height + (len(lines) - 1) * pitch
        if block_height > height:
            return None
        return lines

    low, high = MIN_FONT_SIZE, min(MAX_FONT_SIZE, max(box.width, box.height))
    best: tuple[int, list[str]] | None = None
    while low <= high:
        middle = (low + high) // 2
        lines = measure(middle)
        if lines is None:
            high = middle - 1
        else:
            best = (middle, lines)
            low = middle + 1
    return best


def _contains_cjk(text: str) -> bool:
    return any(
        "\u3400" <= character <= "\u9fff"
        or "\uf900" <= character <= "\ufaff"
        for character in text
    )


def plan_page_layout(
    document: ProjectDocument,
    page_id: str,
    font_path: Path | str | None = None,
) -> PageLayoutSummary:
    """Plan editable text placements for one page and persist review states."""

    page = document.project.page_by_id(page_id)
    clean_path = document.resolve_path(page.clean_path)
    if clean_path is None:
        raise ImageLoadError(f"Page {page_id} has no Clean image")
    try:
        with Image.open(clean_path) as image:
            clean = image.convert("RGB")
    except (OSError, UnidentifiedImageError) as exc:
        raise ImageLoadError(f"Cannot open Clean image {clean_path}: {exc}") from exc
    if page.clean_size is not None and clean.size != (page.clean_size.width, page.clean_size.height):
        raise ImageLoadError(f"Clean image size changed for page {page_id}")
    selected_font, cjk_covered = find_cjk_font(font_path)
    bubbles = {bubble.id: bubble for bubble in page.bubbles}
    bubble_users: dict[str, int] = {}
    for region in page.active_regions():
        if region.bubble_id:
            bubble_users[region.bubble_id] = bubble_users.get(region.bubble_id, 0) + 1
    attempted = ready = needs_review = 0

    for region in page.active_regions():
        attempted += 1
        translation = region.translation
        if region.layout is not None and region.layout.status is ProcessingStatus.MANUAL_CONFIRMED:
            placed_text = "".join(
                character for line in region.layout.lines for character in line if not character.isspace()
            )
            current_text = (
                "".join(character for character in translation.text if not character.isspace())
                if translation is not None else ""
            )
            if current_text and placed_text == current_text:
                ready += 1
                continue
            region.layout = None
        if translation is None or not translation.text.strip():
            region.layout = None
            needs_review += 1
            continue

        warnings: list[str] = []
        bubble = bubbles.get(region.bubble_id) if region.bubble_id else None
        if bubble is None:
            box = region.clean_bbox
            warnings.append("No associated bubble safe area; placement needs review")
        else:
            polygon = bubble.safe_polygon or bubble.polygon
            box = _safe_rectangle(polygon, clean.size)
            if box is None:
                box = region.clean_bbox
                warnings.append("Bubble safe area is too small or invalid; placement needs review")
            if bubble.status not in {ProcessingStatus.SUCCESS, ProcessingStatus.MANUAL_CONFIRMED}:
                warnings.append("Bubble boundary needs review")
            if bubble_users.get(bubble.id, 0) > 1:
                warnings.append("Multiple text regions share this bubble; their layouts may overlap")
        if box is None:
            region.layout = None
            needs_review += 1
            continue
        if box.x2 > clean.width or box.y2 > clean.height:
            region.layout = None
            needs_review += 1
            continue

        orientation = region.orientation
        if orientation is TextOrientation.UNKNOWN:
            orientation = (
                TextOrientation.VERTICAL
                if box.height >= box.width * 1.3
                else TextOrientation.HORIZONTAL
            )
        fitted = _fit_text(translation.text, box, orientation, selected_font)
        if fitted is None:
            font_size, lines = MIN_FONT_SIZE, [translation.text]
            warnings.append("Translated text overflows the available Clean-space area")
        else:
            font_size, lines = fitted
        if not cjk_covered and _contains_cjk(translation.text):
            warnings.append("No known CJK font is installed; choose a Chinese-capable font")
        warning = "; ".join(warnings) or None

        sample = np.asarray(clean.crop(box.as_tuple()).convert("L"), dtype=np.uint8)
        dark_background = bool(np.median(sample) < 110)
        region.layout = LayoutRecord(
            clean_bbox=box,
            lines=lines,
            orientation=orientation,
            font_path=selected_font,
            font_size=font_size,
            line_spacing=LINE_SPACING,
            rotation_degrees=0.0,
            fill="#ffffff" if dark_background else "#000000",
            stroke_fill="#000000" if dark_background else "#ffffff",
            stroke_width=max(1, font_size // 18) if dark_background else 0,
            status=ProcessingStatus.NEEDS_REVIEW if warning else ProcessingStatus.SUCCESS,
            warning=warning,
        )
        if warning:
            needs_review += 1
        else:
            ready += 1

    document.save()
    return PageLayoutSummary(attempted=attempted, ready=ready, needs_review=needs_review)
