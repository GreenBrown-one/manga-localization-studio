"""Bounded, project-local text context for Japanese-to-Chinese translation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import FactStatus, Page, Project, TranslationStatus

MAX_CONTEXT_CHARS = 12_000


@dataclass(frozen=True, slots=True)
class ContextCapsule:
    payload: dict[str, Any]
    warnings: tuple[str, ...] = ()


class _Budget:
    def __init__(self) -> None:
        self.remaining = MAX_CONTEXT_CHARS
        self.warnings: list[str] = []

    def admit(self, value: object, label: str) -> bool:
        length = len(str(value))
        if length > self.remaining:
            if label not in self.warnings:
                self.warnings.append(label)
            return False
        self.remaining -= length
        return True


def _ordered_regions(page: Page):
    indexed = enumerate(page.active_regions())
    explicit = {region_id: index for index, region_id in enumerate(page.reading_order)}
    return [
        region
        for _, region in sorted(
            indexed,
            key=lambda pair: (
                pair[1].id not in explicit,
                explicit[pair[1].id]
                if pair[1].id in explicit
                else (
                    pair[1].reading_order_index
                    if pair[1].reading_order_index is not None
                    else 1_000_000
                ),
                pair[0],
            ),
        )
    ]


def _clip(value: str, limit: int, budget: _Budget, label: str) -> str:
    value = value.strip()
    if len(value) > limit:
        budget.warnings.append(f"{label} was shortened for context")
        return value[:limit] + "…"
    return value


def build_context(
    project: Project,
    page_id: str,
    region_ids: tuple[str, ...] | None = None,
) -> ContextCapsule:
    """Build a deterministic text-only capsule without promoting guesses to facts.

    The context window counts prior pages. Missing reading order is disclosed so
    a draft translation cannot be mistaken for a fully reviewed dialogue sequence.
    """

    page = project.page_by_id(page_id)
    budget = _Budget()
    ordered = _ordered_regions(page)
    if any(
        region.reading_order_index is None and region.id not in page.reading_order
        for region in ordered
    ):
        budget.warnings.append("Reading order is not confirmed for every active region")
    payload: dict[str, Any] = {
        "page_id": page_id,
        "same_page": [],
        "prior_dialogue": [],
        "glossary": {},
        "characters": [],
        "story": {},
    }

    for region in ordered[:100]:
        source = _clip(region.source_text, 500, budget, "Same-page source")
        if not source:
            continue
        entry = {
            "region_id": region.id,
            "reading_order_index": region.reading_order_index,
            "source_text": source,
        }
        if budget.admit(entry, "Same-page dialogue exceeded context budget"):
            payload["same_page"].append(entry)
    if len(ordered) > 100:
        budget.warnings.append("Same-page dialogue was limited to 100 regions")

    page_index = next(index for index, candidate in enumerate(project.pages) if candidate.id == page_id)
    window = project.settings.translation_context_window
    prior = project.pages[max(0, page_index - window) : page_index]
    prior_entries: list[dict[str, Any]] = []
    for previous in prior:
        for region in _ordered_regions(previous):
            source = _clip(region.source_text, 300, budget, "Prior-page source")
            if not source:
                continue
            entry: dict[str, Any] = {
                "page_id": previous.id,
                "region_id": region.id,
                "source_text": source,
            }
            translation = region.translation
            if translation is not None and translation.status is TranslationStatus.MANUAL_CONFIRMED:
                entry["confirmed_translation"] = _clip(
                    translation.text, 300, budget, "Prior-page translation"
                )
            prior_entries.append(entry)
    for entry in prior_entries[-40:]:
        if budget.admit(entry, "Prior dialogue exceeded context budget"):
            payload["prior_dialogue"].append(entry)
    if len(prior_entries) > 40:
        budget.warnings.append("Prior dialogue was limited to 40 regions")

    for source, target in sorted(project.glossary.items())[:100]:
        # A shortened term would be a different term, so omit oversized entries.
        if len(source) > 80 or len(target) > 120:
            budget.warnings.append("Oversized glossary entry was omitted")
            continue
        if budget.admit((source, target), "Glossary exceeded context budget"):
            payload["glossary"][source] = target
    if len(project.glossary) > 100:
        budget.warnings.append("Glossary was limited to 100 terms")

    for character in project.characters[:50]:
        entry: dict[str, Any] = {
            "id": character.id,
            "jp_name": _clip(character.jp_name, 80, budget, "Character name"),
            "zh_name": _clip(character.zh_name, 80, budget, "Character name"),
        }
        if character.gender_status is FactStatus.CONFIRMED and character.gender:
            entry["confirmed_gender"] = _clip(character.gender, 40, budget, "Character gender")
        if character.speech_style:
            entry["speech_style"] = _clip(
                character.speech_style, 160, budget, "Character speech style"
            )
        if budget.admit(entry, "Character memory exceeded context budget"):
            payload["characters"].append(entry)
    if len(project.characters) > 50:
        budget.warnings.append("Character memory was limited to 50 entries")

    story = project.story
    summary = _clip(story.chapter_summary, 1000, budget, "Story summary")
    if summary and budget.admit(summary, "Story summary exceeded context budget"):
        payload["story"]["chapter_summary"] = summary
    for name, values, limit in (
        ("recent_dialogue", story.recent_dialogue, 12),
        ("important_events", story.important_events, 12),
        ("relationships", story.relationships, 12),
    ):
        entries = []
        for value in values[-limit:]:
            clipped = _clip(value, 200, budget, f"Story {name}")
            if clipped and budget.admit(clipped, f"Story {name} exceeded context budget"):
                entries.append(clipped)
        payload["story"][name] = entries
        if len(values) > limit:
            budget.warnings.append(f"Story {name} was limited to {limit} entries")

    return ContextCapsule(payload=payload, warnings=tuple(dict.fromkeys(budget.warnings)))
