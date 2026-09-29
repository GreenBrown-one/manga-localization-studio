from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import pytest

from manga_localization_studio.adapters.contracts import (
    TranslatedItem,
    TranslationBatchResult,
)
from manga_localization_studio.adapters.translators.local_openai import LocalTranslatorError
from scripts.translate_review_csv import translate_review

HEADERS = [
    "page_id", "region_id", "source_path", "source_sha256", "source_bbox",
    "ocr_draft", "confirmed_text", "approved", "ocr_status", "translation",
    "translation_status",
]


def _write_csv(path: Path, rows: list[dict[str, str]], headers: list[str] = HEADERS) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def _row(image: Path, region_id: str, text: str) -> dict[str, str]:
    return {
        "page_id": "page_1", "region_id": region_id, "source_path": str(image),
        "source_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        "source_bbox": "0,0,10,10", "ocr_draft": text,
        "confirmed_text": "", "approved": "", "ocr_status": "pending",
        "translation": "", "translation_status": "pending",
    }


class FakeTranslator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def translate(self, request):
        self.calls.append(tuple(item.region_id for item in request.items))
        return TranslationBatchResult(items=tuple(
            TranslatedItem(item.region_id, f"译文 {item.region_id}")
            for item in request.items
        ))


def test_review_translation_is_bounded_resumable_and_unapproved(tmp_path: Path) -> None:
    image = tmp_path / "Original.webp"
    image.write_bytes(b"unchanged original image")
    source = tmp_path / "review.csv"
    first = tmp_path / "first.csv"
    second = tmp_path / "second.csv"
    rows = [_row(image, "r1", "お帰り"), _row(image, "noise", "-"),
            _row(image, "r2", "ありがとう")]
    _write_csv(source, rows)
    translator = FakeTranslator()

    result = translate_review(source, first, limit=1, translator=translator)
    assert result["processed"] == 1
    assert result["remaining"] == 1
    assert translator.calls == [("r1",)]
    assert not _read_csv(source)[0].get("translation_draft")
    first_rows = _read_csv(first)
    assert first_rows[0]["translation_draft"] == "译文 r1"
    assert first_rows[0]["translation_warnings"] == '["unreviewed_ocr"]'
    assert first_rows[0]["approved"] == ""
    assert first_rows[1]["translation_draft"] == ""

    result = translate_review(first, second, limit=30, translator=translator)
    assert result["processed"] == 1
    assert result["remaining"] == 0
    assert translator.calls == [("r1",), ("r2",)]
    assert _read_csv(second)[2]["translation_draft"] == "译文 r2"
    assert _read_csv(second)[0]["translation_draft"] == "译文 r1"


def test_review_translation_rejects_changed_original_and_remote_url(tmp_path: Path) -> None:
    image = tmp_path / "Original.webp"
    image.write_bytes(b"first")
    source = tmp_path / "review.csv"
    output = tmp_path / "translated.csv"
    _write_csv(source, [_row(image, "r1", "こんにちは")])
    image.write_bytes(b"changed")
    translator = FakeTranslator()

    with pytest.raises(ValueError, match="Original image changed"):
        translate_review(source, output, translator=translator)
    assert not output.exists()
    assert translator.calls == []
    with pytest.raises(LocalTranslatorError):
        translate_review(source, output, base_url="https://example.com/v1",
                         translator=translator)
    assert not output.exists()
