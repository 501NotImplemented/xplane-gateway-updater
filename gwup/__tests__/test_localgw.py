import json

import pytest

from gwup import config, localgw


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "get", lambda key: tmp_path)
    monkeypatch.setattr(localgw.requests.Session, "get",
                        lambda *a, **k: pytest.fail("the listing must not wait for the network"))
    st = localgw._State()
    st.icao, st.sid = "XTST", 900000001
    st.meta = {"airport": {"airportName": "Test", "latitude": 50.0, "longitude": 25.0, "elevation": 700}}
    return st


def test_listing_without_cached_list_uses_the_metadata(state):
    rows = localgw._listing("XTST", state)["airports"]
    assert [(r["AirportCode"], r["AirportName"], r["RecommendedSceneryId"]) for r in rows] == [
        ("XTST", "Test", 900000001)]


def test_listing_takes_the_row_from_the_cached_list(state, tmp_path):
    (tmp_path / "gateway_airports.json").write_text(json.dumps({"airports": [
        {"AirportCode": "XAAA"}, {"AirportCode": "XTST", "AirportName": "Cached", "checkedOutBy": "x"}]}),
        encoding="utf-8")
    rows = localgw._listing("XTST", state)["airports"]
    assert len(rows) == 1 and rows[0]["AirportName"] == "Cached"
    assert rows[0]["checkedOutBy"] is None and rows[0]["RecommendedSceneryId"] == 900000001
