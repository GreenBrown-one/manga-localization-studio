"""Apply only explicitly approved source transcriptions from a review CSV."""

from __future__ import annotations

import csv
import shutil
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .cache import file_sha256
from .models import OCRStatus
from .ocr import set_region_text
from .persistence import ProjectDocument


def import_reviewed_text(document: ProjectDocument, csv_path: Path | str) -> dict:
    """Validate every approved row before changing a project; keep a SHA-checked backup."""

    path = Path(csv_path).expanduser().resolve()
    required = {"approved", "confirmed_text", "page_id", "region_id", "source_sha256", "source_bbox"}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as input_file:
            reader = csv.DictReader(input_file)
            if reader.fieldnames is None or not required.issubset(reader.fieldnames):
                raise ValueError(f"review CSV lacks required columns: {sorted(required)}")
            rows = list(reader)
    except OSError as exc:
        raise ValueError(f"cannot read review CSV {path}: {exc}") from exc

    page_lookup = {page.id: page for page in document.project.pages}
    page_hashes: dict[str, str] = {}
    changes: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    skipped = 0
    for line_number, row in enumerate(rows, start=2):
        approval = (row.get("approved") or "").strip().casefold()
        if approval not in {"", "no", "yes", "是"}:
            raise ValueError(f"CSV line {line_number}: approved must be yes, no, or blank")
        if approval not in {"yes", "是"}:
            skipped += 1
            continue
        page_id = (row.get("page_id") or "").strip()
        region_id = (row.get("region_id") or "").strip()
        key = (page_id, region_id)
        if key in seen:
            raise ValueError(f"CSV line {line_number}: duplicate approved region {region_id}")
        seen.add(key)
        page = page_lookup.get(page_id)
        if page is None:
            raise ValueError(f"CSV line {line_number}: unknown page {page_id}")
        try:
            region = page.region_by_id(region_id)
        except KeyError as exc:
            raise ValueError(f"CSV line {line_number}: unknown region {region_id}") from exc
        if not region.active:
            raise ValueError(f"CSV line {line_number}: archived region {region_id}")
        expected_box = ",".join(map(str, region.source_bbox.as_tuple()))
        if (row.get("source_bbox") or "").strip() != expected_box:
            raise ValueError(f"CSV line {line_number}: region geometry changed; regenerate the CSV")
        if page_id not in page_hashes:
            source_path = document.resolve_path(page.source_path)
            if source_path is None:
                raise ValueError(f"CSV line {line_number}: missing Original image")
            page_hashes[page_id] = file_sha256(source_path)
        if (row.get("source_sha256") or "").strip().casefold() != page_hashes[page_id]:
            raise ValueError(f"CSV line {line_number}: Original image changed; regenerate the CSV")
        text = (row.get("confirmed_text") or "").strip()
        if not text or len(text) > 2000:
            raise ValueError(f"CSV line {line_number}: confirmed_text must contain 1–2000 characters")
        if region.ocr_status is OCRStatus.MANUAL_CONFIRMED:
            if region.source_text != text:
                raise ValueError(
                    f"CSV line {line_number}: {region_id} has a different confirmed text; edit it in the project"
                )
            skipped += 1
            continue
        changes.append((page_id, region_id, text))

    if not changes:
        return {"applied": 0, "skipped": skipped, "backup": None, "backup_sha256": None}

    backup_dir = document.path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = backup_dir / f"project-before-text-import-{stamp}-{uuid4().hex[:8]}.json"
    original_sha256 = file_sha256(document.path)
    shutil.copy2(document.path, backup)
    backup_sha256 = file_sha256(backup)
    if backup_sha256 != original_sha256:
        raise ValueError("project backup checksum changed during copy; no text was imported")
    for page_id, region_id, text in changes:
        set_region_text(document, page_id, region_id, text, confirmed=True, save=False)
    document.save()
    return {
        "applied": len(changes),
        "skipped": skipped,
        "backup": str(backup),
        "backup_sha256": backup_sha256,
    }
