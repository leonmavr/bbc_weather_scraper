#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
python -m PyInstaller \
    --noconfirm \
    --clean \
    --onefile \
    --console \
    --name bbc-weather \
    --add-data "city_ids.dat:." \
    scraper.py

cp city_ids.dat dist/city_ids.dat
