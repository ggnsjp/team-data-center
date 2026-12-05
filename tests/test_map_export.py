"""3D map export (scripts/export_map.py): the vector-tile reader, the DEM decoding, the building filter and the page."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from streamlit.components.lib.local_component_registry import LocalComponentRegistry
from streamlit.components.v1 import component_registry
from streamlit.testing.v1 import AppTest

from dcopt.common import mvt

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("export_map", ROOT / "scripts" / "export_map.py")
assert spec and spec.loader
export_map = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export_map)


# ------------------------------------------------------------------ a tiny vector-tile writer for the tests
def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(f: int, payload: bytes | int) -> bytes:
    if isinstance(payload, int):
        return _varint(f << 3) + _varint(payload)
    return _varint(f << 3 | 2) + _varint(len(payload)) + payload


def _zz(n: int) -> int:
    return (n << 1) ^ (n >> 31)


def _ring(points: list[tuple[int, int]], start: tuple[int, int]) -> tuple[list[int], tuple[int, int]]:
    cmds, (cx, cy) = [], start
    x, y = points[0]
    cmds += [1 | 1 << 3, _zz(x - cx), _zz(y - cy)]
    cx, cy = x, y
    cmds.append(2 | (len(points) - 1) << 3)
    for x, y in points[1:]:
        cmds += [_zz(x - cx), _zz(y - cy)]
        cx, cy = x, y
    cmds.append(7 | 1 << 3)
    return cmds, (cx, cy)


def _tile(layer: str, rings: list[list[tuple[int, int]]], code: int = 3102) -> bytes:
    cmds, cur = [], (0, 0)
    for r in rings:
        c, cur = _ring(r, cur)
        cmds += c
    packed = b"".join(_varint(c) for c in cmds)
    feature = _field(2, _varint(0) + _varint(0)) + _field(3, 3) + _field(4, packed)
    value = _field(5, code)                                  # uint_value
    lay = _field(15, 2) + _field(1, layer.encode()) + _field(2, feature) + _field(3, b"vt_code") + _field(4, value) + _field(5, 4096)
    return _field(3, lay)


# --------------------------------------------------------------------------------------------- tests
def test_vector_tile_reader_keeps_outer_rings_and_their_attributes():
    outer = [(100, 100), (200, 100), (200, 200), (100, 200)]        # clockwise with y down: positive area
    hole = [(120, 120), (120, 180), (180, 180), (180, 120)]         # counter-clockwise: a hole, dropped
    extent, polys = mvt.polygons(_tile("BldA", [outer, hole]), "BldA")
    assert extent == 4096 and len(polys) == 1
    attrs, ring = polys[0]
    assert attrs == {"vt_code": 3102}
    assert ring == outer + [outer[0]]
    assert mvt.polygons(_tile("Other", [outer]), "BldA") == (4096, [])


def test_tile_coordinates_round_trip():
    lon, lat = 141.2948, 43.1797                                     # data center No. 1
    x, y = mvt.lonlat_to_tile(lon, lat, 16)
    lon0, lat0 = mvt.tile_to_lonlat(16, x, y, 0, 0)                  # the tile's north-west corner
    lon1, lat1 = mvt.tile_to_lonlat(16, x, y, 4096, 4096)            # its south-east corner
    assert lon0 <= lon < lon1 and lat1 < lat <= lat0


def _png(rgb: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), rgb).save(buf, "PNG")
    return buf.getvalue()


def test_dem_heights_follow_gsi_encoding_and_fall_back_to_the_10m_dem(monkeypatch):
    # 5.21 m = 521 = (0, 2, 9); the laser DEM tile is missing, so the 10 m DEM answers
    tiles = {"dem_png": _png((0, 2, 9))}
    monkeypatch.setattr(export_map, "get", lambda url: next((v for k, v in tiles.items() if f"/{k}/" in url), None))
    assert export_map.Dem().height(141.30, 43.17) == 5.2
    tiles = {"dem5a_png": _png((128, 0, 0)), "dem_png": _png((255, 255, 156))}   # no data at 5 m; -1.0 m at 10 m
    assert export_map.Dem().height(141.30, 43.17) == -1.0


def test_only_buildings_near_the_network_are_kept():
    plans = {"dcs": [{"lon": 141.30, "lat": 43.17}],
             "plans": {"p": {"pipes": [{"path": [[141.30, 43.17], [141.31, 43.17]]}],
                             "sites": [{"lon": 141.32, "lat": 43.17, "dc": "isrd1"}, {"lon": 141.40, "lat": 43.30, "dc": None}]}}}
    rows = [[3101, 5.0, 141.305, 43.1705],      # beside the pipe
            [3101, 5.0, 141.3205, 43.1702],     # beside a connected site
            [3101, 5.0, 141.40, 43.30],         # at an unconnected candidate: dropped
            [3101, 5.0, 141.30, 43.19]]         # 2.2 km north: dropped
    assert export_map.near_network(plans, rows, 500) == rows[:2]


def test_page_inlines_plans_and_buildings_and_uses_no_google_or_ion():
    template = export_map.TEMPLATE.read_text(encoding="utf-8")
    page = export_map.build_page('{"plans": {}}', {"b": [[3101, 1.0, 1, 2, 3, 4, 5, 6]]}, template)
    assert "__PLANS__" not in page and "__BLD__" not in page
    assert '{"plans": {}}' in page and json.dumps({"b": [[3101, 1.0, 1, 2, 3, 4, 5, 6]]}, separators=(",", ":")) in page
    for host in ("googleapis", "google.com", "api.cesium.com", "ion.cesium"):
        assert host not in template
    with pytest.raises(ValueError):
        export_map.build_page("{}", {}, "no markers here")


def test_names_cannot_close_the_script_tag():
    plans = json.dumps({"name": "evil</script><img src=x onerror=alert(1)><!--"}, ensure_ascii=False)
    page = export_map.build_page(plans, {"b": [], "note": "</SCRIPT>"}, "<script>const D = __PLANS__; const B = __BLD__;</script>")
    body = page[len("<script>"):-len("</script>")]
    assert "<" not in body                                   # nothing inside the script can start a tag
    data = json.loads(body[len("const D = "):body.index("; const B")])
    assert data["name"] == "evil</script><img src=x onerror=alert(1)><!--"   # same value after the browser reads it


def test_a_failed_download_raises_instead_of_looking_like_a_missing_tile(monkeypatch):
    import requests

    class Resp:
        def __init__(self, code):
            self.status_code, self.content = code, b"x"

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(str(self.status_code))

    monkeypatch.setattr(export_map.time, "sleep", lambda s: None)
    monkeypatch.setattr(export_map.requests, "get", lambda *a, **k: Resp(404))
    assert export_map.get("https://example/tile") is None    # GSI has no tile there
    monkeypatch.setattr(export_map.requests, "get", lambda *a, **k: Resp(503))
    with pytest.raises(export_map.DownloadError):
        export_map.get("https://example/tile")


def test_the_app_serves_the_map_as_a_component_from_out_map():
    # a declared component has the app's origin; an inline components.html frame has none and Cesium's workers fail
    comp = (ROOT / "app" / "map3d_component.py").read_text(encoding="utf-8")
    page = (ROOT / "app" / "pages" / "9_3D_Map.py").read_text(encoding="utf-8")
    nav = (ROOT / "app" / "streamlit_app.py").read_text(encoding="utf-8")
    assert "declare_component" in comp and '"out" / "map" / "index.html"' in comp
    assert "components.html" not in page and "map3d(" in page
    assert 'st.Page("pages/9_3D_Map.py"' in nav
    assert "scripts/export_map.py" in (ROOT / "deploy" / "prepare-data.sh").read_text(encoding="utf-8")
    template = export_map.TEMPLATE.read_text(encoding="utf-8")
    assert "streamlit:setFrameHeight" in template and "streamlit:componentReady" in template


@pytest.mark.parametrize("built", [False, True])
def test_the_page_with_and_without_the_map(monkeypatch, tmp_path, built):
    # a fresh clone has no out/map until scripts/export_map.py has run: the page must say so, not stop on
    # Streamlit's check that a component's directory exists
    app = tmp_path / "app"                                    # a copy, so that PAGE points into tmp_path
    (app / "pages").mkdir(parents=True)
    for f in ("map3d_component.py", "pages/9_3D_Map.py"):
        (app / f).write_text((ROOT / "app" / f).read_text(encoding="utf-8"), encoding="utf-8")
    if built:
        (tmp_path / "out" / "map").mkdir(parents=True)
        (tmp_path / "out" / "map" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.syspath_prepend(str(app))
    monkeypatch.delitem(sys.modules, "map3d_component", raising=False)
    registry = LocalComponentRegistry()                       # AppTest's own is a mock that checks nothing
    monkeypatch.setattr(component_registry, "get_instance", lambda: SimpleNamespace(component_registry=registry))
    try:
        at = AppTest.from_file(str(app / "pages" / "9_3D_Map.py"), default_timeout=30).run()
    finally:
        sys.modules.pop("map3d_component", None)              # the copy, not the app's own module
    assert not at.exception
    served = registry.get_component_path("map3d_component.heatx_map_3d")
    if built:
        assert not at.warning and served == str(tmp_path / "out" / "map")
    else:
        assert at.warning and "scripts/export_map.py" in at.code[0].value and served is None
