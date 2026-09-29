"""Add bounded local Chinese translation drafts to an OCR review CSV.

The input and output must be separate files. This script never edits a project,
confirms OCR, or approves translations. Pass an earlier output as the next input
to continue with the remaining rows.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

from manga_localization_studio.adapters.contracts import TranslationItem, TranslationRequest
from manga_localization_studio.adapters.translators.local_openai import (
    LocalOpenAITranslator,
    completion_url,
)

REQUIRED = {
    "page_id", "region_id", "source_path", "source_sha256", "source_bbox",
    "ocr_draft", "confirmed_text", "approved", "ocr_status",
}
ADDED = (
    "translation_draft", "translation_warnings", "translation_model",
    "translation_input_sha256",
)
MAX_ITEMS = 30
MAX_BATCH_SIZE = 5
_SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")
_JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _read_review(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        headers = reader.fieldnames
        if headers is None or len(headers) != len(set(headers)) or not REQUIRED.issubset(headers):
            raise ValueError(f"review CSV requires unique columns: {sorted(REQUIRED)}")
        rows = list(reader)
    seen: set[tuple[str, str]] = set()
    for line_number, row in enumerate(rows, start=2):
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"CSV line {line_number}: malformed column count")
        key = (row["page_id"].strip(), row["region_id"].strip())
        if not all(key) or key in seen:
            raise ValueError(f"CSV line {line_number}: missing or duplicate page/region ID")
        seen.add(key)
        if row["approved"].strip().casefold() not in {"", "yes", "no", "是"}:
            raise ValueError(f"CSV line {line_number}: invalid approved value")
        draft = row.get("translation_draft", "").strip()
        if draft and row.get("translation_input_sha256", "").casefold() != _sha256_text(
            row["ocr_draft"].strip()
        ):
            raise ValueError(
                f"CSV line {line_number}: OCR draft changed after translation; "
                "remove the stale translation draft before resuming"
            )
    return list(headers), rows


def _verify_row_image(row: dict[str, str], cache: dict[Path, str]) -> None:
    image_path = Path(row["source_path"]).expanduser().resolve()
    expected = row["source_sha256"].strip()
    if not _SHA256.fullmatch(expected):
        raise ValueError(f"invalid Original SHA-256 for region {row['region_id']}")
    try:
        coords = [int(value) for value in row["source_bbox"].split(",")]
    except ValueError as exc:
        raise ValueError(f"invalid source_bbox for region {row['region_id']}") from exc
    if len(coords) != 4 or coords[0] < 0 or coords[1] < 0 or coords[0] >= coords[2] or coords[1] >= coords[3]:
        raise ValueError(f"invalid source_bbox for region {row['region_id']}")
    if image_path not in cache:
        cache[image_path] = _sha256_file(image_path)
    if cache[image_path] != expected.casefold():
        raise ValueError(f"Original image changed for region {row['region_id']}")


def _candidate(row: dict[str, str]) -> bool:
    draft = row["ocr_draft"].strip()
    return bool(
        draft
        and len(draft) <= 2000
        and _JAPANESE.search(draft)
        and not row["confirmed_text"].strip()
        and row["approved"].strip().casefold() not in {"yes", "是"}
        and row["ocr_status"].strip().casefold() != "manual_confirmed"
        and row.get("translation_status", "").strip().casefold() != "manual_confirmed"
        and not row.get("translation", "").strip()
        and not row.get("translation_draft", "").strip()
    )


def _batches(rows: list[dict[str, str]], batch_size: int):
    batch: list[dict[str, str]] = []
    for row in rows:
        if batch and (len(batch) >= batch_size or row["page_id"] != batch[0]["page_id"]):
            yield batch
            batch = []
        batch.append(row)
    if batch:
        yield batch


def translate_review(
    review_csv: Path,
    output_csv: Path,
    *,
    model: str = "qwen3-4b-local",
    base_url: str = "http://127.0.0.1:8080/v1",
    limit: int = 30,
    batch_size: int = 5,
    translator: LocalOpenAITranslator | None = None,
) -> dict[str, object]:
    """Write a fresh CSV with unconfirmed drafts and return a compact run summary."""

    if not 0 <= limit <= MAX_ITEMS:
        raise ValueError(f"--limit must be between 0 and {MAX_ITEMS}")
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"--batch-size must be between 1 and {MAX_BATCH_SIZE}")
    if not model.strip():
        raise ValueError("--model must name a local model")
    completion_url(base_url)
    source = review_csv.expanduser().resolve()
    output = output_csv.expanduser().resolve()
    if source == output or output.exists():
        raise ValueError("output_csv must be a new file, separate from review_csv")
    headers, rows = _read_review(source)
    selected = [row for row in rows if _candidate(row)][:limit]
    hashes: dict[Path, str] = {}
    for row in rows:
        if row in selected or row.get("translation_draft", "").strip():
            _verify_row_image(row, hashes)
    for header in ADDED:
        if header not in headers:
            headers.append(header)
    adapter = translator or LocalOpenAITranslator()
    processed = 0
    failure: str | None = None
    for batch in _batches(selected, batch_size):
        try:
            response = adapter.translate(TranslationRequest(
                model=model,
                base_url=base_url,
                items=tuple(TranslationItem(row["region_id"], row["ocr_draft"].strip()) for row in batch),
            ))
            by_id = {item.region_id: item for item in response.items}
            if len(by_id) != len(batch) or any(row["region_id"] not in by_id for row in batch):
                raise ValueError("local model omitted or duplicated a requested region")
            for row in batch:
                result = by_id[row["region_id"]]
                text = result.text.strip()
                if not text or len(text) > 2000:
                    raise ValueError("local model returned empty or oversized translation")
                row["translation_draft"] = text
                row["translation_warnings"] = json.dumps(
                    ["unreviewed_ocr", *result.warnings], ensure_ascii=False
                )
                row["translation_model"] = model
                row["translation_input_sha256"] = _sha256_text(row["ocr_draft"].strip())
                processed += 1
        except (ValueError, OSError) as exc:
            failure = f"model batch failed near region {batch[0]['region_id']}: {exc}"
            break
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8-sig", newline="") as destination:
        writer = csv.DictWriter(destination, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    return {
        "processed": processed,
        "selected": len(selected),
        "remaining": sum(_candidate(row) for row in rows),
        "rows": len(rows),
        "output": str(output),
        "error": failure,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add local Chinese drafts to an OCR review CSV")
    parser.add_argument("review_csv", type=Path)
    parser.add_argument("output_csv", type=Path)
    parser.add_argument("--model", default="qwen3-4b-local")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    parser.add_argument("--limit", type=int, default=30, help="maximum new regions, at most 30")
    parser.add_argument("--batch-size", type=int, default=5, help="regions per model call, at most 5")
    args = parser.parse_args(argv)
    try:
        result = translate_review(
            args.review_csv, args.output_csv, model=args.model,
            base_url=args.base_url, limit=args.limit, batch_size=args.batch_size,
        )
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
