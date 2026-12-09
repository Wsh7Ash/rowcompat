#!/usr/bin/env bash
# Run the bundled example and fail if the proposal is not certified.
#
# Uses `python` when it is on PATH and falls back to `python3`; set PYTHON to
# choose an interpreter explicitly.
set -euo pipefail

cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
  if command -v python >/dev/null 2>&1; then
    PYTHON=python
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON=python3
  else
    echo "demo: no python interpreter found; set PYTHON=/path/to/python" >&2
    exit 2
  fi
fi

echo "== compile =="
"$PYTHON" -m compileall -q rowcompat tests

echo "== tests =="
"$PYTHON" -m unittest discover -s tests

echo "== demo =="
"$PYTHON" -m rowcompat demo
