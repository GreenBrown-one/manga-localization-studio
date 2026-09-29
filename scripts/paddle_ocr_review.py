"""Optional, isolated PaddleOCR drafts for a batch review CSV.

This script never changes project.json or approves OCR. Run it with the separate
Python environment created by setup_paddle_ocr.ps1.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path

MODEL_HASHES = {
    "cls/ch_ppocr_mobile_v2.0_cls_infer/inference.pdmodel":
        "3c4337ec61722a20b1dca2e5bfaffc313c0592bc89ad6e0d45168224186f6683",
    "cls/ch_ppocr_mobile_v2.0_cls_infer/inference.pdiparams":
        "d1efda1b80e174b4fcb168a035ac96c1af4938892bd86a55f300a6027105d08c",
    "det/ml/Multilingual_PP-OCRv3_det_infer/inference.pdmodel":
        "c49f664c75549678deedcaff8d11f8f2b9f1303ef6c72deccdb98a5ea2104381",
    "det/ml/Multilingual_PP-OCRv3_det_infer/inference.pdiparams":
        "a6119e639cade15873ac32eb4bee121b63c811c4d007d9f618baf680aef8b857",
    "rec/japan/japan_PP-OCRv4_rec_infer/inference.pdmodel":
        "d3339a79fa88863f639a00cd57e973cc278fa46c3eb369b88cb24bb06c96b89d",
    "rec/japan/japan_PP-OCRv4_rec_infer/inference.pdiparams":
        "e6e9b7395bb8476e85a15776aa09445c483778c06a512921cbc9ba81c6a2719a",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Add local Japanese OCR drafts to a review CSV")
    parser.add_argument("review_csv", type=Path)
    parser.add_argument("output_csv", type=Path)
    parser.add_argument("--limit", type=int, default=30, help="maximum new OCR crops this run")
    parser.add_argument("--runtime-home", type=Path, default=(
        Path(__file__).resolve().parents[2] / "local-paddleocr-runtime" / "runtime-home"
    ))
    return parser


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as input_file:
        for block in iter(lambda: input_file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _verify_model_files(runtime_home: Path, *, allow_missing: bool) -> None:
    model_root = runtime_home / ".paddleocr" / "whl"
    for relative, expected in MODEL_HASHES.items():
        model_path = model_root / relative
        if not model_path.is_file():
            if allow_missing:
                continue
            raise ValueError(f"PaddleOCR model file is missing: {model_path}")
        if _sha256(model_path) != expected:
            raise ValueError(f"PaddleOCR model checksum differs from the pinned file: {model_path}")


def _ordered_fragments(detections: list, orientation: str) -> list[dict]:
    fragments = []
    for item in detections:
        try:
            points, prediction = item
            text, confidence = prediction
            x = sum(float(point[0]) for point in points) / len(points)
            y = min(float(point[1]) for point in points)
            if not isinstance(text, str) or not text.strip():
                continue
            fragments.append({"x": x, "y": y, "text": text.strip(), "confidence": float(confidence)})
        except (TypeError, ValueError, IndexError, ZeroDivisionError):
            continue
    if orientation == "vertical":
        fragments.sort(key=lambda item: (-round(item["x"] / 24), item["y"]))
    else:
        fragments.sort(key=lambda item: (round(item["y"] / 24), item["x"]))
    return fragments


def _pending_rows(rows: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    """A completed OCR attempt stays completed even when it found no text."""

    return [
        row for row in rows
        if row.get("ocr_status") != "manual_confirmed"
        and not (row.get("ocr_draft") or "").strip()
        and not (row.get("ocr_model") or "").strip()
    ][:limit]


def _mark_review_priority(rows: list[dict[str, str]]) -> None:
    """Rank OCR review without dropping OCR-empty regions or changing page order."""

    for row in rows:
        if row.get("ocr_status") == "manual_confirmed":
            priority, state = "4", "已人工确认日文"
        elif (row.get("ocr_draft") or "").strip():
            priority, state = "1", "核对 OCR 草稿"
        elif (row.get("ocr_model") or "").strip():
            priority, state = "2", "OCR 空白，人工查看图片"
        else:
            priority, state = "3", "尚未执行 OCR"
        row["ocr_review_priority"] = priority
        row["ocr_review_state"] = state


def main() -> int:
    args = _parser().parse_args()
    if args.limit < 0:
        raise ValueError("--limit must be non-negative")
    source = args.review_csv.expanduser().resolve()
    output = args.output_csv.expanduser().resolve()
    if source == output or output.exists():
        raise ValueError("output_csv must be a new file, separate from review_csv")
    runtime_home = args.runtime_home.expanduser().resolve()
    runtime_home.mkdir(parents=True, exist_ok=True)
    # Paddle 2.6 caches under the Windows profile. Redirect only this process.
    os.environ["USERPROFILE"] = str(runtime_home)
    os.environ.setdefault("OPENCV_OPENCL_RUNTIME", "disabled")
    _verify_model_files(runtime_home, allow_missing=True)

    with source.open("r", encoding="utf-8-sig", newline="") as input_file:
        reader = csv.DictReader(input_file)
        required = {"source_path", "source_sha256", "source_bbox", "ocr_status", "ocr_draft"}
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            raise ValueError(f"review CSV lacks columns: {sorted(required)}")
        headers = list(reader.fieldnames)
        rows = list(reader)
    for field in (
        "ocr_fragments_json", "ocr_confidence_min", "ocr_confidence_mean", "ocr_model",
        "ocr_review_priority", "ocr_review_state",
    ):
        if field not in headers:
            headers.append(field)
    candidates = _pending_rows(rows, args.limit)
    hashes: dict[Path, str] = {}
    for row in candidates:
        image_path = Path(row["source_path"]).expanduser().resolve()
        if image_path not in hashes:
            hashes[image_path] = _sha256(image_path)
        if hashes[image_path] != (row.get("source_sha256") or "").casefold():
            raise ValueError(f"Original image changed since report: {image_path}")

    if candidates:
        import cv2  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415
        from paddleocr import PaddleOCR  # noqa: PLC0415

        model = PaddleOCR(lang="japan", use_gpu=False, use_angle_cls=False,
                          show_log=False, ocr_version="PP-OCRv4")
        _verify_model_files(runtime_home, allow_missing=False)
    else:
        model = None
    images: dict[Path, object] = {}
    processed = nonempty = 0
    for row in candidates:
        image_path = Path(row["source_path"]).expanduser().resolve()
        if image_path not in images:
            images[image_path] = cv2.imdecode(
                np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR
            )
        image = images[image_path]
        coordinates = [int(value) for value in row["source_bbox"].split(",")]
        if len(coordinates) != 4:
            raise ValueError(f"invalid source_bbox for {row.get('region_id')}")
        x1, y1, x2, y2 = coordinates
        if image is None or x1 < 0 or y1 < 0 or x1 >= x2 or y1 >= y2 or x2 > image.shape[1] or y2 > image.shape[0]:
            raise ValueError(f"crop exceeds Original image for {row.get('region_id')}")
        crop = image[y1:y2, x1:x2]
        detections = model.ocr(crop, det=True, rec=True, cls=False)[0] or []
        orientation = row.get("orientation") or (
            "vertical" if crop.shape[0] > crop.shape[1] * 1.2 else "horizontal"
        )
        fragments = _ordered_fragments(detections, orientation)
        row["ocr_draft"] = "".join(fragment["text"] for fragment in fragments)
        row["ocr_fragments_json"] = json.dumps(fragments, ensure_ascii=False)
        row["ocr_confidence_min"] = (
            f'{min(fragment["confidence"] for fragment in fragments):.3f}' if fragments else ""
        )
        row["ocr_confidence_mean"] = (
            f'{sum(fragment["confidence"] for fragment in fragments) / len(fragments):.3f}'
            if fragments else ""
        )
        row["ocr_model"] = "PaddleOCR 2.10.0 / PP-OCRv4 japan"
        processed += 1
        nonempty += bool(fragments)

    _mark_review_priority(rows)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({"processed": processed, "nonempty": nonempty,
                      "rows": len(rows), "output": str(output)}, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
