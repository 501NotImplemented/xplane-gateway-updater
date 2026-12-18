import pytest

from gwup import dsftxt, wedsync

XML = """<?xml version="1.0"?>
<doc><objects>
<object class="WED_Airport" id="1" parent_id="0"><children><child id="2"/><child id="3"/><child id="4"/><child id="9"/></children></object>
<object class="WED_ObjPlacement" id="2" parent_id="1"><children/>
  <point latitude="50.1" longitude="23.1" heading="120.00"/>
  <obj_placement resource="lib/airport/ground/terrain_FX/lawn_tracks/single_6.obj"/></object>
<object class="WED_ObjPlacement" id="3" parent_id="1"><children/>
  <point latitude="50.2" longitude="23.2" heading="0.0"/>
  <obj_placement resource="lib/airport/ground/terrain_FX/lawn_tracks/spot_2.obj"/></object>
<object class="WED_ObjPlacement" id="9" parent_id="1"><children/>
  <point latitude="50.3" longitude="23.3" heading="10.0"/>
  <obj_placement resource="lib/airport/landscape/windsock.obj"/></object>
<object class="WED_PolygonPlacement" id="4" parent_id="1"><children><child id="5"/></children>
  <polygon_placement heading="122.00" resource="lib/airport/ground/terrain_FX/lawn_tracks/area_2.pol"/></object>
<object class="WED_Ring" id="5" parent_id="4"><children><child id="6"/><child id="7"/><child id="8"/></children></object>
<object class="WED_SimpleBezierBoundaryNode" id="6" parent_id="5"><children/>
  <point latitude="50.0" longitude="23.0" split="0" ctrl_latitude_hi="0.001" ctrl_longitude_hi="0.0"/></object>
<object class="WED_SimpleBezierBoundaryNode" id="7" parent_id="5"><children/>
  <point latitude="50.0" longitude="23.01" split="0" ctrl_latitude_hi="0.0" ctrl_longitude_hi="0.0"/></object>
<object class="WED_SimpleBoundaryNode" id="8" parent_id="5"><children/>
  <point latitude="50.01" longitude="23.0"/></object>
<object class="WED_StringPlacement" id="10" parent_id="1"><children><child id="11"/></children>
  <string_placement resource="lib/airport/markings/grass_runway/edge_marker.str"/></object>
<object class="WED_Ring" id="11" parent_id="10"><children><child id="12"/><child id="13"/></children></object>
<object class="WED_SimpleBezierBoundaryNode" id="12" parent_id="11"><children/>
  <point latitude="50.0" longitude="23.0" split="0" ctrl_latitude_hi="0.0" ctrl_longitude_hi="0.0"/></object>
<object class="WED_SimpleBezierBoundaryNode" id="13" parent_id="11"><children/>
  <point latitude="50.1" longitude="23.1" split="0" ctrl_latitude_hi="0.0" ctrl_longitude_hi="0.0"/></object>
</objects></doc>
"""

WORK = """A
800
DSF2TEXT

PROPERTY sim/overlay 1
OBJECT_DEF lib/airport/landscape/windsock.obj
POLYGON_DEF lib/airport/markings/grass_runway/edge_marker.str
OBJECT 0 23.300000000 50.300000000 10.00
BEGIN_POLYGON 0 51 4
BEGIN_WINDING
POLYGON_POINT 23.0 50.0 23.0 50.0
POLYGON_POINT 23.1 50.1 23.1 50.1
END_WINDING
END_POLYGON
"""


@pytest.fixture
def files(tmp_path):
    x, t = tmp_path / "earth.wed.xml", tmp_path / "XTST.txt"
    x.write_text(XML, encoding="utf-8")
    t.write_text(WORK, encoding="utf-8")
    return x, t


def test_read_fx(files):
    fx = wedsync.read_fx(files[0])
    assert [o[0].rsplit("/", 1)[1] for o in fx.objects] == ["single_6.obj", "spot_2.obj"]
    assert fx.other_objects == 1
    (asset, hdg, rings), = fx.polygons
    assert hdg == 122.0 and len(rings[0]) == 3
    assert rings[0][0] == (23.0, 50.0, 23.0, 50.001)      # control = point + ctrl_*_hi
    assert rings[0][2] == (23.0, 50.01, 23.0, 50.01)      # simple node: control = point


