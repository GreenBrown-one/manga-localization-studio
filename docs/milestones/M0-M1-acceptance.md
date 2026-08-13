# M0 + M1 acceptance report

**Release:** 0.1.0

**Date:** 2026-08-12

**Scope gate:** Development stops before M2.

## Delivered

### M0

- Installable Python 3.11-3.13 package and PySide6 desktop application.
- New/open/save workflow with validated, atomic `project.json` persistence.
- Original and Clean folder selection, page list, side-by-side zoom/pan preview.
- Permanent page IDs, typed errors, rotating local log, and QUndoStack infrastructure.
- Manual pairing is undoable/redoable; app close persists state.

### M1

- One-to-one filename, pHash, and ORB/RANSAC feature fallback pairing.
- Pair confidence, status, warning, and manual correction.
- SIFT/ORB descriptor extraction and RANSAC affine/homography estimation.
- Persisted Source→Clean 3×3 matrix, sizes, match/inlier counts, and median reprojection error.
- Batch registration with page-level failure isolation.
- Four required synthetic transform scenarios: resize, crop, shift, and slight rotation.

## Automated verification

The release candidate was tested with CPython 3.12.13, OpenCV 4.14.0.94, NumPy 2.5.2,
Pydantic 2.13.4, and PySide6 6.11.1 in the Linux build environment:

```text
ruff check src tests scripts
pytest
```

| Check | Result |
|---|---|
| Core unit/integration/registration tests | **23 passed** in 4.16 s with coverage enabled |
| 300-page import + reopen | **Passed** in 0.10 s using generated 24×24 test pages |
| Single-page registration failure isolation | **Passed**: 1 success + 1 recorded failure |
| GUI offscreen smoke test | Locally skipped: container has no `libEGL.so.1`; CI explicitly installs it |
| Linux frozen executable build | **Passed**; 168 MiB single file; `--version` returned 0.1.0 |
| Windows executable workflow | Configured with tests, build, 8-second process smoke test, and artifact upload; awaiting first GitHub run |

Measured synthetic coordinate errors (full data: `registration-benchmark.json`):

| Scenario | Median coordinate error | Median feature reprojection error | Inliers / matches |
|---|---:|---:|---:|
| Resize | 0.0899 px | 0.4636 px | 237 / 399 |
| Crop | 0.0277 px | 0.0193 px | 616 / 761 |
| Shift | 0.0201 px | 0.0143 px | 796 / 858 |
| Slight rotation | 0.0780 px | 0.5511 px | 230 / 378 |

## Acceptance criteria

| Criterion | Evidence | State |
|---|---|---|
| Create, open, and save a project | Persistence and integration tests | **Pass** |
| Load hundreds of paths without embedding images | 300-page import/reopen test | **Pass** |
| Preserve state across restart | End-to-end reopen test | **Pass** |
| Pair by filename/pHash/features | Pairing unit tests and deterministic rerun | **Pass** |
| Manually correct a pair | Persistence test + QUndoStack command implementation | **Core pass; GUI smoke pending CI** |
| Map Source bbox to Clean coordinates | Four-corner transform and measured scenarios | **Pass** |
| Isolate a failed page | Mixed valid/featureless batch registration test | **Pass** |

## Known boundaries

- No OCR, translation, quality validation, Chinese layout, rendered preview, or localized export.
- The Linux environment validates the core and frozen package but lacks the system `libEGL.so.1`
  needed to import PySide6. The CI workflow installs that library; the Windows workflow separately
  starts the packaged GUI process before publishing its artifact.
- Registration on pages with very few visual features may require manual review; the transform is
  never silently labeled trustworthy in that case.
- pHash and feature thresholds are project settings and will need real-volume calibration in a
  later benchmark cycle.

## Gate decision

Core M0/M1 acceptance passes. The release gate remains open only for the first Windows GitHub
Actions build/smoke result and user review. M2 must not begin before both are complete.
