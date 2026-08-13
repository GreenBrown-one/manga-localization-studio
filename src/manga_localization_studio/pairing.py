"""Deterministic page import and multi-stage Original/Clean pairing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .errors import PairingError
from .imaging import (
    hash_similarity,
    image_size,
    list_images,
    perceptual_hash,
    read_image,
    same_aspect_ratio,
)
from .invalidation import invalidate_m2
from .models import (
    Page,
    PairingMethod,
    ProcessingStatus,
    Project,
    make_page_id,
)
from .persistence import ProjectDocument


@dataclass(frozen=True, slots=True)
class PairingCandidate:
    source_index: int
    clean_index: int
    score: float
    method: PairingMethod


@dataclass(frozen=True, slots=True)
class PairingSummary:
    total: int
    paired: int
    needs_review: int
    unpaired: int
    by_filename: int
    by_phash: int
    by_feature: int


def import_original_folder(document: ProjectDocument, folder: Path | str) -> int:
    root = Path(folder).expanduser().resolve()
    images = list_images(root, recursive=document.project.settings.recurse_folders)
    if not images:
        raise PairingError(f"No supported images found in {root}")

    existing = {
        str(document.resolve_path(page.source_path)).casefold(): page
        for page in document.project.pages
    }
    existing_by_id = {page.id: page for page in document.project.pages}
    imported: list[Page] = []
    for image_path in images:
        key = str(image_path).casefold()
        relative_key = image_path.relative_to(root).as_posix()
        candidate_id = make_page_id(document.project.id, relative_key)
        if key in existing or candidate_id in existing_by_id:
            page = existing[key] if key in existing else existing_by_id[candidate_id]
            invalidate_m2(page, "Original was reloaded")
            page.registration = None
            page.source_path = document.store_path(image_path)
            page.source_size = image_size(image_path)
        else:
            page = Page(
                id=candidate_id,
                source_path=document.store_path(image_path),
                source_size=image_size(image_path),
            )
        imported.append(page)

    document.project.original_dir = document.store_path(root)
    document.project.pages = imported
    document.project.touch()
    return len(imported)


def set_clean_folder(document: ProjectDocument, folder: Path | str) -> int:
    root = Path(folder).expanduser().resolve()
    images = list_images(root, recursive=document.project.settings.recurse_folders)
    if not images:
        raise PairingError(f"No supported images found in {root}")
    document.project.clean_dir = document.store_path(root)
    available = {str(path).casefold() for path in images}
    for page in document.project.pages:
        resolved = document.resolve_path(page.clean_path)
        if resolved is None or str(resolved).casefold() in available:
            continue
        invalidate_m2(page, "pairing changed")
        page.registration = None
        page.pairing_method = PairingMethod.UNPAIRED
        page.clean_path = None
        page.clean_size = None
        page.pairing_confidence = 0.0
        page.pairing_status = ProcessingStatus.PENDING
        page.warnings.append("Pairing: previous Clean page is not in the selected folder")
    document.project.touch()
    return len(images)


def _normalized_stem(path: Path) -> str:
    stem = path.stem.casefold()
    for suffix in ("_clean", "-clean", " clean", "_original", "-original", " original"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
    return "".join(character for character in stem if character.isalnum())


def _assign(
    page: Page, clean_path: Path, document: ProjectDocument, candidate: PairingCandidate
) -> None:
    invalidate_m2(page, "pairing changed")
    page.clean_size = image_size(clean_path)
    page.clean_path = document.store_path(clean_path)
    page.pairing_method = candidate.method
    page.pairing_confidence = round(float(candidate.score), 6)
    page.registration = None
    page.warnings = [warning for warning in page.warnings if not warning.startswith("Pairing:")]

    settings = document.project.settings
    if candidate.method is PairingMethod.FILENAME:
        page.pairing_status = ProcessingStatus.SUCCESS
    elif candidate.method is PairingMethod.PHASH:
        page.pairing_status = (
            ProcessingStatus.SUCCESS
            if candidate.score >= settings.phash_accept_threshold
            else ProcessingStatus.NEEDS_REVIEW
        )
    elif candidate.method is PairingMethod.FEATURE:
        page.pairing_status = (
            ProcessingStatus.SUCCESS
            if candidate.score >= settings.feature_accept_threshold
            else ProcessingStatus.NEEDS_REVIEW
        )
    if page.pairing_status is ProcessingStatus.NEEDS_REVIEW:
        page.warnings.append("Pairing: low confidence; confirm this page manually")


def _reset_automatic_pairs(project: Project) -> None:
    for page in project.pages:
        if page.pairing_method is PairingMethod.MANUAL:
            continue
        invalidate_m2(page, "pairing changed")
        page.registration = None
        page.pairing_method = PairingMethod.UNPAIRED
        page.clean_path = None
        page.clean_size = None
        page.pairing_confidence = 0.0
        page.pairing_status = ProcessingStatus.PENDING
        page.warnings = [warning for warning in page.warnings if not warning.startswith("Pairing:")]


def _filename_candidates(
    document: ProjectDocument,
    clean_paths: list[Path],
    available_sources: set[int],
    available_cleans: set[int],
) -> list[PairingCandidate]:
    clean_root = document.resolve_path(document.project.clean_dir)
    assert clean_root is not None

    relative_lookup: dict[str, list[int]] = {}
    name_lookup: dict[str, list[int]] = {}
    stem_lookup: dict[str, list[int]] = {}
    for index in available_cleans:
        path = clean_paths[index]
        relative_lookup.setdefault(path.relative_to(clean_root).as_posix().casefold(), []).append(
            index
        )
        name_lookup.setdefault(path.name.casefold(), []).append(index)
        stem_lookup.setdefault(_normalized_stem(path), []).append(index)

    candidates: list[PairingCandidate] = []
    original_root = document.resolve_path(document.project.original_dir)
    for source_index in available_sources:
        page = document.project.pages[source_index]
        source_path = document.resolve_path(page.source_path)
        assert source_path is not None
        matches: list[int] = []
        score = 0.0
        if original_root is not None:
            try:
                relative_key = source_path.relative_to(original_root).as_posix().casefold()
                matches = relative_lookup.get(relative_key, [])
                score = 1.0
            except ValueError:
                pass
        if len(matches) != 1:
            matches = name_lookup.get(source_path.name.casefold(), [])
            score = 0.995
        if len(matches) != 1:
            matches = stem_lookup.get(_normalized_stem(source_path), [])
            score = 0.98
        if len(matches) == 1:
            candidates.append(
                PairingCandidate(source_index, matches[0], score, PairingMethod.FILENAME)
            )
    return candidates


def _phash_candidates(
    document: ProjectDocument,
    clean_paths: list[Path],
    available_sources: set[int],
    available_cleans: set[int],
) -> tuple[list[PairingCandidate], dict[tuple[int, int], float]]:
    clean_hashes = {index: perceptual_hash(clean_paths[index]) for index in available_cleans}
    clean_sizes = {index: image_size(clean_paths[index]) for index in available_cleans}
    candidates: list[PairingCandidate] = []
    scores: dict[tuple[int, int], float] = {}

    for source_index in available_sources:
        page = document.project.pages[source_index]
        source_path = document.resolve_path(page.source_path)
        assert source_path is not None
        source_hash = perceptual_hash(source_path)
        for clean_index in available_cleans:
            if not same_aspect_ratio(page.source_size, clean_sizes[clean_index], tolerance=0.08):
                continue
            score = hash_similarity(source_hash, clean_hashes[clean_index])
            scores[(source_index, clean_index)] = score
            if score >= document.project.settings.phash_review_threshold:
                candidates.append(
                    PairingCandidate(source_index, clean_index, score, PairingMethod.PHASH)
                )
    return candidates, scores


def _scaled_gray(path: Path, max_dimension: int = 1000) -> np.ndarray:
    image = read_image(path, cv2.IMREAD_GRAYSCALE)
    height, width = image.shape[:2]
    scale = min(1.0, max_dimension / max(height, width))
    if scale < 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return image


def feature_similarity(source_path: Path, clean_path: Path) -> float:
    source = _scaled_gray(source_path)
    clean = _scaled_gray(clean_path)
    detector = cv2.ORB_create(nfeatures=1200, fastThreshold=10)
    source_keypoints, source_descriptors = detector.detectAndCompute(source, None)
    clean_keypoints, clean_descriptors = detector.detectAndCompute(clean, None)
    if source_descriptors is None or clean_descriptors is None:
        return 0.0
    if len(source_keypoints) < 8 or len(clean_keypoints) < 8:
        return 0.0

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = matcher.knnMatch(source_descriptors, clean_descriptors, k=2)
    good = [first for first, second in pairs if first.distance < 0.76 * second.distance]
    if len(good) < 6:
        return 0.0

    source_points = np.float32([source_keypoints[item.queryIdx].pt for item in good])
    clean_points = np.float32([clean_keypoints[item.trainIdx].pt for item in good])
    _, inlier_mask = cv2.findHomography(source_points, clean_points, cv2.RANSAC, 4.0)
    if inlier_mask is None:
        return 0.0
    inlier_ratio = float(np.mean(inlier_mask.ravel()))
    match_strength = min(1.0, len(good) / 60.0)
    return max(0.0, min(1.0, 0.72 * inlier_ratio + 0.28 * match_strength))


def _feature_candidates(
    document: ProjectDocument,
    clean_paths: list[Path],
    available_sources: set[int],
    available_cleans: set[int],
    phash_scores: dict[tuple[int, int], float],
) -> list[PairingCandidate]:
    candidates: list[PairingCandidate] = []
    for source_index in available_sources:
        page = document.project.pages[source_index]
        source_path = document.resolve_path(page.source_path)
        assert source_path is not None
        ranked = sorted(
            available_cleans,
            key=lambda clean_index: phash_scores.get((source_index, clean_index), 0.0),
            reverse=True,
        )[:5]
        for clean_index in ranked:
            score = feature_similarity(source_path, clean_paths[clean_index])
            if score >= max(0.12, document.project.settings.feature_accept_threshold * 0.65):
                candidates.append(
                    PairingCandidate(source_index, clean_index, score, PairingMethod.FEATURE)
                )
    return candidates


def _take_candidates(
    candidates: list[PairingCandidate],
    available_sources: set[int],
    available_cleans: set[int],
) -> list[PairingCandidate]:
    selected: list[PairingCandidate] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        if candidate.source_index not in available_sources:
            continue
        if candidate.clean_index not in available_cleans:
            continue
        selected.append(candidate)
        available_sources.remove(candidate.source_index)
        available_cleans.remove(candidate.clean_index)
    return selected


def auto_pair(document: ProjectDocument) -> PairingSummary:
    if not document.project.pages:
        raise PairingError("Load an Original folder before pairing")
    clean_root = document.resolve_path(document.project.clean_dir)
    if clean_root is None:
        raise PairingError("Load a Clean folder before pairing")
    clean_paths = list_images(clean_root, recursive=document.project.settings.recurse_folders)
    if not clean_paths:
        raise PairingError(f"No supported Clean images found in {clean_root}")

    _reset_automatic_pairs(document.project)
    manual_clean_paths = {
        str(document.resolve_path(page.clean_path)).casefold()
        for page in document.project.pages
        if page.pairing_method is PairingMethod.MANUAL and page.clean_path
    }
    available_sources = {
        index
        for index, page in enumerate(document.project.pages)
        if page.pairing_method is not PairingMethod.MANUAL
    }
    available_cleans = {
        index
        for index, path in enumerate(clean_paths)
        if str(path).casefold() not in manual_clean_paths
    }

    selected: list[PairingCandidate] = []
    selected.extend(
        _take_candidates(
            _filename_candidates(document, clean_paths, available_sources, available_cleans),
            available_sources,
            available_cleans,
        )
    )
    phash_candidates, phash_scores = _phash_candidates(
        document, clean_paths, available_sources, available_cleans
    )
    selected.extend(_take_candidates(phash_candidates, available_sources, available_cleans))
    selected.extend(
        _take_candidates(
            _feature_candidates(
                document,
                clean_paths,
                available_sources,
                available_cleans,
                phash_scores,
            ),
            available_sources,
            available_cleans,
        )
    )

    for candidate in selected:
        _assign(
            document.project.pages[candidate.source_index],
            clean_paths[candidate.clean_index],
            document,
            candidate,
        )
    for source_index in available_sources:
        page = document.project.pages[source_index]
        page.pairing_status = ProcessingStatus.NEEDS_REVIEW
        page.warnings.append("Pairing: no trustworthy Clean page candidate")

    document.project.touch()
    pages = document.project.pages
    return PairingSummary(
        total=len(pages),
        paired=sum(page.clean_path is not None for page in pages),
        needs_review=sum(page.pairing_status is ProcessingStatus.NEEDS_REVIEW for page in pages),
        unpaired=sum(page.clean_path is None for page in pages),
        by_filename=sum(page.pairing_method is PairingMethod.FILENAME for page in pages),
        by_phash=sum(page.pairing_method is PairingMethod.PHASH for page in pages),
        by_feature=sum(page.pairing_method is PairingMethod.FEATURE for page in pages),
    )


def manual_pair(document: ProjectDocument, page_id: str, clean_path: Path | str) -> None:
    page = document.project.page_by_id(page_id)
    target = Path(clean_path).expanduser().resolve()
    if not target.is_file():
        raise PairingError(f"Clean image does not exist: {target}")
    for other in document.project.pages:
        if other.id == page_id or other.clean_path is None:
            continue
        existing = document.resolve_path(other.clean_path)
        if existing is not None and str(existing).casefold() == str(target).casefold():
            raise PairingError(
                f"Clean image is already paired with {other.id}; choose a different page"
            )
    page.clean_size = image_size(target)
    page.clean_path = document.store_path(target)
    page.pairing_method = PairingMethod.MANUAL
    page.pairing_confidence = 1.0
    page.pairing_status = ProcessingStatus.MANUAL_CONFIRMED
    invalidate_m2(page, "pairing changed")
    page.registration = None
    page.warnings = [warning for warning in page.warnings if not warning.startswith("Pairing:")]
    document.project.touch()
