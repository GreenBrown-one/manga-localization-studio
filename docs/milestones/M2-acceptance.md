# M2 acceptance report — text detection and Japanese OCR review

- Date: 2026-08-12
- Application: 0.2.0
- Project schema: 2.0
- Gate: stop after M2; M3 is not authorised

## Delivered scope

| Requirement | Evidence | Result |
|---|---|---|
| Detect manga text regions | Registered Original/Clean difference Adapter; synthetic benchmark | Pass |
| Save bbox and mask | Source/Clean `BoundingBox` plus atomic local PNG mask per region | Pass |
| Save orientation | Component-direction estimate plus aspect fallback; vertical/horizontal benchmark | Pass |
| Permanent region ID | Monotonic page counter, IoU reconciliation, archive instead of delete | Pass |
| Replaceable OCR | Provider-neutral contracts, central lazy registry, Manga OCR and manual adapters | Pass |
| Horizontal/vertical/furigana-capable OCR path | Upstream Manga OCR Python API; adapter passes whole multi-line crop | Implemented |
| OCR untrusted states | `ok / warning / review_required / failed / manual_confirmed` | Pass |
| Optional OCR cross-check | Normalised similarity threshold; secondary output stored separately | Pass |
| Manual review | Selectable overlays, editable Japanese source text, confirm and Undo/Redo | Pass |
| Cached intermediate state | SHA-256 detector and crop/adapter fingerprints | Pass |
| Failure isolation | Detector per page; OCR per region; persisted error state | Pass |
| Schema compatibility | Explicit 1.0 → 2.0 migration test | Pass |
| No M3+ work | No panel order, context, translation, layout, renderer or export | Pass |

## Synthetic benchmark

Command:

```bash
python benchmarks/m2_synthetic.py
```

Measured on Python 3.12.13, OpenCV 4.14.0 and NumPy 2.5.2. Full machine-readable output is in
[`m2-synthetic-benchmark.json`](m2-synthetic-benchmark.json).

| Metric | Result |
|---|---:|
| Pages | 12 |
| First-run failures | 0 |
| Text-region recall at best IoU ≥ 0.50 | 100% (12/12) |
| Mean best bbox IoU | 0.7655 |
| Horizontal/vertical orientation accuracy | 100% (12/12) |
| Cache hit rate on unchanged rerun | 100% (12/12) |
| Region ID stability on forced rerun | 100% (12/12 pages) |
| Failure-isolation scenario | 1 failed registration page; other 11 processed |

Timing is recorded for regression detection, not as a cross-machine promise: 0.1290 s first run
and 0.0014 s cached run for 12 small synthetic pages in this environment.

## Automated tests

Local verification before publication:

```text
ruff check src tests scripts benchmarks: pass
pytest: 35 passed, 1 skipped
```

The skipped local tests are Qt offscreen smoke tests because this Linux container lacks
`libEGL.so.1`. The source compiles; the repository's Ubuntu CI installs `libegl1`, and the Windows
workflow runs both Qt tests plus a packaged-process smoke test. Final CI/build status is reported
alongside the public release.

A Linux PyInstaller smoke build also passed: 168 MiB single file, `--version` returned `0.2.0`, and
recursive archive inspection confirmed the detector, OCR, migration, Adapter and M2 panel modules
were included. Missing host XCB/EGL libraries only affect launching this Linux GUI in the current
minimal container; the released target is built independently on `windows-latest`.

Test coverage added for:

- schema migration and persisted defaults;
- detector mask, bbox, orientation, cache and permanent ID;
- failed page retaining previous region data;
- transactional rollback when a region mask cannot be written;
- stale OCR invalidation when detector input changes without moving a bbox;
- OCR success/cache/cross-check/manual protection;
- explicit cross-check disablement overriding a saved project default;
- per-region OCR exception persistence;
- rejection of region geometry outside its page coordinate space;
- retention of stale Clean-space geometry for review while a page is temporarily unpaired;
- Original-folder relocation preserving page/region IDs while downgrading stale automatic OCR;
- generic settings CLI validation and persistence;
- M2 panel region list and image overlay (CI environment).

## Real optional dependency verification

An isolated CPU environment installed and imported the actual upstream stack without downloading
model weights:

```text
manga-ocr 0.1.16
torch 2.13.0+cpu
transformers 5.15.0
public API: from manga_ocr import MangaOcr
```

The install script first uses PyTorch's official CPU wheel index. This prevents the default Linux
resolver from pulling a multi-gigabyte CUDA stack. The application imports Manga OCR lazily; the
lightweight EXE and model-free detector do not load it.

## Honest validation limit

This repository does not include copyrighted manga, Manga109 samples, Japanese fonts, or the
~400 MB `kha-white/manga-ocr-base` weights. Therefore this acceptance run verifies the real package
installation/API and the complete adapter/orchestration contract, but does **not** claim a measured
Japanese character accuracy score on real manga.

The synthetic public sample exercises detection and manual review. A user acceptance pass with
lawfully supplied pages is still required to judge OCR quality, furigana, stylised SFX and scan
quality. Low-quality or uncertain OCR is expected to be edited; it is not promoted automatically
to trusted text.

## License decision

- `manga-ocr` 0.1.16 and its default model are marked Apache-2.0 upstream. The model is downloaded
  by upstream at first use and is not redistributed here.
- `comic-text-detector` is GPL-3.0. No source, imports, weights or derivative code were included in
  this MIT repository. The built-in detector is an independent OpenCV implementation based on the
  project's Original/Clean input premise.
- Optional transitive dependency modes are recorded in `THIRD_PARTY_LICENSES.md`.

## Known M2 limits

- Difference detection assumes Clean is the same artwork with text removed and that registration
  is trustworthy. Large art changes can produce false regions.
- Orientation can remain `unknown` for square/mixed blocks; Manga OCR itself still receives the
  full crop and auto-recognises layout.
- The lightweight EXE supports detection and manual transcription but does not bundle the large
  Manga OCR stack. `install_and_run.bat` provides the full path.
- Model initialisation/inference currently uses the synchronous service API. The GUI reports model
  loading, but a future UI-only worker refactor would improve responsiveness without changing core
  contracts.
- Cross-check requires a second installed OCR Adapter; only Manga OCR and manual entry ship now.

## Acceptance decision

M2 implementation is ready for public 0.2.0 publication and user review. Do not begin M3 until the
user reviews this report and explicitly authorises panels/bubbles/reading-order work.
