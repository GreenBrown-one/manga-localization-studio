"""Explicit, inspectable project schema migrations."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .models import APP_VERSION, PROJECT_SCHEMA_VERSION


def _migrate_1_0_to_2_0(raw: dict[str, Any]) -> dict[str, Any]:
    migrated = deepcopy(raw)
    migrated["schema_version"] = "2.0"
    migrated["app_version"] = APP_VERSION

    settings = migrated.setdefault("settings", {})
    settings.setdefault("detector_adapter_id", "original_clean_diff")
    settings.setdefault("ocr_adapter_id", "manga_ocr")
    settings.setdefault("cross_check_ocr_adapter_id", None)
    settings.setdefault("detection_diff_threshold", 28)
    settings.setdefault("detection_min_component_area", 6)
    settings.setdefault("detection_min_region_area", 120)
    settings.setdefault("detection_grouping_gap", 18)
    settings.setdefault("detection_padding", 8)
    settings.setdefault("detection_match_iou", 0.35)
    settings.setdefault("ocr_cross_check_threshold", 0.82)

    for page in migrated.get("pages", []):
        page.setdefault("regions", [])
        page.setdefault("next_region_index", 1)
        page.setdefault("detection_run", None)
        page.setdefault("ocr_run", None)
    return migrated


def _migrate_2_0_to_3_0(raw: dict[str, Any]) -> dict[str, Any]:
    """Add editable structure, translation and layout state without changing M2 evidence."""

    migrated = deepcopy(raw)
    migrated["schema_version"] = "3.0"
    migrated["app_version"] = APP_VERSION
    migrated.setdefault("glossary", {})
    migrated.setdefault("characters", [])
    migrated.setdefault("story", {})

    settings = migrated.setdefault("settings", {})
    settings.setdefault("translator_adapter_id", "local_openai")
    settings.setdefault("translator_model", "")
    settings.setdefault("translator_base_url", "http://127.0.0.1:11434/v1")
    settings.setdefault("translation_context_window", 8)

    for page in migrated.get("pages", []):
        page.setdefault("panels", [])
        page.setdefault("bubbles", [])
        page.setdefault("reading_order", [])
        page.setdefault("structure_input_hash", None)
        for region in page.get("regions", []):
            region.setdefault("panel_id", None)
            region.setdefault("bubble_id", None)
            region.setdefault("reading_order_index", None)
            region.setdefault("translation", None)
            region.setdefault("layout", None)
    return migrated


MIGRATIONS = {
    "1.0": _migrate_1_0_to_2_0,
    "2.0": _migrate_2_0_to_3_0,
}


def migrate_project_data(raw: Any) -> tuple[dict[str, Any], str | None]:
    if not isinstance(raw, dict):
        raise ValueError("project root must be a JSON object")
    original_version = raw.get("schema_version")
    if not isinstance(original_version, str):
        raise ValueError("project has no valid schema_version")

    current = original_version
    migrated = deepcopy(raw)
    visited: set[str] = set()
    while current != PROJECT_SCHEMA_VERSION:
        if current in visited:
            raise ValueError(f"schema migration cycle at {current!r}")
        visited.add(current)
        migration = MIGRATIONS.get(current)
        if migration is None:
            raise ValueError(
                f"unsupported schema version {current!r}; latest is {PROJECT_SCHEMA_VERSION!r}"
            )
        migrated = migration(migrated)
        next_version = migrated.get("schema_version")
        if not isinstance(next_version, str) or next_version == current:
            raise ValueError(f"migration from {current!r} did not advance the schema")
        current = next_version

    migrated_from = None if original_version == PROJECT_SCHEMA_VERSION else original_version
    return migrated, migrated_from
