from __future__ import annotations

from pathlib import Path

from manga_localization_studio.models import (
    BoundingBox,
    ImageSize,
    Page,
    TextRegion,
    TranslationRecord,
    TranslationStatus,
)
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.validation import validate_page_translations, validate_translation


def test_rule_checks_route_risky_translation_to_review() -> None:
    findings = validate_translation(
        "ミサキは20:30に来ない。50%だけ",
        "小崎会在21:30来。只要50",
        {"ミサキ": "美咲"},
    )
    codes = {item.code for item in findings}
    assert {"NUMBER_MISMATCH", "PERCENT_MISMATCH", "TERM_MISMATCH", "NEGATION_WARNING"} <= codes


def test_structural_checks_catch_empty_copy_and_refusal() -> None:
    assert "EMPTY_TRANSLATION" in {
        item.code for item in validate_translation("こんにちは", "")
    }
    assert "SOURCE_COPY" in {
        item.code for item in validate_translation("こんにちは", "こんにちは")
    }
    assert "REFUSAL" in {
        item.code for item in validate_translation("こんにちは", "作为AI，我无法翻译")
    }


def test_page_validation_is_idempotent_and_preserves_manual_confirmation(tmp_path: Path) -> None:
    document = ProjectDocument.create(tmp_path / "project.json", "QA")
    page = Page(
        id="page_1",
        source_path="original/001.png",
        source_size=ImageSize(width=100, height=100),
        regions=[
            TextRegion(
                id="region_1",
                source_bbox=BoundingBox(x1=0, y1=0, x2=50, y2=50),
                source_text="おはよう",
                translation=TranslationRecord(
                    text="早上好",
                    status=TranslationStatus.TRANSLATED,
                    source_text_snapshot="おはよう",
                ),
            ),
            TextRegion(
                id="region_2",
                source_bbox=BoundingBox(x1=50, y1=0, x2=100, y2=50),
                source_text="ありがとう",
                translation=TranslationRecord(
                    text="谢谢",
                    status=TranslationStatus.MANUAL_CONFIRMED,
                    source_text_snapshot="ありがとう",
                ),
            ),
        ],
    )
    document.project.pages.append(page)
    first = validate_page_translations(document, page.id)
    second = validate_page_translations(document, page.id)
    assert first == second
    assert (first.validated, first.skipped) == (1, 1)
    assert page.regions[0].translation.status is TranslationStatus.VALIDATED
    assert page.regions[1].translation.status is TranslationStatus.MANUAL_CONFIRMED
