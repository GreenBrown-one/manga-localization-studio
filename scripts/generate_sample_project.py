"""Generate a small, redistributable synthetic M0-M2 sample project."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import cv2
import numpy as np

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PROJECT_ID = str(
    uuid5(
        NAMESPACE_URL,
        "https://github.com/GreenBrown-one/manga-localization-studio/examples/sample-project",
    )
)
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from manga_localization_studio.persistence import ProjectDocument  # noqa: E402
from manga_localization_studio.workflow import ProjectWorkflow  # noqa: E402


def scene(seed: int, width: int = 720, height: int = 960) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.full((height, width, 3), 248, dtype=np.uint8)
    cv2.rectangle(image, (20, 20), (width - 20, height - 20), (25, 25, 25), 5)
    cv2.line(image, (30, 330), (width - 30, 330), (40, 40, 40), 4)
    cv2.line(image, (360, 30), (360, 930), (40, 40, 40), 4)
    for _index in range(30):
        center = (int(rng.integers(45, width - 45)), int(rng.integers(45, height - 45)))
        radius = int(rng.integers(8, 55))
        shade = int(rng.integers(30, 210))
        cv2.circle(image, center, radius, (shade, shade, shade), int(rng.integers(2, 6)))
    cv2.putText(
        image,
        f"SYNTHETIC PAGE {seed}",
        (55, 880),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (20, 20, 20),
        2,
        cv2.LINE_AA,
    )
    cv2.ellipse(image, (540, 145), (125, 92), 0, 0, 360, (255, 255, 255), -1)
    cv2.ellipse(image, (540, 145), (125, 92), 0, 0, 360, (15, 15, 15), 3)
    return image


def with_source_text(clean: np.ndarray) -> np.ndarray:
    source = clean.copy()
    for column in range(3):
        x = 510 + column * 22
        cv2.line(source, (x, 92), (x, 195), (20, 20, 20), 5)
        cv2.line(source, (x - 8, 120 + column * 8), (x + 8, 120 + column * 8), (20, 20, 20), 3)
    return source


def write_png(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError(f"Could not encode {path}")
    encoded.tofile(path)


def main() -> None:
    sample = REPOSITORY_ROOT / "examples" / "sample-project"
    original = sample / "original"
    clean = sample / "clean"
    for index in range(1, 4):
        clean_page = scene(index)
        write_png(clean / f"{index:03d}.png", clean_page)
        write_png(original / f"{index:03d}.png", with_source_text(clean_page))

    project_path = sample / "project.json"
    if project_path.exists():
        project_path.unlink()
    cache_path = sample / "cache"
    if cache_path.exists():
        shutil.rmtree(cache_path)
    document = ProjectDocument.create(project_path, "Synthetic M0-M2 Sample")
    # A fixed project UUID keeps page/region IDs and cache paths stable across regeneration.
    document.project.id = SAMPLE_PROJECT_ID
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    workflow.pair()
    workflow.register_all()
    workflow.detect_all()
    workflow.recognize_all(adapter_id="manual_entry")
    document.save()
    print(project_path)


if __name__ == "__main__":
    main()
