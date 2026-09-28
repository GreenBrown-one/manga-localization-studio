# Product roadmap and non-negotiable constraints

The [detailed Chinese development plan](development-plan.zh-CN.md) supplied for this project is
the architectural source of truth. This public roadmap summarizes its milestone gates without
claiming unfinished features.

| Milestone | Deliverable | Current state |
|---|---|---|
| M0 | Project scaffold, desktop UI, persistence, previews, errors, Undo/Redo | Implemented in 0.1.0 |
| M1 | Original/Clean pairing, confidence, manual correction, feature registration | Implemented in 0.1.0 |
| M2 | Manga text detection and adapter-based OCR | Implemented in 0.2.0 |
| M3 | Panels, bubbles, and Japanese reading order | 0.3.0 heuristic candidate; real-page association needs review |
| M4 | Context capsules and translation memory | Bounded text context, glossary and confirmed prior dialogue implemented; automatic memory curation pending |
| M5 | Replaceable translator adapters | Loopback-only OpenAI-compatible text adapter implemented; local runtime acceptance pending |
| M6 | Structural/rule/QE fidelity validation and selective post-editing | Deterministic review rules implemented; QE and selective model verification pending |
| M7 | Bubble-aware Chinese layout | Safe-polygon fitting and overflow review implemented; visual acceptance pending |
| M8 | Visual editor, deterministic rendering, review, export | Editing panel, three-image preview and atomic PNG export implemented; direct canvas manipulation, pause/resume and full GUI acceptance pending |

The project must continue to enforce:

- Existing Clean pages replace inpainting in the primary workflow.
- OCR, translation, validation, layout, and rendering stay independent and replaceable.
- AI never writes pixels directly; model output is structured and schema-validated.
- Every text region receives a permanent ID.
- All expensive intermediate state is persisted and cached.
- OCR, translation, and inferred character data are never trusted automatically.
- One region or page failure never fails the full volume.
- Quality mode uses selective escalation, not two-model processing of every segment.
- Third-party source, models, fonts, and datasets require an explicit license audit.
- Each milestone needs unit, integration, synthetic/real-sample tests, recorded results, and a
  user review before advancing.

The user authorised local project completion and real-page testing on 2026-09-27. The M3–M8 work
is a development candidate and its remaining acceptance limits are recorded in
[`M3-M8-local-preview.md`](milestones/M3-M8-local-preview.md). M2 remains the last published release.
