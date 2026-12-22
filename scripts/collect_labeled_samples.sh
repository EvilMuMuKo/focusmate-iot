#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Example: ./scripts/collect_labeled_samples.sh desk_copilot annotations/desk_trial01.jsonl
PROFILE="${1:-desk_copilot}"
OUTPUT="${2:-annotations/${PROFILE}_$(date +%Y%m%d_%H%M%S).jsonl}"
shift 2 2>/dev/null || shift 1 2>/dev/null || true
PYTHONPATH=. ./.venv/bin/python -m focusmate.collection --profile "$PROFILE" --output "$OUTPUT" "$@"
