"""Local web server for the laptop screen. Run from eraser/: python3 -m unittest discover -s tests"""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_eraser import server  # noqa: E402

REPORT = {"drives": [{"id": "d1", "model": "SSD 128GB"}], "machine_warnings": []}


class ServerTest(unittest.TestCase):
    def start(self, detect):
        self.screen = tempfile.TemporaryDirectory()
        with open(os.path.join(self.screen.name, "index.html"), "w") as f:
            f.write("<h1>NexWipe Eraser</h1>")
        self.log = io.StringIO()
        with redirect_stderr(self.log):
            self.srv = server.make_server(self.screen.name, detect=detect, port=0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.screen.cleanup()

    def get(self, path, method="GET", host=None):
        req = urllib.request.Request(self.base + path, method=method)
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), dict(e.headers)

    def test_battery_is_read_live(self):
        reading = {"value": {"charge_pct": 12, "on_mains": True}, "source": "sysfs"}
        real = server.make_server
        server.make_server = lambda *a, **k: real(*a, battery=lambda: reading, **k)
        try:
            self.start(lambda: {"drives": []})
        finally:
            server.make_server = real
        self.assertEqual(json.loads(self.get("/api/battery")[1]), reading)

    def drives(self):
        return json.loads(self.get("/api/drives")[1])

    def wait_ready(self):
        self.assertTrue(self.srv.scan.done.wait(5))

    def test_scanning_state(self):
        gate = threading.Event()
        self.start(lambda: (gate.wait(5), REPORT)[1])
        self.assertEqual(self.drives(), {"state": "scanning"})
        gate.set()
        self.wait_ready()
        self.assertEqual(self.drives(), {"state": "ready", "report": REPORT})

    def test_rescan(self):
        calls = []
        self.start(lambda: (calls.append(1), REPORT)[1])
        self.wait_ready()
        self.assertEqual(json.loads(self.get("/api/drives?rescan=1")[1])["state"], "scanning")
        self.wait_ready()
        self.assertEqual(len(calls), 2)

    def test_detect_error(self):
        def boom():
            raise RuntimeError("disk on fire")
        self.start(boom)
        self.wait_ready()
        self.assertEqual(self.drives(), {"state": "error", "reason": "RuntimeError: disk on fire"})

    def test_logs_drive_summary(self):
        # the virtual laptop test reads this line from the serial console
        self.start(lambda: REPORT)
        self.wait_ready()
        self.assertIn("nw-eraser drives: 1 d1=SSD 128GB", self.log.getvalue())

    def test_serves_index(self):
        self.start(lambda: REPORT)
        status, body, headers = self.get("/")
        self.assertEqual((status, body), (200, "<h1>NexWipe Eraser</h1>"))
        self.assertTrue(headers["Content-Type"].startswith("text/html"))

    def test_path_traversal_404(self):
        self.start(lambda: REPORT)
        for p in ("/../AGENTS.md", "/%2e%2e/AGENTS.md", "/..%2fAGENTS.md", "/missing.js"):
            with self.subTest(p=p):
                self.assertEqual(self.get(p)[0], 404)

    def test_only_get(self):
        self.start(lambda: REPORT)
        for m in ("PUT", "DELETE", "PATCH"):
            with self.subTest(m=m):
                self.assertEqual(self.get("/api/drives", method=m)[0], 405)
        self.assertEqual(self.get("/api/erase", method="POST")[0], 403)  # no X-NexWipe header / JSON body

    def post(self, path, body, headers=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                     headers=headers if headers is not None
                                     else {"Content-Type": "application/json", "X-NexWipe": "1"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, json.loads(raw) if raw.startswith(b"{") else raw.decode()

    def test_production_stick_cannot_erase(self):
        self.start(lambda: REPORT)
        self.wait_ready()
        self.assertEqual(json.loads(self.get("/api/erase")[1]), {"enabled": False})
        self.assertEqual(self.post("/api/erase", {"drive": "d1", "confirm": "ERASE"}),
                         (403, {"error": "This stick cannot erase."}))

    def test_get_report_html(self):
        self.start(lambda: REPORT)

        class Rep:
            def data(self):
                return {"report_id": "abc"}

            def html(self):
                return "<h1>Erasure report</h1>"

            def status(self):
                return {"saved_to": "reports/x_report.html", "error": None}

        self.srv.reporter = Rep()
        code, body, headers = self.get("/report")
        self.assertEqual((code, body), (200, "<h1>Erasure report</h1>"))
        self.assertTrue(headers["Content-Type"].startswith("text/html"))
        self.assertEqual(json.loads(self.get("/api/report")[1]),
                         {"exists": True, "saved_to": "reports/x_report.html", "error": None})

    def test_get_report_404_without_session(self):
        self.start(lambda: REPORT)
        self.assertEqual(self.get("/report")[0], 404)  # production stick: no reporter
        self.assertEqual(json.loads(self.get("/api/report")[1]), {"exists": False, "saved_to": None, "error": None})

    def test_foreign_host_refused(self):
        # a web page elsewhere cannot reach this server through a look-alike name (DNS rebinding)
        self.start(lambda: REPORT)
        self.assertEqual(self.get("/api/drives", host="evil.example:8088")[0], 403)

    def test_binds_loopback(self):
        self.start(lambda: REPORT)
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_api_not_cached(self):
        self.start(lambda: REPORT)
        self.assertEqual(self.get("/api/drives")[2]["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
