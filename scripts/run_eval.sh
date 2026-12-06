#!/usr/bin/env bash
# Full evaluation: regression gate against stored baselines, then the retrieval + behaviour test suites.
set -euo pipefail
cd "$(dirname "$0")/.."
python scripts/eval_gate.py
python -m pytest eval/retrieval eval/behaviour -q -p no:cacheprovider
echo "evaluation passed"
