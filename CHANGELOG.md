# Changelog

## 0.2.0 - 2026-08-12

M2 text detection and Japanese OCR review:

- Schema 2.0 with explicit migration from 1.0 and permanent per-page Text Region IDs.
- Provider-neutral detector/OCR contracts plus a central lazy adapter registry.
- Model-free registered Original/Clean difference detection with persisted bbox, mask,
  orientation, confidence and Source→Clean mapping.
- Optional Apache-2.0 Manga OCR adapter and an honest manual-entry fallback.
- OCR content caching, optional cross-check, review states, per-region failure isolation and
  protection for manually confirmed text.
- M2 GUI tab with selectable image overlays, batch/current actions and undoable source-text review.
- Headless `adapters`, `detect`, `ocr`, `regions` and `set-text` commands.
- Synthetic M0-M2 sample, expanded tests, updated Windows release workflow and architecture docs.

Reading order, translation, validation, Chinese layout, rendering and export remain out of scope.

## 0.1.0 - 2026-08-12

First public M0/M1 release:

- Versioned `project.json` model and atomic persistence.
- Original/Clean folder loading with stable page IDs.
- Filename, perceptual-hash, and visual-feature pairing.
- Manual pairing correction with Undo/Redo.
- SIFT/ORB feature registration, RANSAC affine/homography estimation, and persisted matrices.
- Side-by-side desktop review UI and headless CLI.
- Synthetic sample project, automated tests, CI, and Windows executable workflow.

OCR, translation, fidelity validation, layout, rendering, and final export are intentionally not
part of this release.
