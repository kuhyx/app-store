#!/bin/bash
# kuhy's app store shelf CLI: release (build + add), add, list, remove, where. See README.md.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHONPATH="$root${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m shelf "$@"
