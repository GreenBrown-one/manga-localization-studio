from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("OPENCV_OPENCL_RUNTIME", "disabled")

import cv2
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def synthetic_page(seed: int, width: int = 900, height: int = 1200) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.full((height, width), 245, dtype=np.uint8)
    cv2.rectangle(image, (25, 25), (width - 25, height - 25), 25, 6)
    for index in range(36):
        x1 = int(rng.integers(45, width - 170))
        y1 = int(rng.integers(45, height - 170))
        x2 = min(width - 40, x1 + int(rng.integers(25, 160)))
        y2 = min(height - 40, y1 + int(rng.integers(25, 160)))
        color = int(rng.integers(20, 210))
        if index % 3 == 0:
            cv2.rectangle(image, (x1, y1), (x2, y2), color, int(rng.integers(2, 7)))
        elif index % 3 == 1:
            cv2.line(image, (x1, y1), (x2, y2), color, int(rng.integers(2, 8)))
        else:
            radius = max(8, min(x2 - x1, y2 - y1) // 2)
            cv2.circle(image, (x1 + radius, y1 + radius), radius, color, 3)
    for index in range(12):
        cv2.putText(
            image,
            f"SCENE-{seed}-{index}",
            (60, 100 + index * 85),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            int(rng.integers(30, 150)),
            2,
            cv2.LINE_AA,
        )
    return image


def add_source_text(clean: np.ndarray) -> np.ndarray:
    source = clean.copy()
    height, width = source.shape
    cv2.ellipse(source, (width - 175, 180), (120, 95), 0, 0, 360, 255, -1)
    cv2.ellipse(source, (width - 175, 180), (120, 95), 0, 0, 360, 15, 3)
    for offset in range(5):
        x = width - 220 + offset * 22
        cv2.line(source, (x, 125), (x, 230), 15, 5)
        cv2.line(source, (x - 7, 145 + offset * 7), (x + 8, 145 + offset * 7), 15, 3)
    return source


def write_png(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    success, encoded = cv2.imencode(".png", image)
    assert success
    encoded.tofile(path)


@pytest.fixture
def paired_folders(tmp_path: Path) -> tuple[Path, Path]:
    original = tmp_path / "original"
    clean = tmp_path / "clean"
    for index in range(1, 4):
        base = synthetic_page(index)
        write_png(clean / f"{index:03d}.png", base)
        write_png(original / f"{index:03d}.png", add_source_text(base))
    return original, clean
