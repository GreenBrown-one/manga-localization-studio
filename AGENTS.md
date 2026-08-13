# Contributor instructions for coding agents

The committed baseline is milestone M0 + M1 + M2. Do not implement panels/reading order,
translation, validation, layout, rendering, or export (M3-M8) until the user explicitly authorizes
the next milestone after reviewing `docs/milestones/M2-acceptance.md`.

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
- Third-party code, model, font, or dataset additions require a license entry.

Before proposing changes, run:

```bash
ruff check src tests scripts benchmarks
pytest
```

Record milestone-level decisions in `docs/architecture.md` and measured results in
`docs/milestones/`.
