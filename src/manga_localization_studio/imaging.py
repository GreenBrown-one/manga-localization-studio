"""Small image utilities shared by pairing, registration, and the GUI."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

from .errors import ImageLoadError
from .models import ImageSize

SUPPORTED_IMAGE_EXTENSIONS = {
    ".bmp",
    ".jpeg",
    ".jpg",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
}


def list_images(folder: Path | str, *, recursive: bool = True) -> list[Path]:
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ImageLoadError(f"Image folder does not exist: {root}")
    iterator = root.rglob("*") if recursive else root.glob("*")
    return sorted(
        (
            path
            for path in iterator
            if path.is_file() and path.suffix.casefold() in SUPPORTED_IMAGE_EXTENSIONS
        ),
        key=lambda path: path.relative_to(root).as_posix().casefold(),
    )


def read_image(path: Path | str, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    target = Path(path)
    try:
        data = np.fromfile(target, dtype=np.uint8)
        image = cv2.imdecode(data, flags)
    except (OSError, ValueError) as exc:
        raise ImageLoadError(f"Cannot read image {target}: {exc}") from exc
    if image is None:
        raise ImageLoadError(f"Unsupported or damaged image: {target}")
    return image


def image_size(path: Path | str) -> ImageSize:
    target = Path(path)
    try:
        with Image.open(target) as image:
            width, height = image.size
    except (OSError, UnidentifiedImageError) as exc:
        raise ImageLoadError(f"Cannot inspect image {target}: {exc}") from exc
    return ImageSize(width=width, height=height)


def perceptual_hash(path_or_image: Path | str | np.ndarray, hash_size: int = 8) -> int:
    if isinstance(path_or_image, np.ndarray):
        image = path_or_image
    else:
        image = read_image(path_or_image, cv2.IMREAD_GRAYSCALE)
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(image, (hash_size * 4, hash_size * 4), interpolation=cv2.INTER_AREA)
    coefficients = cv2.dct(np.float32(resized))[:hash_size, :hash_size]
    values = coefficients.flatten()
    threshold = float(np.median(values[1:]))
    bits = values > threshold
    result = 0
    for bit in bits:
        result = (result << 1) | int(bit)
    return result


def hash_similarity(left: int, right: int, bits: int = 64) -> float:
    distance = (left ^ right).bit_count()
    return max(0.0, 1.0 - distance / bits)


def same_aspect_ratio(left: ImageSize, right: ImageSize, tolerance: float = 0.03) -> bool:
    left_ratio = left.width / left.height
    right_ratio = right.width / right.height
    return abs(left_ratio - right_ratio) / max(left_ratio, right_ratio) <= tolerance
