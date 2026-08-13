# Contributing

The current public scope is M0 + M1. Changes should improve project persistence, page pairing,
registration, review ergonomics, packaging, tests, or documentation without beginning M2.

1. Create a Python 3.11-3.13 virtual environment.
2. Install `python -m pip install -e ".[dev]"`.
3. Run `ruff check src tests scripts` and `pytest`.
4. Add deterministic synthetic tests for image changes; never commit copyrighted manga pages.
5. Update the acceptance report when changing a measured milestone behavior.

Third-party source, models, fonts, and datasets require an explicit entry in
`THIRD_PARTY_LICENSES.md` before integration.
