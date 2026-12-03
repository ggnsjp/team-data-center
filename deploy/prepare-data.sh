#!/bin/sh
# Prepare the data the app's pages need, inside the container, into the compose volumes
# (docs/docker.md, "Prepare the data"). The same steps as the quick start in the README. About half an
# hour on a large machine; it downloads map data from OpenStreetMap and the area's 30-minute records
# from Hokkaido Electric Power Network.
#
#   docker compose run --rm --entrypoint sh tools deploy/prepare-data.sh
set -eu
step() { echo; echo "== $*"; "$@"; }
step python scripts/fetch_data.py --area ishikari
step python scripts/export_heat_story.py
step python scripts/export_heat_network_v2.py
step python scripts/export_map.py
step python scripts/export_gx_zone.py
step python scripts/export_proposals.py
step python scripts/export_siting.py
step python -m dcopt.matching.records 2024 2025
step python experiments/weather_years/run.py ambient both --bound
echo
echo "done: the data is in the volumes cache, raw, out and results"
