"""Deterministic translation checks that route uncertain text to human review.

Passing these checks does not establish semantic accuracy. The result is an
inspectable rule-gate for deciding which regions deserve closer attention.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from .models import TranslationStatus, utc_now
from .persistence import ProjectDocument

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_JAPANESE_NEGATION = re.compile(r"(?:ない|なかった|ません|ませんでした|じゃない|ではない|できない|ず|ぬ)")
_CHINESE_NEGATION = re.compile(r"(?:不|没|無|无|非|别|別|未|勿)")
_REFUSAL = re.compile(
    r"(?:作为(?:一个)?(?:ai|人工智能)|无法(?:翻译|提供)|不能(?:翻译|提供)|"
    r"as an ai(?: language model)?|i (?:cannot|can't) (?:translate|provide))",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class QAWarning:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class ValidationSummary:
    page_id: str
    attempted: int
    validated: int
    needs_review: int
    skipped: int


def _normalise(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip()


def validate_translation(
    source: str,
    target: str,
    glossary: Mapping[str, str] | None = None,
) -> list[QAWarning]:
    """Return review signals; these heuristics never certify a translation."""

    original = _normalise(source)
    translated = _normalise(target)
    warnings: list[QAWarning] = []
    if not original:
        warnings.append(QAWarning("SOURCE_MISSING", "Japanese source text is empty"))
    if not translated:
        warnings.append(QAWarning("EMPTY_TRANSLATION", "Chinese translation is empty"))
        return warnings
    if original and original == translated:
        warnings.append(QAWarning("SOURCE_COPY", "Translation copies the source text"))
    if _REFUSAL.search(translated):
        warnings.append(QAWarning("REFUSAL", "Translation looks like a refusal or model preamble"))

    source_numbers = Counter(_NUMBER.findall(original))
    target_numbers = Counter(_NUMBER.findall(translated))
    if source_numbers != target_numbers:
        warnings.append(
            QAWarning("NUMBER_MISMATCH", "Arabic numbers, times or amounts differ from the source")
        )
    if "%" in original and "%" not in translated:
        warnings.append(QAWarning("PERCENT_MISMATCH", "Source percentage mark is missing"))

    for japanese, chinese in (glossary or {}).items():
        if japanese and chinese and japanese in original and chinese not in translated:
            warnings.append(
                QAWarning("TERM_MISMATCH", f"Glossary term {japanese!r} should use {chinese!r}")
            )
    if _JAPANESE_NEGATION.search(original) and not _CHINESE_NEGATION.search(translated):
        warnings.append(
            QAWarning("NEGATION_WARNING", "Japanese negation may be missing in Chinese")
        )
    return warnings


def validate_page_translations(
    document: ProjectDocument,
    page_id: str,
) -> ValidationSummary:
    page = document.project.page_by_id(page_id)
    attempted = validated = needs_review = skipped = 0
    for region in page.active_regions():
        record = region.translation
        if record is None:
            skipped += 1
            continue
        if record.status is TranslationStatus.MANUAL_CONFIRMED:
            skipped += 1
            continue
        attempted += 1
        findings = validate_translation(region.source_text, record.text, document.project.glossary)
        if record.source_text_snapshot != region.source_text:
            findings.append(QAWarning("STALE_SOURCE", "Japanese source changed after translation"))
        record.warnings = [item for item in record.warnings if not item.startswith("QA:")]
        record.warnings.extend(f"QA:{item.code}: {item.message}" for item in findings)
        if record.warnings:
            record.status = TranslationStatus.REVIEW_REQUIRED
            needs_review += 1
        else:
            record.status = TranslationStatus.VALIDATED
            validated += 1
        record.updated_at = utc_now()
    document.save()
    return ValidationSummary(page_id, attempted, validated, needs_review, skipped)
