#!/bin/bash
# Builds the public browser version into build/site (~/src/utils/site_app).
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
(
    cd app
    flutter pub get
    flutter build web --release --csp --no-web-resources-cdn --no-source-maps --no-wasm-dry-run \
        --base-href "${SITE_BASE:-/apps/app-store/}" --dart-define=SITE_APP=true \
        -o ../build/site
)
# The list and the icons, from the releases of public repos.
python3 scripts/site_releases.py build/site
# --no-source-maps still ships flutter.js.map, and the publisher refuses maps.
find build/site -name '*.map' -delete