def test_sync_keeps_existing_indices(files):
    x, t = files
    assert wedsync.wed_sync(x, t) == (2, 1, 0)
    d = dsftxt.parse(t.read_text(encoding="utf-8"))
    assert d.object_defs[0] == "lib/airport/landscape/windsock.obj"
    assert d.polygon_defs[0].endswith("edge_marker.str")
    assert d.objects[0].asset.endswith("windsock.obj")
    assert {o.asset.rsplit("/", 1)[1] for o in d.objects} == {"windsock.obj", "single_6.obj", "spot_2.obj"}
    pol = [p for p in d.polygons if p.asset.endswith("area_2.pol")][0]
    assert pol.depth == 4 and pol.param == "122"


def test_fractional_heading_is_written_as_integer(files):
    """DSFTool silently drops a polygon whose heading is not a whole number."""
    xml, txt = files[:2]
    xml.write_text(xml.read_text(encoding="utf-8").replace('heading="122.00"', 'heading="84.14"'), encoding="utf-8")
    wedsync.wed_sync(xml, txt)
    d = [l.split() for l in txt.read_text(encoding="utf-8").splitlines() if l.startswith("BEGIN_POLYGON")]
    assert ["84", "4"] in [f[2:] for f in d]


def test_sync_twice_adds_nothing(files):
    x, t = files
    wedsync.wed_sync(x, t)
    once = t.read_text(encoding="utf-8")
    assert wedsync.wed_sync(x, t) == (0, 0, 0)
    assert t.read_text(encoding="utf-8") == once


FX = "lib/airport/ground/terrain_FX/"
LINE = f"""<object class="WED_LinePlacement" id="30" parent_id="1"><children><child id="31"/><child id="32"/></children>
  <line_placement resource="{FX}paths/concrete/dark_5m.lin"/></object>
<object class="WED_SimpleBezierBoundaryNode" id="31" parent_id="30"><children/><point latitude="50.5" longitude="23.5"/></object>
<object class="WED_SimpleBezierBoundaryNode" id="32" parent_id="30"><children/><point latitude="50.6" longitude="23.6"/></object>
</objects>"""


def test_author_terrain_fx_stays_and_only_new_is_added(files):
    """work already has a sign base/path of the author: only WED's own Mow Grass is merged."""
    x, t = files
    x.write_text(XML.replace("</objects>", LINE), encoding="utf-8")
    w = WORK.replace("OBJECT_DEF lib/airport/landscape/windsock.obj\n",
                     f"OBJECT_DEF lib/airport/landscape/windsock.obj\nOBJECT_DEF {FX}lawn_tracks/spot_2.obj\n")
    w = w.replace("edge_marker.str\n", f"edge_marker.str\nPOLYGON_DEF {FX}paths/concrete/dark_5m.lin\n")
    w = w.replace("BEGIN_POLYGON 0", "OBJECT 1 23.200000000 50.200000000 0.00\nBEGIN_POLYGON 0")
    w += "BEGIN_POLYGON 1 0 2\nBEGIN_WINDING\nPOLYGON_POINT 23.5 50.5\nPOLYGON_POINT 23.5 50.5\nPOLYGON_POINT 23.6 50.6\nEND_WINDING\nEND_POLYGON\n"
    t.write_text(w, encoding="utf-8")
    assert wedsync.wed_sync(x, t) == (1, 1, 0)
    d = dsftxt.parse(t.read_text(encoding="utf-8"))
    assert sorted(o.asset.rsplit("/", 1)[1] for o in d.objects) == ["single_6.obj", "spot_2.obj", "windsock.obj"]
    assert sum(p.asset.endswith("dark_5m.lin") for p in d.polygons) == 1


def test_new_terrain_fx_line_refused(files):
    x, t = files
    x.write_text(XML.replace("</objects>", LINE), encoding="utf-8")
    with pytest.raises(ValueError, match="not supported yet"):
        wedsync.wed_sync(x, t)


