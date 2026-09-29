# Changelog

## 0.3.0 - 2026-09-29 (development preview, pending whole-volume acceptance)

M3–M8 localization workflow, still governed by explicit human review:

- Schema 3.0 with explicit migration from 1.0 and 2.0.
- Structure analysis on Clean pages: panel gutters, bubble candidates and right-to-left
  reading-order candidates, with manual geometry editing and a versioned analysis fingerprint.
- Bounded, text-only translation context: same-page dialogue, prior pages, glossary and
  confirmed character facts.
- OpenAI-compatible translator adapter that only accepts loopback endpoints; images are
  never sent to the translation model and confirmed translations are never overwritten.
- Rule-based translation checks (empty/echoed/numeric/negation/glossary) plus an editable
  layout pass with safe polygons, vertical/horizontal CJK rendering and a three-image preview.
- Draft previews versus formal export with separate review gates; atomic PNG rendering that
  refuses to overwrite Original/Clean sources.
- Resumable `mls batch` with JSON event reports and UTF-8 CSV review lists, reviewed-CSV
  import guarded by SHA-256 and region-ID checks, and optional ranked OCR / local CSV
  translation draft scripts.
- GUI long operations (pairing, registration, detection, OCR, analysis, translation, layout,
  rendering, export) now run on a background task runner: queued progress dialog with a
  working cancel button, re-entrancy guard, and a window that refuses to close mid-task.
- Atomic project saves now `fsync` the temporary file before replacing `project.json`;
  the synthetic sample project is regenerated at schema 3.0.

Automatic OCR and translations remain unverified drafts; the last published release is 0.2.0.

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
