# Contributor instructions for coding agents

The committed baseline is milestone M0 + M1 only. Do not implement OCR, translation,
validation, layout, rendering, or export (M2-M8) until the user explicitly authorizes the
next milestone after reviewing `docs/milestones/M0-M1-acceptance.md`.

Preserve these invariants:

- Original and Clean images are paired and registered; no inpainting replaces Clean images.
- Page IDs are permanent after first import.
- Registration always maps Source coordinates to Clean coordinates and is persisted.
- A single-page failure is recorded and must not abort the whole volume.
- Every persisted change validates through the versioned Pydantic model.
- No model/API provider is introduced into the M0/M1 core.
- Third-party code, model, font, or dataset additions require a license entry.

Before proposing changes, run:

```bash
ruff check src tests scripts
pytest
```

Record milestone-level decisions in `docs/architecture.md` and measured results in
`docs/milestones/`.
