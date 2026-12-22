#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
CONFIG_PATH="${1:-config.local.json}"
exec ./.venv/bin/python -m focusmate.bridge --probe --config "$CONFIG_PATH"
