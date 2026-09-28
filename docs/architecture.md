# M0-M2 architecture

## Scope

Version 0.2.0 implements the durable project foundation, Original/Clean pairing and registration,
plus manga text detection and adapter-based Japanese OCR review. It deliberately has no panel
reading order, context, translation, validation, Chinese layout, renderer, or export code.

The core remains local-first and provider-neutral. A model produces structured data only; no AI
component writes pixels or edits the user's source images.

## Dependency direction

```mermaid
flowchart TD
    UI["gui / cli"] --> WF["workflow.py"]
    WF --> PAIR["pairing / registration"]
    WF --> DET["detection.py"]
    WF --> OCR["ocr.py"]
    DET --> API["adapters/contracts.py"]
    OCR --> API
    API --> REG["adapters/registry.py"]
    REG --> BUILTIN["built-in / optional adapters"]
    WF --> DATA["Pydantic models + persistence"]
```

Lower layers never import GUI widgets. Adapter implementations do not receive a `ProjectDocument`
and therefore cannot silently mutate project state. Orchestration validates and normalises their
output before persistence.

## Module boundaries

| Module | Responsibility | Must not do |
|---|---|---|
| `models.py` | Versioned provider-neutral Pydantic data and stable IDs | Read images or invoke GUI |
| `migrations.py` | Explicit one-version-at-a-time JSON migrations | Guess schema from app version |
| `persistence.py` | Atomic JSON save/load and portable paths | Perform workflow stages |
| `invalidation.py` | Shared stale-state transition for retained M2 data | Delete prior region text/masks |
| `pairing.py` | Import, staged one-to-one pairing, manual override | Modify source images |
| `registration.py` | Source→Clean feature transforms and coordinate mapping | Persist project state |
| `adapters/contracts.py` | Minimal detector/OCR request and result types | Know about project storage |
| `adapters/registry.py` | Central IDs, factories and availability checks | Instantiate every model at startup |
| `adapters/detectors/` | Concrete text-region proposals | Assign permanent IDs or write files |
| `adapters/ocr/` | Concrete text recognition | Trust or persist its own output |
| `detection.py` | Alignment, fingerprint, ID reconciliation, mask persistence | Contain detector-specific math |
| `ocr.py` | Crop, fingerprint, cross-check, statuses, manual protection | Contain GUI logic |
| `workflow.py` | Failure-isolated operations shared by GUI/CLI | Contain widgets or provider APIs |
| `gui/m2_panel.py` | Display/edit regions and choose adapters | Run OpenCV or model inference itself |

## Durable schema 2.0

`project.json` is validated before use. Writes go to a sibling temporary file followed by atomic
replace. Schema version is distinct from application version. `migrations.py` currently contains
the explicit `1.0 → 2.0` migration; an old project is migrated in memory on load and written as
2.0 on the next save.

Every page keeps independent pairing, registration, detection, and OCR records. Every text region
stores:

- permanent `page_<token>_region_<counter>` ID;
- Source bbox and transformed Clean bbox;
- content-addressed local mask path in `cache/detection/<page>/<region>-<fingerprints>.png`;
- orientation plus orientation/detection confidence;
- detector/OCR IDs and versions, content fingerprints, statuses, text and warnings;
- active/archived state, timestamps and optional cross-check output.

The numeric per-page counter only increases. Detection reruns greedily match new proposals to old
active regions by bbox IoU. A matched region retains its ID. Unmatched old regions become archived
and retain their data; they are never silently reassigned or deleted.

## Pairing and registration

Pairing remains one-to-one:

1. Exact relative path, filename, then normalised stem.
2. 64-bit DCT perceptual hash.
3. ORB matching and RANSAC inlier score for remaining candidates.
4. Low-confidence/unmatched pages become `needs_review`.
5. Manual pairing is `manual_confirmed` and is undoable.

Registration persists a 3×3 matrix mapping **Original/Source coordinates to Clean coordinates**.
SIFT is preferred and ORB is the fallback. Affine and homography candidates use RANSAC; the simpler
affine model wins when its inlier count/error are comparable. Counts, inliers, median reprojection
error and warnings remain inspectable in JSON.

Original reload, pairing changes, or registration changes invalidate downstream run fingerprints.
Existing regions and manually confirmed text remain visible, while geometry becomes review-only
and automatic OCR is downgraded until detection/OCR runs again.

## M2 detector

The built-in `original_clean_diff` adapter is deliberately small and readable:

1. Warp Clean into Source space using the inverse persisted matrix.
2. Compute a blurred absolute difference inside the valid registration footprint.
3. Threshold, remove tiny connected components and group nearby glyph changes.
4. Reject implausibly small/large regions.
5. Estimate orientation from anisotropic component grouping with an aspect-ratio fallback.
6. Return proposals and full-page binary masks to the orchestrator.

This uses the project's unique Original/Clean premise and works without model weights. Parameters
live in `ProjectSettings` (`detection_diff_threshold`, component/region area, grouping gap, padding,
and match IoU) and are visible/editable in `project.json`.

`comic-text-detector` was evaluated because the development plan names it, but its repository is
GPL-3.0. No code, imports, weights, or derivative adapter are distributed in this MIT project.
An out-of-process integration can be considered later after a separate license/design review.

## M2 OCR trust boundary

`MangaOCRAdapter` imports `manga_ocr` lazily, so opening the GUI, running detection, or using manual
entry does not load PyTorch. The optional extra is installed with `pip install -e ".[ocr]"`; its
model is downloaded by upstream on first use and is not kept in this repository.

