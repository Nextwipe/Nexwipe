"""
Local web server for the laptop screen: serves the page and GET /api/drives on 127.0.0.1 only.

Files come only from the screen folder, and requests naming any host other than this laptop are refused (stops
look-alike-name tricks). Erasing exists only on lab and company sticks (jobs from nw_erase); otherwise every POST is refused.
POSTs must be JSON with the X-NexWipe header, which a plain web form cannot send; the drive is looked up in the
latest scan by id, never taken as a path from the page.
The scan runs in the background, so a slow or dying drive never freezes the screen.
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from . import report

HOST = "127.0.0.1"


class Scan:
    def __init__(self, detect):
        self.detect = detect
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.state: dict = {"state": "scanning"}
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self.lock:
            if self._thread and self._thread.is_alive():
                return   # a scan is already running
            self.done.clear()
            self.state = {"state": "scanning"}
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _run(self) -> None:
        try:
            rep = self.detect()
            state = {"state": "ready", "report": rep}
            summary = " ".join(f"{d.get('id')}={d.get('model') or '?'}" for d in rep.get("drives", []))
            print(f"nw-eraser drives: {len(rep.get('drives', []))} {summary}".rstrip(), file=sys.stderr, flush=True)
        except Exception as e:  # noqa: BLE001 - the screen shows the reason instead of hanging
            state = {"state": "error", "reason": f"{e.__class__.__name__}: {e}"[:300]}
            print(f"nw-eraser scan error: {state['reason']}", file=sys.stderr, flush=True)
        with self.lock:
            self.state = state
            self.done.set()


def make_server(screen_dir: str, detect=report.detect_all, port: int = 8088, jobs=None, stick=None,
                battery=lambda: report.battery(report.discovery.Sys())) -> ThreadingHTTPServer:
    screen_dir = os.path.realpath(screen_dir)
    scan = Scan(detect)

    class Handler(BaseHTTPRequestHandler):
        server_version = "nw-eraser"
        sys_version = ""

        def log_message(self, *args):  # keep the console quiet; scans log their own summary line
            pass

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, val in (extra or {}).items():
                self.send_header(k, val)
            self.end_headers()
            self.wfile.write(body)

        def _refuse(self, code: int):
            self._send(code, f"{code}\n".encode(), "text/plain")

        def _host_ok(self) -> bool:
            port_ = self.server.server_address[1]
            return (self.headers.get("Host") or "") in (f"127.0.0.1:{port_}", f"localhost:{port_}")

        def do_GET(self):
            if not self._host_ok():
                return self._refuse(403)
            url = urlsplit(self.path)
            if url.path == "/api/erase":
                with scan.lock:
                    drives = (scan.state.get("report") or {}).get("drives", [])
                body = json.dumps(jobs.options(drives) if jobs else {"enabled": False}).encode()
                return self._send(200, body, "application/json", {"Cache-Control": "no-store"})
            if url.path == "/api/battery":  # live: the scan's reading goes stale when the charger is plugged in
                body = json.dumps(battery()).encode()
                return self._send(200, body, "application/json", {"Cache-Control": "no-store"})
            if stick and url.path in ("/api/link", "/api/wifi"):   # company stick: its state, and the Wi-Fi window
                return self._json(200, stick.status() if url.path == "/api/link" else stick.wifi())
            if url.path == "/api/drives":
                if url.query == "rescan=1":
                    scan.start()
                with scan.lock:
                    body = json.dumps(scan.state).encode()
                return self._send(200, body, "application/json", {"Cache-Control": "no-store"})
            if url.path in ("/report", "/api/report"):  # the erasure report (lab stick; set by __main__)
                rep = getattr(self.server, "reporter", None)
                exists = bool(rep and rep.data().get("report_id"))
                if url.path == "/report":
                    if not exists:
                        return self._refuse(404)
                    return self._send(200, rep.html().encode(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
                return self._json(200, {"exists": exists, **(rep.status() if exists else {"saved_to": None, "error": None})})
            rel = unquote(url.path).lstrip("/") or "index.html"
            full = os.path.realpath(os.path.join(screen_dir, rel))
            if not full.startswith(screen_dir + os.sep) or not os.path.isfile(full):
                return self._refuse(404)
            with open(full, "rb") as f:
                body = f.read()
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, body, ctype)

        def _json(self, code: int, obj: dict):
            self._send(code, json.dumps(obj).encode(), "application/json", {"Cache-Control": "no-store"})

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-NexWipe") != "1" \
                    or (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
                return self._refuse(403)
            if not jobs:
                return self._json(403, {"error": "This stick cannot erase."})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                req = json.loads(self.rfile.read(n)) if 0 < n <= 4096 else None
            except (ValueError, RecursionError):
                req = None
            if not isinstance(req, dict):
                return self._json(400, {"error": "Bad request."})
            path = urlsplit(self.path).path
            if stick and path == "/api/wifi":
                if not isinstance(req.get("ssid"), str) or not isinstance(req.get("password", ""), str):
                    return self._json(400, {"error": "Bad request."})
                return self._json(200, stick.join(req["ssid"], req.get("password", "")))
            from nw_erase.jobs import Refused
            try:
                if path == "/api/erase":
                    with scan.lock:
                        rep = scan.state.get("report") or {}
                    drive = next((d for d in rep.get("drives", []) if d.get("id") == req.get("drive")), None)
                    if not drive:
                        raise Refused("Drive not found. Scan again.")
                    if drive.get("serial") and sum(d.get("serial") == drive["serial"] for d in rep["drives"]) > 1:
                        raise Refused("Two drives report the same serial number, so they cannot be told apart.")
                    return self._json(200, jobs.start(drive, req.get("standard"), req.get("verify_pct"),
                                                      req.get("confirm"), bool(req.get("dry_run")),
                                                      serial_seen=req.get("serial"),
                                                      remove_hidden=req.get("remove_hidden", True) is not False))
                parts = path.split("/")  # /api/jobs/<id>/<action>
                if len(parts) == 5 and parts[:3] == ["", "api", "jobs"]:
                    return self._json(200, jobs.act(parts[3], parts[4]))
                return self._refuse(404)
            except Refused as e:
                return self._json(400, {"error": str(e)})

        def _no(self):
            self._refuse(405)

        do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _no

    srv = ThreadingHTTPServer((HOST, port), Handler)
    srv.daemon_threads = True
    srv.scan = scan
    scan.start()
    return srv
