#!/bin/bash
# What the night run on kuhy's PC checks. Every check runs; the red ones are named at the end.
set -euo pipefail
cd "$(dirname "$0")/.."
red=()
run() {
    local name=$1
    shift
    echo "== $name"
    "$@" || red+=("$name")
}

in_app() { (cd app && "$@"); }

# First: without its packages analysis_options.yaml cannot be read, and nearly every file counts as badly formatted.
run packages in_app flutter pub get --enforce-lockfile
run python-tests python3 -m unittest discover -s tests -t .
run format in_app dart format --output=none --set-exit-if-changed lib test
run analyze in_app flutter analyze
run flutter-test in_app flutter test --reporter=compact

if ((${#red[@]})); then
    echo "red: ${red[*]}" >&2
    exit 1
fi
