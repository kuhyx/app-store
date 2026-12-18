#!/bin/bash

# ============================================================================
# Run only the suites whose part of the tree changed vs HEAD (staged,
# unstaged and untracked): shelf/ tests/ scripts/ -> the Python unittests,
# app/ -> flutter test. Quiet: failures plus a one-line summary per suite.
# ============================================================================

set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
mapfile -t CHANGED < <({ git diff --name-only HEAD 2>/dev/null || true; git ls-files --others --exclude-standard; } | sort -u)
if [[ ${#CHANGED[@]} -eq 0 ]]; then echo "no changes vs HEAD: nothing to test"; exit 0; fi

shelf=0 app=0
for f in "${CHANGED[@]}"; do
    case "$f" in
        shelf/* | tests/* | scripts/*) shelf=1 ;;
        app/*) app=1 ;;
    esac
done

rc=0
suite() {
    local name="$1"; shift
    local out
    if out="$("$@" 2>&1)"; then echo "$name: pass"
    else rc=1; tail -n 40 <<<"$out"; echo "$name: FAIL"; fi
}
[[ $shelf -eq 1 ]] && suite "unittest (shelf)" python3 -m unittest discover -s tests -t .
[[ $app -eq 1 ]] && suite "flutter test (app)" bash -c 'cd app && flutter test --reporter=failures-only'
[[ $shelf -eq 0 && $app -eq 0 ]] && echo "no suite maps to the changed files"
exit "$rc"
