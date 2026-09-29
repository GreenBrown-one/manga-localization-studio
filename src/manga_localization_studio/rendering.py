"""Local, atomic PNG rendering from a Clean page and reviewed translations."""

from __future__ import annotations

import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, UnidentifiedImageError

from .errors import ImageLoadError
from .models import Bubble, ProcessingStatus, TextOrientation, TextRegion, TranslationStatus
from .persistence import ProjectDocument


@dataclass(frozen=True, slots=True)
class RenderResult:
    path: Path
    rendered_regions: int


def _render_text_layer(region: TextRegion, size: tuple[int, int]) -> Image.Image:
    layout = region.layout
    font = ImageFont.truetype(layout.font_path, layout.font_size)
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    ascent, descent = font.getmetrics()
    line_height = ascent + descent
    pitch = max(line_height, math.ceil(line_height * layout.line_spacing))
    width, height = size

    if layout.orientation is TextOrientation.VERTICAL:
        column_width = math.ceil(layout.font_size * 1.2)
        block_width = len(layout.lines) * column_width
        right_edge = (width + block_width) / 2
        for column_index, column in enumerate(layout.lines):
            center_x = right_edge - (column_index + 0.5) * column_width
            column_height = line_height + (len(column) - 1) * pitch
            top = (height - column_height) / 2
            for row_index, character in enumerate(column):
                draw.text(
                    (center_x, top + row_index * pitch + line_height / 2),
                    character,
                    font=font,
                    anchor="mm",
                    fill=layout.fill,
                    stroke_width=layout.stroke_width,
                    stroke_fill=layout.stroke_fill,
                )
    else:
        block_height = line_height + (len(layout.lines) - 1) * pitch
        top = (height - block_height) / 2
        for row_index, line in enumerate(layout.lines):
            line_width = font.getlength(line)
            draw.text(
                ((width - line_width) / 2, top + row_index * pitch),
                line,
                font=font,
                anchor="lt",
                fill=layout.fill,
                stroke_width=layout.stroke_width,
                stroke_fill=layout.stroke_fill,
            )

    if layout.rotation_degrees:
        # Positive stored angles rotate clockwise on the page.
        layer = layer.rotate(
            -layout.rotation_degrees,
            Image.Resampling.BICUBIC,
            expand=False,
            center=(width / 2, height / 2),
        )
    return layer


def _clip_to_bubble(
    layer: Image.Image, region: TextRegion, bubble: Bubble | None
) -> Image.Image:
    if bubble is None:
        return layer
    polygon = bubble.safe_polygon or bubble.polygon
    if not polygon:
        return layer
    box = region.layout.clean_bbox
    points = [(int(x) - box.x1, int(y) - box.y1) for x, y in polygon]
    mask = Image.new("L", layer.size, 0)
    ImageDraw.Draw(mask).polygon(points, fill=255)
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    return layer


def _canonical(path: Path) -> str:
    return os.path.normcase(str(path.expanduser().resolve()))


def render_page(
    document: ProjectDocument,
    page_id: str,
    output_path: Path | str,
    allow_unreviewed: bool = False,
) -> RenderResult:
    """Compose text onto Clean and atomically write a separate PNG.

    Formal output requires every active region to have a translation and a
    layout. Its translation must be manually confirmed, and its layout must fit a trusted
    safe area. Rule-based validation cannot establish semantic accuracy.
    `allow_unreviewed` is an explicit preview escape
    hatch, not a change to any persisted review state.
    """

    page = document.project.page_by_id(page_id)
    clean_path = document.resolve_path(page.clean_path)
    if clean_path is None:
        raise ImageLoadError(f"Page {page_id} has no Clean image")
    target = Path(output_path).expanduser().resolve()
    if target.suffix.casefold() != ".png":
        raise ValueError("Rendered output must be a .png file")
    protected = {
        _canonical(path)
        for entry in document.project.pages
        for stored in (entry.source_path, entry.clean_path)
        if (path := document.resolve_path(stored)) is not None
    }
    if _canonical(target) in protected:
        raise ValueError("Rendered output cannot overwrite an Original or Clean image")

    accepted = {TranslationStatus.MANUAL_CONFIRMED}
    layout_accepted = {ProcessingStatus.SUCCESS, ProcessingStatus.MANUAL_CONFIRMED}
    regions = page.active_regions()
    renderable = []
    for region in regions:
        if region.translation is None or not region.translation.text.strip():
            if allow_unreviewed:
                continue
            raise ValueError(f"Region {region.id} has no translation")
        if region.layout is None:
            if allow_unreviewed:
                continue
            raise ValueError(f"Region {region.id} has no text layout")
        planned_text = "".join(character for line in region.layout.lines for character in line if not character.isspace())
        current_text = "".join(character for character in region.translation.text if not character.isspace())
        if planned_text != current_text:
            raise ValueError(f"Region {region.id} layout is stale; plan the changed translation again")
        if not allow_unreviewed and region.translation.status not in accepted:
            raise ValueError(f"Region {region.id} has an unreviewed translation")
        if not allow_unreviewed and region.layout.status not in layout_accepted:
            raise ValueError(f"Region {region.id} has an unreviewed layout")
        try:
            ImageFont.truetype(region.layout.font_path, region.layout.font_size)
        except OSError as exc:
            raise ValueError(f"Cannot load layout font for region {region.id}: {exc}") from exc
        renderable.append(region)
    if allow_unreviewed and not renderable:
        raise ValueError("No translated and laid-out regions are ready for preview")

    try:
        with Image.open(clean_path) as source:
            preserve_alpha = "A" in source.getbands() or "transparency" in source.info
            clean = source.convert("RGBA")
    except (OSError, UnidentifiedImageError) as exc:
        raise ImageLoadError(f"Cannot open Clean image {clean_path}: {exc}") from exc
    if page.clean_size is not None and clean.size != (page.clean_size.width, page.clean_size.height):
        raise ImageLoadError(f"Clean image size changed for page {page_id}")

    bubbles = {bubble.id: bubble for bubble in page.bubbles}
    for region in renderable:
        box = region.layout.clean_bbox
        if box.x2 > clean.width or box.y2 > clean.height:
            raise ValueError(f"Region {region.id} layout exceeds the Clean image bounds")
        layer = _render_text_layer(region, (box.width, box.height))
        bubble = bubbles.get(region.bubble_id) if region.bubble_id else None
        layer = _clip_to_bubble(layer, region, bubble)
        clean.alpha_composite(layer, dest=(box.x1, box.y1))

    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=".mls-render-", suffix=".png", dir=target.parent)
    os.close(descriptor)
    temporary = Path(temp_name)
    try:
        output = clean if preserve_alpha else clean.convert("RGB")
        output.save(temporary, format="PNG")
        os.replace(temporary, target)
    except (OSError, ValueError) as exc:
        raise ImageLoadError(f"Cannot write rendered page {target}: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)
    return RenderResult(path=target, rendered_regions=len(renderable))
