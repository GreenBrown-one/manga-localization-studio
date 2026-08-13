"""Measured Source-to-Clean coordinate errors for the required M1 scenarios."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from conftest import add_source_text, synthetic_page  # noqa: E402

from manga_localization_studio.registration import (  # noqa: E402
    median_coordinate_error,
    register_arrays,
)

LANDMARKS = np.array(
    [[80, 80], [450, 120], [780, 250], [100, 600], [500, 800], [750, 1080]],
    dtype=np.float64,
)


def main() -> None:
    scene = synthetic_page(99)
    source = add_source_text(scene)
    scenarios = {
        "resize": (
            np.array([[0.82, 0.0, 0.0], [0.0, 0.82, 0.0], [0.0, 0.0, 1.0]]),
            (738, 984),
        ),
        "shift": (
            np.array([[1.0, 0.0, 35.0], [0.0, 1.0, 52.0], [0.0, 0.0, 1.0]]),
            (970, 1300),
        ),
        "slight_rotate": (
            np.vstack([cv2.getRotationMatrix2D((450, 600), 2.5, 0.97), [0.0, 0.0, 1.0]]),
            (900, 1200),
        ),
        "crop": (
            np.array([[1.0, 0.0, -45.0], [0.0, 1.0, -70.0], [0.0, 0.0, 1.0]]),
            (810, 1060),
        ),
    }
    report: dict[str, dict[str, float | int | str]] = {}
    for name, (expected, output_size) in scenarios.items():
        clean = cv2.warpPerspective(scene, expected, output_size, borderValue=255)
        record = register_arrays(source, clean)
        report[name] = {
            "median_coordinate_error_px": round(
                median_coordinate_error(record.matrix, expected, LANDMARKS), 4
            ),
            "median_reprojection_error_px": round(record.median_reprojection_error or 0.0, 4),
            "matches": record.match_count,
            "inliers": record.inlier_count,
            "method": record.method.value,
            "transform": record.transform_kind.value,
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
