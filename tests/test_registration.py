from __future__ import annotations

import cv2
import numpy as np
import pytest
from conftest import add_source_text, synthetic_page

from manga_localization_studio.models import ProcessingStatus
from manga_localization_studio.registration import (
    median_coordinate_error,
    register_arrays,
    transform_bbox,
)

LANDMARKS = np.array(
    [[80, 80], [450, 120], [780, 250], [100, 600], [500, 800], [750, 1080]],
    dtype=np.float64,
)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("name", "matrix", "output_size", "max_error"),
    [
        (
            "resize",
            np.array([[0.82, 0.0, 0.0], [0.0, 0.82, 0.0], [0.0, 0.0, 1.0]]),
            (738, 984),
            2.0,
        ),
        (
            "shift",
            np.array([[1.0, 0.0, 35.0], [0.0, 1.0, 52.0], [0.0, 0.0, 1.0]]),
            (970, 1300),
            2.0,
        ),
        (
            "slight_rotate",
            np.vstack([cv2.getRotationMatrix2D((450, 600), 2.5, 0.97), [0.0, 0.0, 1.0]]),
            (900, 1200),
            3.0,
        ),
        (
            "crop",
            np.array([[1.0, 0.0, -45.0], [0.0, 1.0, -70.0], [0.0, 0.0, 1.0]]),
            (810, 1060),
            2.5,
        ),
    ],
)
def test_registration_recovers_known_transforms(
    name: str,
    matrix: np.ndarray,
    output_size: tuple[int, int],
    max_error: float,
) -> None:
    clean_scene = synthetic_page(99)
    source = add_source_text(clean_scene)
    clean = cv2.warpPerspective(
        clean_scene,
        matrix,
        output_size,
        flags=cv2.INTER_LINEAR,
        borderValue=255,
    )
    result = register_arrays(source, clean)
    error = median_coordinate_error(result.matrix, matrix, LANDMARKS)
    assert error < max_error, f"{name} median coordinate error was {error:.3f}px"
    assert result.status in {ProcessingStatus.SUCCESS, ProcessingStatus.NEEDS_REVIEW}
    assert result.inlier_count >= 8


def test_bbox_uses_all_four_corners() -> None:
    matrix = np.vstack([cv2.getRotationMatrix2D((50, 50), 15, 1.0), [0.0, 0.0, 1.0]])
    mapped = transform_bbox(matrix, (10.0, 20.0, 80.0, 90.0))
    assert mapped[0] < mapped[2]
    assert mapped[1] < mapped[3]
    assert mapped != (10.0, 20.0, 80.0, 90.0)
