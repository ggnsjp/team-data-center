"""The 3D map page (out/map/index.html, from scripts/export_map.py) as a Streamlit component.

Declared here, in an importable module, because declare_component needs a real calling module and the pages
run as __main__. A declared component is served by the app at its own address on the app's origin; an inline
(srcdoc) frame from components.html has no origin, and CesiumJS's web workers cannot load their scripts there,
so the terrain and photos would stay black.

Declared on first use, not on import: Streamlit refuses a component whose directory does not exist, and before
scripts/export_map.py has run the page has to load to say what to run.
"""
from __future__ import annotations

from functools import cache
from pathlib import Path

import streamlit.components.v1 as components

PAGE = Path(__file__).resolve().parents[1] / "out" / "map" / "index.html"


@cache
def _component():
    return components.declare_component("heatx_map_3d", path=str(PAGE.parent))


def map3d(**kwargs):
    return _component()(**kwargs)
