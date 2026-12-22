#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
CONFIG_PATH="${1:-config.local.json}"
if [[ ! -f ".venv/bin/python" ]]; then
  echo "Missing .venv. Run scripts/setup.sh first." >&2
  exit 2
fi
if [[ ! -f "$CONFIG_PATH" ]]; then
  echo "Missing $CONFIG_PATH. Copy config.example.json or provision a device first." >&2
  exit 2
fi
exec ./.venv/bin/python -m focusmate.bridge --config "$CONFIG_PATH"
