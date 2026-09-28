# Contributor instructions for coding agents

The published baseline is milestone M0 + M1 + M2. The user authorised local M3–M8 development
and real-page testing on 2026-09-27. Work in the 0.3.0 candidate remains subject to the measured
acceptance record in `docs/milestones/M3-M8-local-preview.md`; do not describe it as a published
or fully accepted release.

Preserve these invariants:

- Original and Clean images are paired and registered; no inpainting replaces Clean images.
- Page IDs are permanent after first import.
- Registration always maps Source coordinates to Clean coordinates and is persisted.
- A single-page failure is recorded and must not abort the whole volume.
- Every persisted change validates through the versioned Pydantic model.
- Project models and orchestration remain provider-neutral; model APIs stay behind adapters.
- Text Region IDs are permanent; detection reruns reconcile or archive rather than silently reuse.
- Detector/OCR implementations stay behind `adapters/contracts.py` and the central registry.
- OCR output is untrusted, editable, cross-checkable, and protected after manual confirmation.
- Detection/OCR content fingerprints and region masks are persisted outside source images.
- Batch reruns preserve confirmed text/layout; OCR and translation calls require explicit bounded opt-in.
- Reports, previews and exports stay separate from Original/Clean image folders.
- Third-party code, model, font, or dataset additions require a license entry.

Before proposing changes, run:

```bash
ruff check src tests scripts benchmarks
pytest
```

Record milestone-level decisions in `docs/architecture.md` and measured results in
`docs/milestones/`.