def test_author_terrain_fx_removed_in_wed_refused(files):
    x, t = files
    w = WORK.replace("OBJECT 0", f"OBJECT_DEF {FX}lawn_tracks/spot_2.obj\nOBJECT 1 23.9 50.9 0.00\nOBJECT 0")
    t.write_text(w, encoding="utf-8")
    with pytest.raises(ValueError, match="missing or moved in WED"):
        wedsync.wed_sync(x, t)
    assert t.read_text(encoding="utf-8") == w


def test_sync_refuses_other_wed_changes(files):
    x, t = files
    t.write_text(WORK.replace("OBJECT 0 23.300000000 50.300000000 10.00\n", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="non-terrain_FX objects"):
        wedsync.wed_sync(x, t)


MOVED = ('<point latitude="50.1" longitude="23.1" split="0"', '<point latitude="50.10001" longitude="23.10002" split="0"')


def test_moved_node_is_carried_over(files, tmp_path):
    x, t = files
    bak = tmp_path / "bak.xml"
    bak.write_text(XML, encoding="utf-8")
    assert XML.count(MOVED[0]) == 1
    x.write_text(XML.replace(*MOVED), encoding="utf-8")
    assert wedsync.wed_sync(x, t, bak) == (2, 1, 1)
    assert "POLYGON_POINT 23.100020000 50.100010000 23.100020000 50.100010000" in t.read_text(encoding="utf-8")


def test_moved_node_without_baseline_refused(files):
    x, t = files
    x.write_text(XML.replace(*MOVED), encoding="utf-8")
    with pytest.raises(ValueError, match="differ between WED and work"):
        wedsync.wed_sync(x, t)
    assert t.read_text(encoding="utf-8") == WORK


@pytest.mark.parametrize("old,new", [
    ('longitude="23.3" heading="10.0"', 'longitude="23.3" heading="55.0"'),      # object turned
    ('longitude="23.3" heading="10.0"', 'longitude="23.4" heading="10.0"'),      # object moved
    ('edge_marker.str', 'edge_line.str'),                                         # asset swapped
])
def test_other_edits_refused(files, tmp_path, old, new):
    x, t = files
    bak = tmp_path / "bak.xml"
    bak.write_text(XML, encoding="utf-8")
    x.write_text(XML.replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be carried over"):
        wedsync.wed_sync(x, t, bak)
    assert t.read_text(encoding="utf-8") == WORK


ORTHO = """<object class="WED_DrapedOrthophoto" id="20" parent_id="1"><children><child id="21"/></children>
  <draped_orthophoto heading="0.0" resource="lib/airport/markings/grass_runway/markings.pol" tex_top="0.3" tex_bottom="0.05" tex_left="0.4" tex_right="0.55"/></object>
<object class="WED_Ring" id="21" parent_id="20"><children><child id="22"/><child id="23"/><child id="24"/></children></object>
<object class="WED_TextureNode" id="22" parent_id="21"><children/><point latitude="50.4" longitude="23.4"/></object>
<object class="WED_TextureNode" id="23" parent_id="21"><children/><point latitude="50.4" longitude="23.41"/></object>
<object class="WED_TextureNode" id="24" parent_id="21"><children/><point latitude="50.41" longitude="23.41"/></object>
</objects>"""


def test_uv_orthophoto_nodes_match_work(files):
    x, t = files
    x.write_text(XML.replace("</objects>", ORTHO), encoding="utf-8")
    w = WORK.replace("POLYGON_DEF lib/airport/markings/grass_runway/edge_marker.str\n",
                     "POLYGON_DEF lib/airport/markings/grass_runway/edge_marker.str\n"
                     "POLYGON_DEF lib/airport/markings/grass_runway/markings.pol\n")
    w += ("BEGIN_POLYGON 1 65535 4\nBEGIN_WINDING\nPOLYGON_POINT 23.4 50.4 0.4 0.05\n"
          "POLYGON_POINT 23.41 50.4 0.55 0.05\nPOLYGON_POINT 23.41 50.41 0.55 0.3\nEND_WINDING\nEND_POLYGON\n")
    t.write_text(w, encoding="utf-8")
    assert wedsync.differences(x, w) == []


def test_doubled_point_of_a_split_bezier_matches_one_wed_node(files):
    x, _ = files
    p = "POLYGON_POINT 23.1 50.1 23.1 50.1\n"
    assert wedsync.differences(x, WORK.replace(p, p + p)) == []
