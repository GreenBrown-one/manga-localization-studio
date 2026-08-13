"""Text detection from registered Original/Clean image differences."""

from __future__ import annotations

import cv2
import numpy as np

from ...errors import DetectionError
from ...models import TextOrientation
from ..contracts import AdapterInfo, AdapterKind, DetectionProposal, DetectionRequest

INFO = AdapterInfo(
    id="original_clean_diff",
    name="Original/Clean 差分检测",
    kind=AdapterKind.DETECTOR,
    version="1.0",
    description="Uses the registered text-bearing and clean pages; no model download required.",
    license="MIT",
    homepage="https://github.com/GreenBrown-one/manga-localization-studio",
)


def _grayscale(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _remove_small_components(mask: np.ndarray, minimum_area: int) -> np.ndarray:
    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    output = np.zeros_like(mask)
    for label in range(1, count):
        if int(stats[label, cv2.CC_STAT_AREA]) >= minimum_area:
            output[labels == label] = 255
    return output


def _component_count(mask: np.ndarray) -> int:
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    return sum(int(stats[index, cv2.CC_STAT_AREA]) >= 3 for index in range(1, count))


def _orientation(
    local_mask: np.ndarray,
    bbox: tuple[int, int, int, int],
    grouping_gap: int,
) -> tuple[TextOrientation, float]:
    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(local_mask, connectivity=8)
    glyph_mask = np.zeros_like(local_mask)
    maximum_glyph_area = max(12, int(local_mask.size * 0.15))
    for label in range(1, count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if 3 <= area <= maximum_glyph_area:
            glyph_mask[labels == label] = 255
    if np.count_nonzero(glyph_mask) >= 12:
        reach = max(5, grouping_gap)
        vertical = cv2.dilate(glyph_mask, np.ones((reach, 3), np.uint8), iterations=1)
        horizontal = cv2.dilate(glyph_mask, np.ones((3, reach), np.uint8), iterations=1)
        vertical_count = _component_count(vertical)
        horizontal_count = _component_count(horizontal)
        if vertical_count < horizontal_count:
            confidence = 0.55 + 0.4 * (horizontal_count - vertical_count) / max(horizontal_count, 1)
            return TextOrientation.VERTICAL, min(0.95, confidence)
        if horizontal_count < vertical_count:
            confidence = 0.55 + 0.4 * (vertical_count - horizontal_count) / max(vertical_count, 1)
            return TextOrientation.HORIZONTAL, min(0.95, confidence)

    x1, y1, x2, y2 = bbox
    width = x2 - x1
    height = y2 - y1
    ratio = height / max(width, 1)
    if ratio >= 1.45:
        return TextOrientation.VERTICAL, min(0.8, 0.45 + (ratio - 1.45) * 0.2)
    if ratio <= 1 / 1.45:
        inverse = width / max(height, 1)
        return TextOrientation.HORIZONTAL, min(0.8, 0.45 + (inverse - 1.45) * 0.2)
    return TextOrientation.UNKNOWN, 0.25


class DifferenceDetector:
    """Readable OpenCV baseline tailored to projects that already have Clean pages."""

    @property
    def info(self) -> AdapterInfo:
        return INFO

    def detect(self, request: DetectionRequest) -> list[DetectionProposal]:
        source = _grayscale(request.source_image)
        clean = _grayscale(request.clean_image_in_source_space)
        if source.shape != clean.shape:
            raise DetectionError(
                f"Aligned Clean shape {clean.shape} does not match Original shape {source.shape}"
            )
        if request.valid_mask.shape != source.shape:
            raise DetectionError("registration valid mask does not match the page")

        threshold = int(request.settings.get("diff_threshold", 28))
        component_area = int(request.settings.get("min_component_area", 6))
        region_area = int(request.settings.get("min_region_area", 120))
        grouping_gap = int(request.settings.get("grouping_gap", 18))
        padding = int(request.settings.get("padding", 8))

        source_soft = cv2.GaussianBlur(source, (3, 3), 0)
        clean_soft = cv2.GaussianBlur(clean, (3, 3), 0)
        difference = cv2.absdiff(source_soft, clean_soft)
        changed = np.where(difference >= threshold, 255, 0).astype(np.uint8)

        valid = np.where(request.valid_mask > 0, 255, 0).astype(np.uint8)
        erosion = max(1, min(9, grouping_gap // 3))
        valid = cv2.erode(valid, np.ones((erosion, erosion), np.uint8), iterations=1)
        changed = cv2.bitwise_and(changed, valid)
        changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        changed = _remove_small_components(changed, component_area)

        kernel_size = max(3, grouping_gap)
        grouping_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        grouped = cv2.dilate(changed, grouping_kernel, iterations=1)
        contours, _hierarchy = cv2.findContours(grouped, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        height, width = source.shape
        page_area = height * width
        proposals: list[DetectionProposal] = []
        for contour in contours:
            x, y, box_width, box_height = cv2.boundingRect(contour)
            if box_width * box_height < region_area:
                continue
            if box_width * box_height > page_area * 0.35:
                continue
            x1 = max(0, x - padding)
            y1 = max(0, y - padding)
            x2 = min(width, x + box_width + padding)
            y2 = min(height, y + box_height + padding)
            local_mask = changed[y1:y2, x1:x2]
            changed_pixels = int(np.count_nonzero(local_mask))
            if changed_pixels < component_area:
                continue
            local_difference = difference[y1:y2, x1:x2]
            strength = float(local_difference[local_mask > 0].mean()) / 255.0
            density = changed_pixels / max(1, local_mask.size)
            confidence = min(0.99, max(0.35, 0.45 + strength * 0.4 + density * 0.5))
            bbox = (x1, y1, x2, y2)
            orientation, orientation_confidence = _orientation(local_mask, bbox, grouping_gap)

            full_mask = np.zeros_like(changed)
            full_mask[y1:y2, x1:x2] = local_mask
            proposals.append(
                DetectionProposal(
                    bbox=bbox,
                    mask=full_mask,
                    confidence=confidence,
                    orientation=orientation,
                    orientation_confidence=orientation_confidence,
                )
            )

        return sorted(proposals, key=lambda item: (item.bbox[1], item.bbox[0]))