The orchestrator never assumes OCR is correct:

- empty output → `review_required`;
- low confidence or adapter warnings → `warning`;
- optional secondary-adapter disagreement below the configured similarity → `review_required`;
- adapter exception → `failed` on that region only;
- user-reviewed text → `manual_confirmed`.

Ordinary OCR runs do not overwrite `manual_confirmed` text. An explicit force run is required.
Cross-check text is stored separately; adapter-private response objects are not persisted.

## Cache and failure isolation

Detection fingerprints include Original/Clean SHA-256, registration matrix, adapter ID/version and
settings. OCR fingerprints include crop bytes, bbox/orientation, adapter versions, cross-check
choice and threshold. Matching fingerprints reuse persisted output.

- Every region OCR mutation is saved immediately.
- Batch detection records a failed run on one page and continues.
- Batch OCR records a failed region and continues through the page and volume.
- A detector failure leaves previous regions untouched.
- New masks use content-addressed filenames, so a partial failed run cannot overwrite the masks
  still referenced by the last valid page state; unreferenced files are safe rebuildable cache.
- Source/Clean files are read-only; cache files are separate and reproducible.

## GUI separation

`ImageView` owns only image display, zoom/pan and selectable overlays. `M2Panel` owns only adapter
selectors, region list and editable source text. `MainWindow` translates signals into
`ProjectWorkflow` calls. `EditRegionTextCommand` uses the existing `QUndoStack` and delegates the
actual state mutation to `ocr.set_region_text`.

The synchronous service API also supports CLI and tests. Long model calls can later move to a Qt
worker without changing detector/OCR contracts or project data.

## Adding an adapter

1. Implement `TextDetectorAdapter` or `OCRAdapter` from `adapters/contracts.py`.
2. Return only `DetectionProposal` or `OCRResult`; raise a recoverable exception on failure.
3. Add metadata, a lazy factory and an availability check in `adapters/registry.py`.
4. Add unit tests using a synthetic request and update `THIRD_PARTY_LICENSES.md`.

No core model, workflow branch, GUI widget, or schema migration should be required merely to change
a provider.

## Packaging decision

The release EXE stays lightweight and contains the built-in detector plus manual OCR review. The
full source installer adds `manga-ocr`, PyTorch and Transformers; upstream downloads the ~400 MB
model on first use. This avoids hiding a very large ML stack in the normal Windows download while
keeping full OCR one double-click away.

## 0.3.0 local workflow candidate

The user authorised the local M3–M8 candidate on 2026-09-27. Schema 3.0 adds panels, bubbles,
reading order, versioned per-region translation and layout records, a glossary, and bounded
character/story memory. Migrations remain explicit (1.0 → 2.0 → 3.0). A whole-project validation
pass precedes atomic save; invalid edits do not replace a valid `project.json` on disk.

`structure.py` derives candidate panels and enclosed light bubble components from Clean. It maps
regions into Clean coordinates using the persisted registration, then proposes Japanese right-to-left
order. Missing or ambiguous geometry stays visible as `needs_review`; manual polygons, region
associations and order are persisted. A large white panel interior can resemble a bubble, so
real-page review is a release gate.

`context.py` sends text only: same-page OCR, a bounded prior-page window, glossary, and explicitly
confirmed information. It never turns an inferred gender or relationship into a confirmed fact.
`translation.py` batches by permanent region ID, validates the adapter's structured response,
stores source snapshots and content fingerprints, and protects manual translations. The first
translator uses an OpenAI-compatible endpoint restricted to a literal loopback IP, disables proxies
and redirects for model calls, and never sends image pixels. Runtime/model downloads are a separate
installation step.

`validation.py` flags simple structural risks such as empty/copied text, altered Arabic numbers,
missing terms and possible negation loss. `VALIDATED` means these **rules** passed; it is not proof
of semantic fidelity. `rendering.py` therefore requires `MANUAL_CONFIRMED` translation for formal
export. `--draft` permits an explicitly unreviewed local preview. The renderer starts with Clean,
clips text to the stored safe polygon, writes a separate PNG atomically, and rejects every
Original/Clean path as an output target.

`batch.py` connects the same workflow stages into one resumable command. It creates a project
only when absent, imports/pairs only on that first run, and then uses persisted registration,
detection and structure cache state. OCR and local translation require explicit flags and per-run
region limits. By default, translation selects only manually confirmed Japanese source text.
Each run writes a JSON event log and a CSV review queue outside the image folders; a report-only
mode does not mutate `project.json`. Replanning preserves manually confirmed layout when its
translation has not changed. `import-text-csv` checks each approved row against the source image
SHA-256, region ID and bbox, backs up the project and applies all rows in one validated save.
The optional isolated PaddleOCR script adds only unconfirmed text proposals to a CSV. Formal
export still goes through the renderer's per-region gates.

`LocalizationPanel` exposes the editable records, three-image comparison and review actions.
`MainWindow` routes its signals through the same `ProjectWorkflow` used by CLI. GUI calls to OCR and
translation remain synchronous; large batches need worker-based progress and cancellation before
they can be considered fully accepted desktop UX.

The measured local result and remaining M3–M8 work are in
[`M3-M8-local-preview.md`](milestones/M3-M8-local-preview.md). The 0.2.0 M2 release remains the last
published version.
