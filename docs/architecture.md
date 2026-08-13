# M0/M1 architecture

## Scope

Version 0.1.0 implements only the durable project foundation and the Original/Clean pairing and
registration path. It deliberately has no OCR, translator, validation, layout, renderer, or
export implementation. This keeps the M0/M1 acceptance surface measurable and prevents early
provider coupling.

## Module boundaries

| Module | Responsibility | Must not do |
|---|---|---|
| `models.py` | Versioned Pydantic data and stable IDs | Read images or invoke GUI |
| `persistence.py` | Atomic JSON save/load and portable paths | Perform workflow stages |
| `imaging.py` | Image decoding, metadata, pHash primitives | Choose page pairs |
| `pairing.py` | Folder import, staged one-to-one pairing, manual override | Modify source images |
| `registration.py` | Source→Clean feature transforms and coordinate mapping | Persist project state |
| `workflow.py` | Transaction-like operations shared by GUI/CLI | Contain widget logic |
| `gui/` | Review UI and QUndoStack commands | Reimplement core algorithms |
| `cli.py` | Headless automation | Diverge from GUI behavior |

## Durable state

`project.json` is validated before use. Writes go to a sibling temporary file followed by an
atomic replace. Every page receives a deterministic UUIDv5-derived ID on first import, and
re-import preserves the existing object when the source path remains present.

Image paths under the project directory are stored relatively; external paths stay absolute.
The schema version is distinct from the application version so migrations can be introduced
without guessing.

Each page has separate pairing and registration state. The shared status vocabulary is:

```text
pending / success / warning / failed / needs_review / manual_confirmed
```

This is intentionally richer than a Boolean `done` flag.

## Pairing algorithm

Pairing is one-to-one. A Clean page cannot be silently assigned twice.

1. Exact relative path, exact filename, then normalized stem.
2. 64-bit DCT perceptual hash for visually similar renamed pages.
3. ORB descriptor matching plus RANSAC inlier scoring for remaining candidates.
4. Low-confidence or unmatched pages become `needs_review` instead of aborting the volume.
5. A manual choice is `manual_confirmed`, invalidates old registration, and survives later
   automatic pairing runs.

The feature fallback evaluates only the five best pHash candidates per remaining source page.
This bounds the expensive stage for large books while still considering visually plausible
matches.

## Registration algorithm

The persisted 3×3 matrix always maps **Original/Source coordinates to Clean coordinates**.

1. Convert to grayscale, optionally downscale for feature extraction, and equalize contrast.
2. Extract SIFT descriptors; retry the page with ORB if SIFT cannot produce a stable result.
3. Apply a ratio test to descriptor matches.
4. Estimate both partial affine and homography candidates with RANSAC.
5. Prefer the simpler affine model when its inlier count and error are comparable; otherwise use
   the homography.
6. Store method, transform kind, match/inlier counts, median reprojection error, matrix, sizes,
   status, and warning.

`transform_bbox` maps all four corners before constructing the Clean axis-aligned bounding box.
This is required for later rotated or projective mappings.

## Failure isolation and recovery

- Batch registration catches `RegistrationError` per page and continues.
- Pairing and registration warnings live on the affected page.
- Every workflow mutation saves the document, so a restart does not force recomputation.
- Manual pairing is the first concrete QUndoStack command. The stack is an infrastructure seam
  for future editable region/layout commands.
- No user image is overwritten. M0/M1 only reads image files.

## Future adapter seams

M2 and later must add OCR, detector, translator, quality estimator, layout, and renderer modules
without putting provider-specific fields in the M0/M1 project/controller core. Model output must
be schema-validated structured data. A deterministic renderer—not an LLM—will eventually write
localized pages.

## Key decisions

| Decision | Reason |
|---|---|
| JSON before SQLite | Human-inspectable MVP state and simple recovery |
| Pydantic v2 | Runtime validation and generated JSON Schema |
| 3×3 matrix for every transform | One downstream coordinate API for affine and homography |
| SIFT then ORB | Accuracy first, broadly available fallback |
| Synthetic test pages | Reproducible, redistributable, no manga copyright risk |
| Single-file Windows build | Direct double-click path for non-developers |
