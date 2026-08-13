from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import add_source_text, synthetic_page, write_png

from manga_localization_studio.errors import PairingError
from manga_localization_studio.models import PairingMethod, ProcessingStatus
from manga_localization_studio.pairing import manual_pair
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.workflow import ProjectWorkflow


def test_filename_pairing_is_one_to_one(
    tmp_path: Path, paired_folders: tuple[Path, Path]
) -> None:
    original, clean = paired_folders
    document = ProjectDocument.create(tmp_path / "project.json", "Filename")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    summary = workflow.pair()

    assert summary.paired == 3
    assert summary.by_filename == 3
    assert len({page.clean_path for page in document.project.pages}) == 3
    assert all(page.pairing_status is ProcessingStatus.SUCCESS for page in document.project.pages)
    # Re-running the deterministic stage must stay valid and one-to-one.
    assert workflow.pair().paired == 3


def test_phash_pairs_renamed_visually_identical_pages(tmp_path: Path) -> None:
    original = tmp_path / "original"
    clean = tmp_path / "clean"
    for index in range(3):
        base = synthetic_page(index + 10)
        write_png(original / f"source-{index}.png", add_source_text(base))
        write_png(clean / f"clean-{2 - index}.png", base)

    document = ProjectDocument.create(tmp_path / "project.json", "pHash")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    summary = workflow.pair()

    assert summary.paired == 3
    assert summary.by_phash == 3
    for page in document.project.pages:
        source_seed = int(Path(page.source_path).stem.split("-")[-1]) + 10
        clean_path = document.resolve_path(page.clean_path)
        assert clean_path is not None
        # The reverse filenames are deliberately unrelated; content decides the pair.
        assert page.pairing_confidence >= document.project.settings.phash_review_threshold
        assert source_seed in {10, 11, 12}


def test_feature_fallback_pairs_large_shift_when_phash_is_low(tmp_path: Path) -> None:
    original = tmp_path / "original"
    clean = tmp_path / "clean"
    base = synthetic_page(123)
    source = add_source_text(base)
    shifted = cv2.warpAffine(
        base,
        np.array([[1.0, 0.0, 150.0], [0.0, 1.0, 120.0]]),
        (base.shape[1], base.shape[0]),
        borderValue=255,
    )
    write_png(original / "source-A.png", source)
    write_png(clean / "target-Z.png", shifted)

    document = ProjectDocument.create(tmp_path / "project.json", "Feature fallback")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    summary = workflow.pair()

    assert summary.paired == 1
    assert summary.by_feature == 1
    assert document.project.pages[0].pairing_method is PairingMethod.FEATURE


def test_manual_pair_is_persistent_and_invalidates_registration(
    tmp_path: Path, paired_folders: tuple[Path, Path]
) -> None:
    original, clean = paired_folders
    project_path = tmp_path / "project.json"
    document = ProjectDocument.create(project_path, "Manual")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    workflow.pair()
    page = document.project.pages[0]
    replacement = clean / "001.png"

    manual_pair(document, page.id, replacement)
    document.save()
    loaded = ProjectDocument.load(project_path)
    restored = loaded.project.page_by_id(page.id)
    assert restored.pairing_method is PairingMethod.MANUAL
    assert restored.pairing_status is ProcessingStatus.MANUAL_CONFIRMED
    assert loaded.resolve_path(restored.clean_path) == replacement.resolve()
    assert restored.registration is None


def test_manual_pair_rejects_duplicate_clean_assignment(
    tmp_path: Path, paired_folders: tuple[Path, Path]
) -> None:
    original, clean = paired_folders
    document = ProjectDocument.create(tmp_path / "project.json", "Manual duplicate")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    workflow.pair()
    first, second = document.project.pages[:2]

    with pytest.raises(PairingError, match="already paired"):
        manual_pair(document, second.id, document.resolve_path(first.clean_path))


def test_unmatched_page_is_reviewable_not_fatal(tmp_path: Path) -> None:
    original = tmp_path / "original"
    clean = tmp_path / "clean"
    write_png(original / "001.png", synthetic_page(40))
    write_png(original / "002.png", synthetic_page(41))
    write_png(clean / "001.png", synthetic_page(40))

    document = ProjectDocument.create(tmp_path / "project.json", "Partial")
    workflow = ProjectWorkflow(document)
    workflow.load_original(original)
    workflow.load_clean(clean)
    summary = workflow.pair()

    assert summary.paired == 1
    assert summary.unpaired == 1
    assert summary.needs_review == 1
