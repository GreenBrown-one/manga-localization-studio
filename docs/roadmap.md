# Product roadmap and non-negotiable constraints

The [detailed Chinese development plan](development-plan.zh-CN.md) supplied for this project is
the architectural source of truth. This public roadmap summarizes its milestone gates without
claiming unfinished features.

| Milestone | Deliverable | Current state |
|---|---|---|
| M0 | Project scaffold, desktop UI, persistence, previews, errors, Undo/Redo | Implemented in 0.1.0 |
| M1 | Original/Clean pairing, confidence, manual correction, feature registration | Implemented in 0.1.0 |
| M2 | Manga text detection and adapter-based OCR | Implemented in 0.2.0 |
| M3 | Panels, bubbles, and Japanese reading order | Not started |
| M4 | Context capsules and translation memory | Not started |
| M5 | Replaceable translator adapters | Not started |
| M6 | Structural/rule/QE fidelity validation and selective post-editing | Not started |
| M7 | Bubble-aware Chinese layout | Not started |
| M8 | Visual editor, deterministic rendering, review, export | Not started |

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

The current development gate is M2 acceptance. M3 must not begin until that report is reviewed and
the user explicitly authorises the next milestone.
