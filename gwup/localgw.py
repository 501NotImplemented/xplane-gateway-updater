"""A local stand-in for the Gateway API so WED imports our updated layout natively.

WED is started with `--gateway_api_url http://127.0.0.1:<port>/apiv1/` and its normal
File > Import from Gateway puts ICAO.dat/ICAO.txt into the airport hierarchy exactly
like a real Gateway import (WED_GatewayImport.cpp). Our version gets a fresh synthetic
scenery ID on every serve (so WED's download cache never returns stale data); after
saving, `wed.patch_scenery_id` replaces it with the real parent ID, so the later real
upload is recorded as a child of the version we started from.

Everything not about our airport is proxied read-only to the real Gateway.
"""
from __future__ import annotations

import base64
import io
import json
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from . import config, gateway

SYNTH_BASE = 900_000_000


def synthetic_id() -> int:
    return SYNTH_BASE + int(time.time()) % 100_000_000


def _zip_blob(icao: str) -> tuple[str, bool]:
    work = config.airport_dir(icao) / "work"
    buf = io.BytesIO()
    has_dsf = (work / f"{icao}.txt").exists()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(work / f"{icao}.dat", f"{icao}.dat")
        if has_dsf:
            z.write(work / f"{icao}.txt", f"{icao}.txt")
    return base64.b64encode(buf.getvalue()).decode(), has_dsf


def _airport_record(icao: str, meta: dict) -> dict:
    """Gateway airport record; synthesised for an airport that is not on the Gateway yet."""
    if not meta.get("new_airport"):
        return gateway.airport(icao)
    from . import newapt
    apt = newapt.gateway_listing(icao)
    if apt is None:
        m = meta["airport"]
        apt = {"icao": icao, "airportName": m.get("airportName", icao), "latitude": m.get("latitude"),
               "longitude": m.get("longitude"), "elevation": m.get("elevation"), "acceptedSceneryCount": 0,
               "approvedSceneryCount": 0, "recommendedSceneryId": None, "status": "Awaiting Scenery",
               "checkedOutBy": None, "checkOutEndDate": None, "scenery": []}
    return apt


class _State:
    icao = ""
    sid = 0
    meta: dict = {}


def _listing(icao: str, state: _State) -> dict:
    """The airport list WED asks for first, with our airport only. Never fetched while WED waits: the
    real list is ~20 MB, WED gave up before it arrived and the import failed (UKLJ, 2026-12-18)."""
    row = None
    try:
        text = (config.get("cache_dir") / "gateway_airports.json").read_text(encoding="utf-8")
        row = next((a for a in json.loads(text)["airports"] if a.get("AirportCode") == icao), None)
    except (OSError, ValueError, KeyError):
        pass                              # no cached list: the metadata is enough
    if row is None:
        m = state.meta.get("airport") or {}
        row = {"AirportCode": icao, "AirportName": m.get("airportName", icao),
               "Latitude": m.get("latitude"), "Longitude": m.get("longitude"),
               "Elevation": m.get("elevation"), "AcceptedSceneryCount": 1,
               "ApprovedSceneryCount": 1, "ExcludeSubmissions": 0,
               "Status": "Scenery Submitted", "SceneryType": 1, "SubmissionCount": 1,
               "attributes": None, "metadata": None, "checkOutEndDate": None,
               "Deprecated": None, "DeprecatedInFavorOf": None, "AirportClass": None}
    return {"airports": [{**row, "RecommendedSceneryId": state.sid, "checkedOutBy": None}]}


def _handler_factory(state: _State):
    sess = requests.Session()
    sess.headers["User-Agent"] = config.USER_AGENT

    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            print("[localgw]", self.command, self.path, flush=True)

        def _send(self, obj, code=200, raw: bytes | None = None, ctype="application/json"):
            body = raw if raw is not None else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):  # never let a test WED instance upload anywhere
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._send({"error": "uploads are disabled on the local gwup gateway"}, 403)

        do_POST = do_PUT

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            rel = path.split("/apiv1/", 1)[-1].strip("/")
            icao = state.icao
            if rel == f"airport/{icao}":
                apt = _airport_record(icao, state.meta)
                sc = state.meta["scenery"]
                now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
                # WED hides versions with neither dateAccepted nor dateApproved (FillVersionsFromJSON).
                apt["scenery"] = [{
                    "sceneryId": state.sid, "parentId": state.meta["parent_scenery_id"],
                    "userId": 0, "userName": "gwup-local", "dateUploaded": now,
                    "dateAccepted": now, "dateApproved": now, "dateDeclined": None,
                    "type": sc.get("type"), "features": sc.get("features"),
                    "artistComments": "gwup local update (not uploaded)", "moderatorComments": None,
                    "Status": "Approved"}] + [s for s in apt.get("scenery", [])]
                apt["recommendedSceneryId"] = state.sid
                apt["checkedOutBy"] = None
                return self._send({"airport": apt})
            if rel == f"scenery/{state.sid}":
                blob, _ = _zip_blob(icao)
                sc = dict(state.meta["scenery"])
                # WED names the imported files after scenery["icao"]; a new airport's meta has no
                # icao/aptName, so fill them in as the real Gateway does.
                sc.setdefault("icao", icao)
                sc.setdefault("aptName", state.meta.get("airport", {}).get("airportName", icao))
                sc.update({"sceneryId": state.sid, "parentId": state.meta["parent_scenery_id"],
                           "masterZipBlob": blob, "userName": "gwup-local"})
                return self._send({"scenery": sc})
            if rel == "airports":
                return self._send(_listing(icao, state))
            # read-only proxy for anything else (metadata csv, releases, ...)
            r = sess.get(f"{config.GATEWAY_API}/{rel}", timeout=180)
            return self._send(None, r.status_code, r.content, r.headers.get("Content-Type", "application/json"))

    return H


def serve(icao: str, port: int = 0) -> tuple[ThreadingHTTPServer, int]:
    st = _State()
    st.icao = icao.upper()
    st.sid = synthetic_id()
    st.meta = gateway.load_meta(st.icao)
    srv = ThreadingHTTPServer(("127.0.0.1", port), _handler_factory(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (config.airport_dir(st.icao) / "localgw.json").write_text(
        json.dumps({"port": srv.server_address[1], "synthetic_scenery_id": st.sid}), encoding="utf-8")
    return srv, srv.server_address[1]
