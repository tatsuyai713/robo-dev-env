#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 dev-env/scripts/pdf/build.py
python3 dev-env/scripts/pack-guides.py
python3 dev-env/scripts/pdf/check.py
test -s docs/Bundle/robot-development-pdfs.zip
test -s docs/Bundle/robot-development.pdf
