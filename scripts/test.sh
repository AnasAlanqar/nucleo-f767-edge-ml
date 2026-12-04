#!/usr/bin/env bash
# Run all host-side tests (no board needed).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider host/tests
