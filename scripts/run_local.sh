#!/usr/bin/env bash
# Uruchomienie lokalne: testy + zbieranie danych + podgląd strony.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv 2>/dev/null || true
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt
python -m pytest -q
python -m src.pipeline --region Warsaw --output site/data/offers.json "$@"
echo "Podgląd: http://localhost:8000  (Ctrl+C aby zakończyć)"
python -m http.server 8000 --directory site
