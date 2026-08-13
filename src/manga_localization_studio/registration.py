"""Feature-based Source-to-Clean registration with RANSAC transforms."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from .errors import RegistrationError
from .imaging import read_image
from .models import (
    ImageSize,
    ProcessingStatus,
    RegistrationMethod,
    RegistrationRecord,
    TransformKind,
)


@dataclass(frozen=True, slots=True)
class _FeatureSet:
    method: RegistrationMethod
    keypoints: list
    descriptors: np.ndarray
    coordinate_scale: float


@dataclass(frozen=True, slots=True)
class _TransformCandidate:
    matrix: np.ndarray
    kind: TransformKind
    inlier_mask: np.ndarray
    median_error: float


def _prepare(image: np.ndarray, max_dimension: int = 2200) -> tuple[np.ndarray, float]:
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = image.shape[:2]
    scale = min(1.0, max_dimension / max(height, width))
    if scale < 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    image = cv2.equalizeHist(image)
    return image, scale


def _features(image: np.ndarray, method: RegistrationMethod) -> _FeatureSet:
    prepared, scale = _prepare(image)
    if method is RegistrationMethod.SIFT:
        if not hasattr(cv2, "SIFT_create"):
            raise RegistrationError("This OpenCV build does not include SIFT")
        detector = cv2.SIFT_create(nfeatures=5000, contrastThreshold=0.025)
    else:
        detector = cv2.ORB_create(nfeatures=5000, fastThreshold=8)
    keypoints, descriptors = detector.detectAndCompute(prepared, None)
    if descriptors is None or len(keypoints) < 6:
        raise RegistrationError(f"{method.value.upper()} found too few visual features")
    return _FeatureSet(method, keypoints, descriptors, scale)


def _good_matches(source: _FeatureSet, clean: _FeatureSet) -> list:
    norm = cv2.NORM_L2 if source.method is RegistrationMethod.SIFT else cv2.NORM_HAMMING
    matcher = cv2.BFMatcher(norm)
    pairs = matcher.knnMatch(source.descriptors, clean.descriptors, k=2)
    ratio = 0.73 if source.method is RegistrationMethod.SIFT else 0.76
    good = [first for first, second in pairs if first.distance < ratio * second.distance]
    if len(good) < 6:
        raise RegistrationError(
            f"{source.method.value.upper()} produced only {len(good)} reliable matches"
        )
    return good


def _original_points(features: _FeatureSet, matches: list, query: bool) -> np.ndarray:
    indices = [item.queryIdx if query else item.trainIdx for item in matches]
    return (
        np.float64([features.keypoints[index].pt for index in indices]) / features.coordinate_scale
    )


def _reprojection_error(
    matrix: np.ndarray,
    source_points: np.ndarray,
    clean_points: np.ndarray,
    inlier_mask: np.ndarray,
) -> float:
    projected = cv2.perspectiveTransform(source_points.reshape(-1, 1, 2), matrix).reshape(-1, 2)
    errors = np.linalg.norm(projected - clean_points, axis=1)
    selected = errors[inlier_mask.astype(bool)]
    if selected.size == 0:
        return float("inf")
    return float(np.median(selected))


def _estimate_affine(
    source_points: np.ndarray, clean_points: np.ndarray
) -> _TransformCandidate | None:
    matrix, mask = cv2.estimateAffinePartial2D(
        source_points,
        clean_points,
        method=cv2.RANSAC,
        ransacReprojThreshold=4.0,
        maxIters=5000,
        confidence=0.995,
        refineIters=20,
    )
    if matrix is None or mask is None:
        return None
    homogeneous = np.vstack([matrix, [0.0, 0.0, 1.0]])
    mask = mask.ravel().astype(bool)
    return _TransformCandidate(
        matrix=homogeneous,
        kind=TransformKind.AFFINE,
        inlier_mask=mask,
        median_error=_reprojection_error(homogeneous, source_points, clean_points, mask),
    )


def _estimate_homography(
    source_points: np.ndarray, clean_points: np.ndarray
) -> _TransformCandidate | None:
    if len(source_points) < 8:
        return None
    matrix, mask = cv2.findHomography(
        source_points,
        clean_points,
        cv2.RANSAC,
        ransacReprojThreshold=4.0,
        maxIters=5000,
        confidence=0.995,
    )
    if matrix is None or mask is None:
        return None
    mask = mask.ravel().astype(bool)
    return _TransformCandidate(
        matrix=matrix,
        kind=TransformKind.HOMOGRAPHY,
        inlier_mask=mask,
        median_error=_reprojection_error(matrix, source_points, clean_points, mask),
    )


def _choose_transform(candidates: list[_TransformCandidate]) -> _TransformCandidate:
    viable = [item for item in candidates if int(item.inlier_mask.sum()) >= 5]
    if not viable:
        raise RegistrationError("RANSAC could not find a stable transform")
    viable.sort(key=lambda item: (-int(item.inlier_mask.sum()), item.median_error))
    best = viable[0]
    affine = next((item for item in viable if item.kind is TransformKind.AFFINE), None)
    if affine is not None:
        enough_inliers = affine.inlier_mask.sum() >= best.inlier_mask.sum() * 0.82
        comparable_error = affine.median_error <= max(1.0, best.median_error * 1.35)
        if enough_inliers and comparable_error:
            best = affine
    return best


def register_arrays(
    source_image: np.ndarray,
    clean_image: np.ndarray,
    *,
    preferred: Literal["auto", "sift", "orb"] = "auto",
    max_error: float = 5.0,
) -> RegistrationRecord:
    methods = {
        "auto": [RegistrationMethod.SIFT, RegistrationMethod.ORB],
        "sift": [RegistrationMethod.SIFT],
        "orb": [RegistrationMethod.ORB],
    }[preferred]
    failures: list[str] = []

    for method in methods:
        try:
            source_features = _features(source_image, method)
            clean_features = _features(clean_image, method)
            matches = _good_matches(source_features, clean_features)
            source_points = _original_points(source_features, matches, query=True)
            clean_points = _original_points(clean_features, matches, query=False)
            best = _choose_transform(
                [
                    candidate
                    for candidate in (
                        _estimate_affine(source_points, clean_points),
                        _estimate_homography(source_points, clean_points),
                    )
                    if candidate is not None
                ]
            )
            inliers = int(best.inlier_mask.sum())
            inlier_ratio = inliers / len(matches)
            warning = None
            status = ProcessingStatus.SUCCESS
            if best.median_error > max_error or inlier_ratio < 0.35:
                status = ProcessingStatus.NEEDS_REVIEW
                warning = (
                    f"Transform is uncertain: median error {best.median_error:.2f}px, "
                    f"inlier ratio {inlier_ratio:.0%}"
                )
            return RegistrationRecord(
                method=method,
                transform_kind=best.kind,
                matrix=best.matrix.astype(float).tolist(),
                source_size=ImageSize(
                    width=int(source_image.shape[1]), height=int(source_image.shape[0])
                ),
                clean_size=ImageSize(
                    width=int(clean_image.shape[1]), height=int(clean_image.shape[0])
                ),
                match_count=len(matches),
                inlier_count=inliers,
                median_reprojection_error=best.median_error,
                status=status,
                warning=warning,
            )
        except (cv2.error, RegistrationError, ValueError) as exc:
            failures.append(f"{method.value}: {exc}")
    raise RegistrationError("; ".join(failures) or "Registration failed")


def register_files(
    source_path: Path | str,
    clean_path: Path | str,
    *,
    preferred: Literal["auto", "sift", "orb"] = "auto",
    max_error: float = 5.0,
) -> RegistrationRecord:
    source = read_image(source_path, cv2.IMREAD_GRAYSCALE)
    clean = read_image(clean_path, cv2.IMREAD_GRAYSCALE)
    return register_arrays(source, clean, preferred=preferred, max_error=max_error)


def transform_points(matrix: list[list[float]] | np.ndarray, points: np.ndarray) -> np.ndarray:
    transform = np.asarray(matrix, dtype=np.float64)
    coordinates = np.asarray(points, dtype=np.float64).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(coordinates, transform).reshape(-1, 2)


def transform_bbox(
    matrix: list[list[float]] | np.ndarray,
    bbox: tuple[float, float, float, float],
    *,
    clip_size: ImageSize | None = None,
) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = bbox
    corners = np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], dtype=np.float64)
    mapped = transform_points(matrix, corners)
    minimum = mapped.min(axis=0)
    maximum = mapped.max(axis=0)
    result = [float(minimum[0]), float(minimum[1]), float(maximum[0]), float(maximum[1])]
    if clip_size is not None:
        result[0] = min(max(result[0], 0.0), float(clip_size.width))
        result[2] = min(max(result[2], 0.0), float(clip_size.width))
        result[1] = min(max(result[1], 0.0), float(clip_size.height))
        result[3] = min(max(result[3], 0.0), float(clip_size.height))
    return tuple(result)


def median_coordinate_error(
    estimated_matrix: list[list[float]] | np.ndarray,
    expected_matrix: list[list[float]] | np.ndarray,
    points: np.ndarray,
) -> float:
    estimated = transform_points(estimated_matrix, points)
    expected = transform_points(expected_matrix, points)
    return float(np.median(np.linalg.norm(estimated - expected, axis=1)))
