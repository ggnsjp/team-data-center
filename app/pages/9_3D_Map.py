"""3D map: the CesiumJS page from scripts/export_map.py (out/map/index.html) inside the Streamlit app.

The page is built on the host, not here: it needs the model v2 plans and GSI's building outlines
(`uv run python scripts/export_heat_network_v2.py`, then `uv run python scripts/export_map.py`;
in the container, deploy/prepare-data.sh runs both). Imagery, terrain and live weather are fetched by the
visitor's browser from GSI, jsDelivr and Open-Meteo.
"""
from __future__ import annotations

import streamlit as st
from map3d_component import PAGE, map3d

lang = st.session_state.get("app_lang", "日本語")
ja = lang == "日本語"


def pick(a, b):
    return a if ja else b


st.markdown("<style>.block-container{padding-top:1rem;padding-bottom:0}</style>", unsafe_allow_html=True)


if not PAGE.exists():
    st.warning(pick("3D地図のページがありません。先に次を実行してください：",
                    "The 3D map page is missing. Run these first:"))
    st.code("uv run python scripts/export_heat_network_v2.py\nuv run python scripts/export_map.py", language="bash")
    st.caption(pick("コンテナでは deploy/prepare-data.sh が両方を実行します。",
                    "In the container, deploy/prepare-data.sh runs both."))
else:
    st.caption(pick("ドラッグで移動、右ドラッグで傾きと回転、ダブルクリックで拡大。古いノートPCでは地図のパネルの「Lite mode」を使ってください。",
                    "Drag to move, right-drag to tilt and turn, double-click to zoom in. On older laptops, use Lite mode in the map's panel."))
    map3d(key="map3d", stamp=PAGE.stat().st_mtime, default=None)
