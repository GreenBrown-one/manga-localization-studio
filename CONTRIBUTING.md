# Contributing

The current public scope is M0 + M1 + M2. Changes may improve persistence, pairing, registration,
text detection, OCR review, Adapter ergonomics, packaging, tests, or documentation without
beginning M3 panel/bubble/reading-order work.

1. Create a Python 3.11-3.13 virtual environment.
2. Install `python -m pip install -e ".[dev]"`.
3. Run `ruff check src tests scripts benchmarks` and `pytest`.
4. Add deterministic synthetic tests for image changes; never commit copyrighted manga pages.
5. Update the acceptance report when changing a measured milestone behavior.

Detector/OCR contributions must implement `adapters/contracts.py`, register lazily in the central
registry, return provider-neutral results, preserve per-region failure isolation, and include
cache/ID regression tests. Do not add provider-specific fields to the project schema.

Third-party source, models, fonts, and datasets require an explicit entry in
`THIRD_PARTY_LICENSES.md` before integration.
