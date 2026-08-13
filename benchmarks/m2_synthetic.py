"""Measured, redistributable M2 detection/cache/ID benchmark."""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from manga_localization_studio import APP_VERSION  # noqa: E402
from manga_localization_studio.models import (  # noqa: E402
    ImageSize,
    ProcessingStatus,
    RegistrationMethod,
    RegistrationRecord,
    TransformKind,
)
from manga_localization_studio.persistence import ProjectDocument  # noqa: E402
from manga_localization_studio.workflow import ProjectWorkflow  # noqa: E402


def _write_png(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    success, encoded = cv2.imencode(".png", image)
    if not success:
        raise RuntimeError(f"Could not encode {path}")
    encoded.tofile(path)


def _page(index: int, orientation: str) -> tuple[np.ndarray, np.ndarray, tuple[int, int, int, int]]:
    clean = np.full((500, 400), 242, dtype=np.uint8)
    rng = np.random.default_rng(index)
    for _item in range(14):
        center = (int(rng.integers(30, 370)), int(rng.integers(30, 470)))
        radius = int(rng.integers(5, 25))
        cv2.circle(clean, center, radius, int(rng.integers(70, 220)), 2)
    source = clean.copy()
    if orientation == "vertical":
        for row in range(5):
            y = 110 + row * 34
            cv2.line(source, (285, y), (285, y + 20), 12, 5)
            cv2.line(source, (278, y + 9), (293, y + 9), 12, 3)
        expected = (250, 90, 320, 285)
    else:
        for column in range(6):
            x = 85 + column * 38
            cv2.line(source, (x, 340), (x + 20, 340), 12, 5)
            cv2.line(source, (x + 9, 333), (x + 9, 348), 12, 3)
        expected = (65, 310, 310, 375)
    return source, clean, expected


def _iou(left: tuple[int, int, int, int], right: tuple[int, int, int, int]) -> float:
    x1 = max(left[0], right[0])
    y1 = max(left[1], right[1])
    x2 = min(left[2], right[2])
    y2 = min(left[3], right[3])
    intersection = max(0, x2 - x1) * max(0, y2 - y1)
    left_area = (left[2] - left[0]) * (left[3] - left[1])
    right_area = (right[2] - right[0]) * (right[3] - right[1])
    return intersection / max(1, left_area + right_area - intersection)


def run(page_count: int = 12) -> dict:
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        expected: dict[str, tuple[str, tuple[int, int, int, int]]] = {}
        for index in range(page_count):
            orientation = "vertical" if index % 2 == 0 else "horizontal"
            source, clean, expected_bbox = _page(index, orientation)
            filename = f"{index + 1:03d}.png"
            _write_png(root / "original" / filename, source)
            _write_png(root / "clean" / filename, clean)
            expected[filename] = (orientation, expected_bbox)

        document = ProjectDocument.create(root / "project.json", "M2 benchmark")
        workflow = ProjectWorkflow(document)
        workflow.load_original(root / "original")
        workflow.load_clean(root / "clean")
        workflow.pair()
        for page in document.project.pages:
            page.registration = RegistrationRecord(
                method=RegistrationMethod.SIFT,
                transform_kind=TransformKind.AFFINE,
                matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                source_size=ImageSize(width=400, height=500),
                clean_size=ImageSize(width=400, height=500),
                match_count=20,
                inlier_count=20,
                median_reprojection_error=0.0,
                status=ProcessingStatus.SUCCESS,
            )
        document.save()

        start = perf_counter()
        first = workflow.detect_all()
        first_seconds = perf_counter() - start
        overlaps: list[float] = []
        orientation_correct = 0
        original_ids: dict[str, list[str]] = {}
        for page in document.project.pages:
            orientation, expected_bbox = expected[Path(page.source_path).name]
            regions = page.active_regions()
            original_ids[page.id] = [region.id for region in regions]
            if regions:
                best = max(
                    regions, key=lambda region: _iou(region.source_bbox.as_tuple(), expected_bbox)
                )
                overlaps.append(_iou(best.source_bbox.as_tuple(), expected_bbox))
                orientation_correct += best.orientation.value == orientation
            else:
                overlaps.append(0.0)

        start = perf_counter()
        cached = workflow.detect_all()
        cached_seconds = perf_counter() - start
        forced = workflow.detect_all(force=True)
        stable_ids = sum(
            [region.id for region in page.active_regions()] == original_ids[page.id]
            for page in document.project.pages
        )

        failed_page = document.project.pages[0]
        failed_page.registration = None
        document.save()
        isolation = workflow.detect_all(force=True)

        return {
            "app_version": APP_VERSION,
            "environment": {
                "python": platform.python_version(),
                "opencv": cv2.__version__,
                "numpy": np.__version__,
                "platform": platform.platform(),
            },
            "pages": page_count,
            "first_run": {
                "seconds": round(first_seconds, 4),
                "processed": first.processed,
                "failed": first.failed,
                "regions": first.active_regions,
            },
            "detection": {
                "recall_at_iou_0_50": sum(value >= 0.5 for value in overlaps) / page_count,
                "mean_best_iou": round(float(np.mean(overlaps)), 4),
                "orientation_accuracy": orientation_correct / page_count,
            },
            "cache": {
                "seconds": round(cached_seconds, 4),
                "page_hits": cached.cached,
                "hit_rate": cached.cached / page_count,
            },
            "forced_rerun": {
                "processed": forced.processed,
                "stable_id_pages": stable_ids,
                "stable_id_rate": stable_ids / page_count,
            },
            "failure_isolation": {
                "attempted": isolation.attempted,
                "failed": isolation.failed,
                "other_pages_processed": isolation.processed,
            },
        }


def main() -> None:
    output = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else REPOSITORY_ROOT / "docs" / "milestones" / "m2-synthetic-benchmark.json"
    )
    result = run()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
