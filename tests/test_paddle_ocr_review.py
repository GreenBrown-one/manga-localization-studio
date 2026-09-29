from __future__ import annotations

from scripts.paddle_ocr_review import _mark_review_priority, _pending_rows


def test_empty_ocr_result_is_not_retried_and_all_rows_remain_reviewable() -> None:
    rows = [
        {"region_id": "draft", "ocr_status": "pending", "ocr_draft": "こんにちは",
         "ocr_model": "PaddleOCR"},
        {"region_id": "empty", "ocr_status": "pending", "ocr_draft": "",
         "ocr_model": "PaddleOCR"},
        {"region_id": "pending", "ocr_status": "pending", "ocr_draft": "",
         "ocr_model": ""},
        {"region_id": "confirmed", "ocr_status": "manual_confirmed", "ocr_draft": "",
         "ocr_model": ""},
    ]

    assert [row["region_id"] for row in _pending_rows(rows, 1)] == ["pending"]
    assert _pending_rows(rows, 0) == []
    _mark_review_priority(rows)

    assert [row["region_id"] for row in rows] == ["draft", "empty", "pending", "confirmed"]
    assert [row["ocr_review_priority"] for row in rows] == ["1", "2", "3", "4"]
    assert "人工查看" in rows[1]["ocr_review_state"]
