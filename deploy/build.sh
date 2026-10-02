#!/bin/bash
# site/ 를 빌드한다. 사용: bash deploy/build.sh [레포 경로]
set -euo pipefail
ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$ROOT/mockup-data"
mkdir -p ../site
python3 build_mockup.py ../site/index.html app
python3 build_mockup.py ../site/story.html site_template.html
