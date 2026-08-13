#!/usr/bin/env sh
set -eu

cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
. .venv/bin/activate
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -c requirements-tested.txt -e ".[ocr]"
exec manga-localization-studio "$@"
