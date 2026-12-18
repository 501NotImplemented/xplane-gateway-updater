import os

import pytest

from gwup import wed

PROJECT = """<?xml version="1.0"?>
<doc><objects>
<object class="WED_Select" id="2" parent_id="1"><children/><selection>{sel}</selection></object>
<object class="WED_Airport" id="5" parent_id="4"><children><child id="34"/></children>
  <airport icao="XEP000C" scenery_id="{sid}"/></object>
<object class="WED_ObjPlacement" id="34" parent_id="5"><children/>
  <point latitude="{lat}" longitude="22.3" heading="0.0"/></object>
</objects></doc>
"""


def project(sel='<sel id="5"/>', sid="997", lat="49.49", reverse=False):
    text = PROJECT.format(sel=sel, sid=sid, lat=lat)
    if reverse:  # WED may write the same objects in another order
        head, body = text.split("<objects>")
        objs, tail = body.split("</objects>")
        parts = [p for p in objs.split("<object ")[1:]]
        text = head + "<objects>\n" + "".join("<object " + p for p in reversed(parts)) + "</objects>" + tail
    return text


def test_canonical_ignores_selection_order_and_scenery_id():
    a = wed.canonical_project(project())
    assert a == wed.canonical_project(project(sel='<sel id="34"/>', sid="-1", reverse=True))


def test_canonical_sees_real_edits():
    assert wed.canonical_project(project()) != wed.canonical_project(project(lat="49.50"))


@pytest.fixture
def pkg(tmp_path, monkeypatch):
    monkeypatch.setattr(wed, "package_dir", lambda icao: tmp_path)
    return tmp_path


def _write(p, text, t):
    p.write_text(text, encoding="utf-8")
    os.utime(p, ns=(t, t))


def _snap(pkg):
    rpt = pkg / "validation_report.txt"
    return wed._snapshot_if_new_report(rpt, pkg / "earth.wed.xml", pkg / "earth.wed.xml.validated", None)


def test_report_after_save_is_current(pkg):
    _write(pkg / "earth.wed.xml", project(), 1_000)
    _write(pkg / "validation_report.txt", "", 2_000)
    assert wed.report_is_current("X")[0]


def test_save_after_validate_with_selection_only_is_current(pkg):
    _write(pkg / "earth.wed.xml", project(), 1_000)
    _write(pkg / "validation_report.txt", "", 2_000)
    _snap(pkg)
    _write(pkg / "earth.wed.xml", project(sel='<sel id="34"/>', reverse=True), 3_000)
    ok, why = wed.report_is_current("X")
    assert ok and "selection" in why


def test_save_after_validate_with_edit_is_not_current(pkg):
    _write(pkg / "earth.wed.xml", project(), 1_000)
    _write(pkg / "validation_report.txt", "", 2_000)
    _snap(pkg)
    _write(pkg / "earth.wed.xml", project(lat="49.50"), 3_000)
    assert not wed.report_is_current("X")[0]


def test_no_snapshot_when_validated_unsaved_changes(pkg):
    _write(pkg / "validation_report.txt", "", 2_000)
    _write(pkg / "earth.wed.xml", project(), 3_000)  # first save only after Validate
    _snap(pkg)
    assert not (pkg / "earth.wed.xml.validated").exists()
    assert not wed.report_is_current("X")[0]


def test_stale_snapshot_from_older_report_is_ignored(pkg):
    _write(pkg / "earth.wed.xml", project(), 1_000)
    _write(pkg / "validation_report.txt", "", 2_000)
    _snap(pkg)
    _write(pkg / "validation_report.txt", "", 2_500)  # new report not seen by the watcher
    _write(pkg / "earth.wed.xml", project(), 3_000)
    assert not wed.report_is_current("X")[0]


def test_validate_before_first_save_warns_while_wed_is_open(tmp_path, capsys):
    rpt = tmp_path / "validation_report.txt"
    rpt.write_text("")
    wed._snapshot_if_new_report(rpt, tmp_path / "earth.wed.xml", tmp_path / "earth.wed.xml.validated", None)
    assert "VALIDATED BEFORE SAVE" in capsys.readouterr().out


def test_open_for_upload(monkeypatch):
    monkeypatch.setattr(wed.config, "package_name", lambda icao: "GWUP_X_Name")
    for cmds, want in (([], False),
                       (["WED.exe --package=GWUP_X_Name"], True),
                       (["WED.exe --package=GWUP_X_Name --gateway_api_url=http://127.0.0.1:1/"], False),
                       (["WED.exe --package=GWUP_Y"], False)):
        monkeypatch.setattr(wed, "running_cmdlines", lambda c=cmds: c)
        assert wed.open_for_upload("X") is want
