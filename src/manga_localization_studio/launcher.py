"""Absolute-import entry point used by the frozen Windows application."""

from manga_localization_studio.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
