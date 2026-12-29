"""The stick's network service (nw_link) against a fake NexWipe server. Run from eraser/: python3 -m unittest tests.test_link"""
import base64
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
sys.path.insert(0, os.path.dirname(__file__))
import fake_laptop  # noqa: E402
from nw_link import identity, network, setup_file  # noqa: E402
from nw_link.client import Link, load_servers  # noqa: E402
from nw_link.__main__ import serve  # noqa: E402

KEY = "nwesk_" + "a" * 64
USB = {"usb_serial": "USB-1", "size_bytes": 16_000_000_000, "present": True}
LAPTOP = {"manufacturer": "Dell Inc.", "model": "Inspiron 3585", "serial": "TESTSN1"}
SERVER_TIME = "2026-12-23T10:00:00.000Z"
SERVER_EPOCH = 1798020000


def permit(pid, expires=1800604800):
    claims = base64.urlsafe_b64encode(json.dumps({"permit_id": pid, "expires_at": expires, "org_name": "Permit Org"}).encode())
    return f"nwp1.k1.{claims.decode().rstrip('=')}.c2ln"


class FakeNexWipe:
    """Answers health, enroll and checkin; `answer[path]` replaces an answer with (status, bytes or dict)."""

    def __init__(self):
        self.calls, self.answer, self.status, self.permit, self.enrolled, self.health = [], {}, "waiting", None, 0, 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self):
                path = self.path.rsplit("/v1/", 1)[-1]
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"null")
                if path == "health":
                    outer.health += 1
                else:
                    outer.calls.append((path, body, dict(self.headers)))
                status, out = outer.answer.get(path) or outer.default(path)
                raw = out if isinstance(out, bytes) else json.dumps(out).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("location", "/login")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _reply

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def default(self, path):
        if path == "health":
            return 200, {"ok": True, "server_time": SERVER_TIME}
        if path == "eraser/enroll":
            self.enrolled += 1
            return 201, {"station_id": "s", "credential": "nwest_" + f"{self.enrolled:064x}", "status": "waiting"}
        out = {"status": self.status, "server_time": SERVER_TIME, "signing_ready": True, "next_checkin_seconds": 30}
        return 200, {**out, "permit": self.permit} if self.permit else out

    def bodies(self, path):
        return [b for p, b, _ in self.calls if p == path]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class FakeNet:
    def __init__(self):
        self.now, self.joined, self.ok = {"kind": "ethernet", "name": "cable"}, [], True

    def current(self):
        return self.now

    def join(self, ssid, password):
        self.joined.append((ssid, password))
        if self.ok:
            self.now = {"kind": "wifi", "name": ssid}
        return {"ok": self.ok, "message": ""}

    def scan(self):
        return [{"ssid": "Bench", "signal": 80, "secure": True, "enterprise": False}]


class LinkCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir="/tmp")  # short path: a socket address has a length limit
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.srv = FakeNexWipe()
        self.addCleanup(self.srv.close)
        self.net, self.usb = FakeNet(), dict(USB)
        self.setup()

    def path(self, *p):
        return os.path.join(self.dir, *p)

    def setup(self, name="nexwipe-eraser-setup.json", **changes):
        os.makedirs(self.path("stick"), exist_ok=True)
        with open(self.path("stick", name), "w") as f:
            json.dump({"type": "nexwipe-eraser-setup/1", "company": "Test Warehouse", "stick_key": KEY, **changes}, f)

    def link(self, servers=None):
        return Link(self.path("state"), self.path("stick"), servers or [self.srv.url], self.net, lambda: dict(self.usb),
                    "0.1.0", self.path("run"))

    def state(self, name):
        try:
            with open(self.path("state", name)) as f:
                return f.read()
        except FileNotFoundError:
            return None

    def approved(self, pid="11111111-1111-4111-8111-111111111111"):
        self.srv.status, self.srv.permit = "approved", permit(pid)
        link = self.link()
        link.step()
        self.srv.permit = None
        return link


class RegisterTest(LinkCase):
    def test_registers_once_and_keeps_its_identity(self):
        a = self.link()
        self.assertEqual(a.step(), 30)
        st = a.status()
        self.assertEqual((st["state"], st["org_name"], st["permit_expires_at"]), ("waiting", "Test Warehouse", None))
        sent = self.srv.bodies("eraser/enroll")[0]
        self.assertEqual({k: v for k, v in sent.items() if k != "stick_id"},
                         {"stick_key": KEY, "usb_serial": "USB-1", "usb_size_bytes": 16_000_000_000, "version": "0.1.0"})
        self.assertRegex(sent["stick_id"], r"^[0-9a-f]{32}$")
        self.assertEqual(st["code"], sent["stick_id"][:6].upper())
        b = self.link()   # the laptop was restarted
        b.step()
        self.assertEqual(self.srv.enrolled, 1)
        self.assertEqual(b.status()["code"], st["code"])
        self.assertNotIn(KEY, "".join(self.state(n) or "" for n in ("identity.json", "credential")))

    def test_copied_stick_becomes_a_new_waiting_stick(self):
        for change in ({"usb_serial": "USB-2"}, {"size_bytes": 1}):
            with self.subTest(change=change):
                self.usb = dict(USB)
                first = self.approved().status()["code"]
                self.assertIsNotNone(self.state("permit"))
                self.srv.status, before = "waiting", self.srv.enrolled
                self.usb.update(change)
                copy = self.link()
                copy.step()
                self.assertNotEqual(copy.status()["code"], first)
                self.assertIsNone(self.state("permit"))
                self.assertEqual(self.srv.enrolled, before + 1)

    def test_a_copy_drops_the_permit_even_without_internet(self):
        self.approved()
        self.usb["usb_serial"] = "USB-2"
        self.srv.answer["health"] = (500, b"")
        self.link().step()
        self.assertIsNone(self.state("permit"))
        self.assertIsNone(self.state("credential"))

    def test_setup_file_of_another_company_registers_again(self):
        self.approved()
        self.setup(stick_key="nwesk_" + "b" * 64)
        self.srv.status = "waiting"
        self.link().step()
        self.assertEqual(self.srv.enrolled, 2)
        self.assertIsNone(self.state("permit"))
        self.assertEqual(self.srv.bodies("eraser/enroll")[0]["stick_id"], self.srv.bodies("eraser/enroll")[1]["stick_id"])

    def test_new_setup_file_keeps_the_permit_until_nexwipe_accepts_it(self):
        """A new Wi-Fi password also means a new setup file; offline that must not stop an approved stick."""
        self.approved()
        kept = [self.state(n) for n in ("credential", "permit")]
        self.setup(stick_key="nwesk_" + "b" * 64)
        self.srv.answer["health"] = (500, b"")
        self.link().step()
        self.assertEqual([self.state(n) for n in ("credential", "permit")], kept)
        self.srv.answer = {"eraser/enroll": (401, {"error": {"code": "setup_cancelled", "message": "Cancelled"}})}
        link = self.link()
        for _ in range(3):
            link.step()
        self.assertEqual(link.status()["state"], "approved")   # the old approval still counts
        self.assertEqual([self.state(n) for n in ("credential", "permit")], kept)
        self.assertEqual(len(self.srv.bodies("eraser/enroll")), 2)   # the refused key is not tried again and again
        self.srv.answer, self.srv.status = {}, "waiting"
        link = self.link()
        link.step()
        self.assertEqual((link.status()["state"], self.state("permit")), ("waiting", None))

    def test_one_failed_read_does_not_lose_the_approval(self):
        link = self.approved()
        kept = [self.state(n) for n in ("identity.json", "credential", "permit")]
        for name in ("identity.json", "credential"):
            with self.subTest(name=name):
                os.rename(self.path("state", name), self.path("kept"))
                os.mkdir(self.path("state", name))   # reading it now fails with an I/O error, not "missing"
                link.step()
                self.assertEqual(link.status()["state"], "stick_problem")
                os.rmdir(self.path("state", name))
                os.rename(self.path("kept"), self.path("state", name))
        link.step()
        self.assertEqual(link.status()["state"], "approved")
        self.assertEqual([self.state(n) for n in ("identity.json", "credential", "permit")], kept)

    def test_works_on_without_the_setup_file_once_registered(self):
        self.approved()
        os.remove(self.path("stick", "nexwipe-eraser-setup.json"))
        link = self.link()
        link.step()
        self.assertEqual(link.status()["state"], "approved")

    def test_no_setup_and_bad_setup(self):
        os.remove(self.path("stick", "nexwipe-eraser-setup.json"))
        link = self.link()
        link.step()
        self.assertEqual(link.status()["state"], "no_setup")
        self.setup(stick_key="nope")
        link.step()
        self.assertEqual(link.status()["state"], "bad_setup")
        self.assertEqual(self.srv.calls, [])
        self.setup()   # the right file is copied on while the laptop runs
        link.step()
        self.assertEqual(link.status()["state"], "waiting")

    def test_wrong_key_is_not_tried_again_and_again(self):
        """20 wrong keys in 10 minutes make the server refuse the whole site."""
        for code in ("unauthorized", "setup_cancelled"):
            with self.subTest(code=code):
                self.srv.calls.clear()
                self.srv.answer["eraser/enroll"] = (401, {"error": {"code": code, "message": "Ask for a new one"}})
                link = self.link()
                for _ in range(5):
                    link.step()
                self.assertEqual(len(self.srv.bodies("eraser/enroll")), 1)
                self.assertEqual((link.status()["state"], link.status()["message"]), ("bad_setup", "Ask for a new one"))

    def test_registration_refusals(self):
        for http, code, state in ((403, "blocked", "blocked"), (403, "not_enabled", "not_enabled"), (429, "rate_limited", "bad_setup")):
            with self.subTest(code=code):
                self.srv.answer["eraser/enroll"] = (http, {"error": {"code": code, "message": "m"}})
                link = self.link()
                self.assertGreaterEqual(link.step(), 60)
                self.assertEqual(link.status()["state"], state)

    def test_stick_without_serial_waits_with_its_own_message(self):
        self.usb["usb_serial"] = None
        link = self.link()
        link.step()
        self.assertEqual(link.status()["state"], "no_usb_serial")

    def test_nothing_is_written_when_the_stick_is_not_there(self):
        self.usb = {"usb_serial": None, "size_bytes": 0, "present": False}
        link = self.link()
        link.step()
        self.assertEqual(link.status()["state"], "stick_problem")
        self.assertEqual(self.srv.calls, [])
        self.assertIsNone(self.state("identity.json"))

    def test_unwritable_stick_never_registers(self):
        with open(self.path("state"), "w"):
            pass   # a file where the folder should be: every write fails, also for root
        link = self.link()
        link.step()
        self.assertEqual(link.status()["state"], "stick_problem")
        self.assertEqual(self.srv.calls, [])

    def test_damaged_identity_starts_fresh(self):
        self.approved()
        with open(self.path("state", "identity.json"), "w") as f:
            f.write("{")
        self.srv.status = "waiting"
        self.link().step()
        self.assertEqual(self.srv.enrolled, 2)
        self.assertIsNone(self.state("permit"))


class PermitTest(LinkCase):
    def test_permit_is_saved_and_reported(self):
        link = self.approved("22222222-2222-4222-8222-222222222222")
        self.assertEqual(self.state("permit"), permit("22222222-2222-4222-8222-222222222222"))
        self.assertIsNone(self.srv.bodies("eraser/checkin")[0]["permit_id"])
        st = link.status()
        self.assertEqual((st["state"], st["org_name"], st["permit_expires_at"]), ("approved", "Permit Org", 1800604800))
        self.link().step()
        self.assertEqual(self.srv.bodies("eraser/checkin")[-1]["permit_id"], "22222222-2222-4222-8222-222222222222")

    def test_damaged_permit_on_the_stick_counts_as_none(self):
        self.approved()
        for text in ("x", "nwp1.k.%%%.c", "nwp1.k." + base64.urlsafe_b64encode(b"[1]").decode().rstrip("=") + ".c"):
            with self.subTest(text=text):
                with open(self.path("state", "permit"), "w") as f:
                    f.write(text)
                self.link().step()
                self.assertIsNone(self.srv.bodies("eraser/checkin")[-1]["permit_id"])

    def test_blocked_or_waiting_deletes_the_permit(self):
        for status in ("blocked", "waiting"):
            with self.subTest(status=status):
                link = self.approved()
                self.srv.status = status
                link.step()
                self.assertIsNone(self.state("permit"))
                self.assertEqual((link.status()["state"], link.status()["permit_expires_at"]), (status, None))

    def test_company_off_keeps_the_permit(self):
        link = self.approved()
        self.srv.status = "not_enabled"
        link.step()
        self.assertIsNotNone(self.state("permit"))
        self.assertEqual(link.status()["state"], "not_enabled")

    def test_bad_answers_change_nothing(self):
        link = self.approved()
        before = [self.state(n) for n in ("identity.json", "credential", "permit")]
        html = b"<html>Sign in to Guest Wi-Fi</html>"
        for path in ("health", "eraser/checkin"):
            for answer in ((200, html), (401, html), (500, html), (500, {"error": {"code": "internal", "message": "x"}}),
                           (302, b""), (200, b"[]"), (200, {"status": "surprise"}), (200, b"\xff\xfe")):
                with self.subTest(path=path, answer=answer):
                    self.srv.answer = {path: answer}
                    link.step()
                    st = link.status()
                    self.assertEqual((st["state"], st["permit_expires_at"]), ("no_internet", 1800604800))
                    self.assertTrue(st["message"])
                    self.assertEqual([self.state(n) for n in ("identity.json", "credential", "permit")], before)
        self.srv.answer = {}
        link.step()
        self.assertEqual(link.status()["state"], "approved")

    def test_no_server_reachable(self):
        self.approved()
        link = self.link(["http://127.0.0.1:1", "http://nexwipe.invalid"])
        link.step()
        self.assertEqual(link.status()["state"], "no_internet")
        self.assertIsNotNone(self.state("permit"))

    def test_next_server_is_tried(self):
        link = self.link(["http://127.0.0.1:1", self.srv.url])
        link.step()
        self.assertEqual(link.status()["state"], "waiting")

    def test_expired_credential_registers_again(self):
        link = self.approved()
        self.srv.answer["eraser/checkin"] = (401, {"error": {"code": "unauthorized", "message": "Stick credential is invalid or has expired"}})
        self.assertGreater(link.step(), 0)   # never a tight loop
        self.srv.answer, self.srv.status = {}, "waiting"
        link.step()
        self.assertEqual((self.srv.enrolled, link.status()["state"], self.state("permit")), (2, "waiting", None))

    def test_refused_timestamp_keeps_the_credential(self):
        link = self.approved()
        self.srv.answer["eraser/checkin"] = (401, {"error": {"code": "unauthorized", "message": "Request timestamp is outside the allowed 5-minute window"}})
        link.step()
        self.assertIsNotNone(self.state("credential"))

    def test_unplugged_stick_still_reports_but_writes_nothing(self):
        link = self.approved()
        before = self.state("permit")
        self.usb["present"] = False
        self.srv.permit = permit("33333333-3333-4333-8333-333333333333")
        link.erasing(True, LAPTOP)
        link.step()
        self.assertTrue(self.srv.bodies("eraser/checkin")[-1]["erasing"])
        self.assertEqual((link.status()["state"], self.state("permit")), ("stick_problem", before))


class TimeTest(LinkCase):
    def test_requests_use_server_time_when_the_laptop_clock_is_wrong(self):
        link = self.link()
        link.api.laptop_time = lambda: 0.0
        link.step()
        _, _, headers = self.srv.calls[-1]
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertTrue(headers["x-nd-timestamp"].startswith("2026-12-23T10:00:0"), headers["x-nd-timestamp"])
        nonces = {dict((k.lower(), v) for k, v in h.items()).get("x-nd-nonce") for p, _, h in self.srv.calls if p.endswith("checkin")}
        link.step()
        nonces |= {dict((k.lower(), v) for k, v in self.srv.calls[-1][2].items())["x-nd-nonce"]}
        self.assertEqual(len(nonces), 2)

    def test_last_server_time_is_kept_and_never_goes_back(self):
        self.link().step()
        self.assertEqual(int(self.state("server_time")), SERVER_EPOCH)
        self.srv.answer["health"] = (200, {"ok": True, "server_time": "2026-12-20T10:00:00Z"})
        self.link().step()
        self.assertEqual(int(self.state("server_time")), SERVER_EPOCH)


class ErasingTest(LinkCase):
    def sent(self):
        return [(b["erasing"], b["laptop"]) for b in self.srv.bodies("eraser/checkin")]

    def test_short_wipe_still_reports_start_and_end(self):
        link = self.approved()
        self.srv.calls.clear()
        link.erasing(True, LAPTOP)
        link.erasing(True, LAPTOP)   # said twice: one notice
        link.erasing(False, None)
        self.assertEqual(link.step(), 0)
        link.step()
        link.step()
        self.assertEqual(self.sent(), [(True, LAPTOP), (False, None), (False, None)])

    def test_notice_is_kept_until_the_network_is_back(self):
        link = self.approved()
        self.srv.calls.clear()
        self.srv.answer["health"] = (500, b"")
        link.erasing(True, LAPTOP)
        self.assertLessEqual(link.step(), 15)
        self.srv.answer = {}
        link.step()
        self.assertEqual(self.sent(), [(True, LAPTOP)])

    def test_restarted_service_does_not_report_a_running_wipe_as_finished(self):
        self.approved().erasing(True, LAPTOP)
        self.srv.calls.clear()
        self.link().step()
        self.assertEqual(self.sent(), [(True, LAPTOP)])

    def test_loop_sends_at_once_and_never_blocks_the_caller(self):
        link = self.approved()
        self.srv.calls.clear()
        t = threading.Thread(target=link.run, daemon=True)
        t.start()
        time.sleep(0.2)
        start = time.monotonic()
        link.erasing(True, LAPTOP)
        self.assertLess(time.monotonic() - start, 0.1)
        for _ in range(100):
            if (True, LAPTOP) in self.sent():
                break
            time.sleep(0.02)
        self.assertIn((True, LAPTOP), self.sent())
        link.stop()
        t.join(2)
        self.assertFalse(t.is_alive())


class WifiTest(LinkCase):
    def test_joins_the_setup_wifi_only_without_a_network(self):
        self.setup(wifi={"ssid": " -Bench \"5\" ", "password": "p:a\\ss;wörd"})
        self.link().step()
        self.assertEqual(self.net.joined, [])
        self.net.now = None
        self.srv.answer["health"] = (500, b"")
        link = self.link()
        self.assertEqual(link.step(), 0)
        self.assertEqual(self.net.joined, [(" -Bench \"5\" ", "p:a\\ss;wörd")])
        self.net.now = None
        link.step()
        self.assertEqual(len(self.net.joined), 1)   # not in a tight loop
        self.assertEqual(link.status()["state"], "no_internet")

    def nm(self, answers=None):
        calls = []

        def run(argv, timeout):
            calls.append(argv)
            return (answers or {}).get(argv[-1] if argv[1] != "-t" else argv[3], (0, ""))
        return network.Network(self.path("nm"), run=run), calls

    def test_name_and_password_never_reach_a_command_line(self):
        os.mkdir(self.path("nm"))
        for ssid, pw in (("--help", "-password1"), ("ifname", "with space"), (" \"q\" ☕", "a\\sb;c#d=e[f]"), ("open", "")):
            with self.subTest(ssid=ssid):
                nm, calls = self.nm()
                self.assertTrue(nm.join(ssid, pw)["ok"])
                self.assertTrue(calls)
                for argv in calls:
                    self.assertFalse({ssid, pw} & set(argv) - {""}, argv)
                path = self.path("nm", "nexwipe-wifi.nmconnection")
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
                with open(path) as f:
                    text = f.read()
                self.assertIn("ssid=" + "".join(f"{b};" for b in ssid.encode()) + "\n", text)
                self.assertEqual("[wifi-security]" in text, bool(pw))
                if pw:
                    self.assertIn("psk=" + pw.replace("\\", "\\\\").replace(" ", "\\s") + "\n", text)

    def test_bad_wifi_is_refused_before_anything_runs(self):
        os.mkdir(self.path("nm"))
        for ssid, pw in (("", ""), ("x" * 33, ""), ("ok", "short"), ("ok", "x" * 64), ("ok", "12345678\n[connection]"), ("ok", "\ud800" * 8)):
            with self.subTest(ssid=ssid, pw=pw):
                nm, calls = self.nm()
                self.assertFalse(nm.join(ssid, pw)["ok"])
                self.assertEqual((calls, os.listdir(self.path("nm"))), ([], []))

    def test_failed_join_leaves_no_password_behind(self):
        os.mkdir(self.path("nm"))
        nm, _ = self.nm({"nexwipe-wifi": (4, "Error: Secrets were required")})
        r = nm.join("Bench", "wrong-password")
        self.assertFalse(r["ok"])
        self.assertNotIn("wrong-password", r["message"])
        self.assertEqual(os.listdir(self.path("nm")), [])

    def test_scan_and_current(self):
        nm, _ = self.nm({
            "SSID,SIGNAL,SECURITY": (0, "Bench\\: 5\\\\6:70:WPA2\nBench\\: 5\\\\6:90:WPA2\n:50:WPA2\nCafe:40:\nOffice:60:WPA2 802.1X\n"),
            "TYPE,STATE,CONNECTION": (0, "loopback:connected (externally):lo\nwifi:connected:nexwipe-wifi\nethernet:unavailable:\n")})
        self.assertEqual(nm.scan(), [
            {"ssid": "Bench: 5\\6", "signal": 90, "secure": True, "enterprise": False},
            {"ssid": "Office", "signal": 60, "secure": True, "enterprise": True},
            {"ssid": "Cafe", "signal": 40, "secure": False, "enterprise": False}])
        self.assertEqual(nm.current()["kind"], "wifi")

    def test_machine_without_network_tools(self):
        def run(argv, timeout):
            raise FileNotFoundError(argv[0])
        nm = network.Network(self.path("nm"), run=run)
        self.assertEqual((nm.current(), nm.scan(), nm.join("a", "")["ok"]), (None, [], False))


class SetupFileTest(LinkCase):
    def test_server_and_unknown_fields_are_ignored(self):
        self.setup(server="https://evil.example", servers=["https://evil.example"], wifi={"ssid": "B", "password": ""})
        self.assertEqual(setup_file.load(self.path("stick")),
                         {"stick_key": KEY, "company": "Test Warehouse", "wifi": {"ssid": "B", "password": ""}})

    def test_browser_renamed_download_and_windows_bom(self):
        os.remove(self.path("stick", "nexwipe-eraser-setup.json"))
        self.assertIsNone(setup_file.load(self.path("stick")))
        with open(self.path("stick", "nexwipe-eraser-setup (1).json"), "w", encoding="utf-8-sig") as f:
            json.dump({"type": "nexwipe-eraser-setup/1", "company": "C", "stick_key": KEY}, f)
        self.assertEqual(setup_file.load(self.path("stick"))["company"], "C")
        self.setup("nexwipe-eraser-setup (2).json")
        with self.assertRaisesRegex(ValueError, "more than one"):
            setup_file.load(self.path("stick"))

    def test_two_setup_files_are_never_guessed(self):
        self.setup(name="nexwipe-eraser-setup.json")
        self.setup(name="nexwipe-eraser-setup (1).json", stick_key="nwesk_" + "b" * 64)
        with self.assertRaisesRegex(ValueError, "more than one setup file"):
            setup_file.load(self.path("stick"))

    def test_bad_files(self):
        for change in ({"type": "x"}, {"stick_key": None}, {"stick_key": KEY.upper()}, {"wifi": {"ssid": "x" * 33}},
                       {"wifi": {"ssid": "B", "password": "short"}}, {"wifi": ["B"]}, {"wifi": {"ssid": 5}}):
            with self.subTest(change=change):
                self.setup(**change)
                with self.assertRaises(ValueError):
                    setup_file.load(self.path("stick"))
        for raw in (b"", b"[]", b"\xff\xfe\x00", b"{"):
            with self.subTest(raw=raw), open(self.path("stick", "nexwipe-eraser-setup.json"), "wb") as f:
                f.write(raw)
                f.flush()
                with self.assertRaises(ValueError):
                    setup_file.load(self.path("stick"))


class ServersTest(LinkCase):
    def test_only_https_unless_a_test_image(self):
        for raw, ok in (({"servers": ["https://nexwipe.co"]}, True), ({"servers": ["http://10.0.2.2:1"]}, False),
                        ({"servers": ["http://10.0.2.2:1"], "test": True}, True), ({"servers": []}, False), ({}, False)):
            with self.subTest(raw=raw):
                with open(self.path("servers.json"), "w") as f:
                    json.dump(raw, f)
                if ok:
                    self.assertEqual(load_servers(self.path("servers.json")), raw["servers"])
                else:
                    with self.assertRaises(ValueError):
                        load_servers(self.path("servers.json"))


class UsbIdentityTest(unittest.TestCase):
    USB_DEV = "/sys/devices/pci0000:00/0000:00:14.0/usb2/2-1"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        fake_laptop.build(self.root, boot_mount="/var/lib/nweraser")

    def test_serial_and_size_of_the_stick_it_runs_from(self):
        fake_laptop.w(self.root, self.USB_DEV + "/serial", " 4C530001234567 \n")
        self.assertEqual(identity.usb_identity(self.root),
                         {"usb_serial": "4C530001234567", "size_bytes": 60063744 * 512, "present": True})

    def test_no_or_unusable_serial(self):
        self.assertIsNone(identity.usb_identity(self.root)["usb_serial"])
        for bad in ("  \n", "a\x01b", "x" * 121):
            with self.subTest(bad=bad):
                fake_laptop.w(self.root, self.USB_DEV + "/serial", bad)
                self.assertIsNone(identity.usb_identity(self.root)["usb_serial"])

    def test_unplugged_or_not_mounted(self):
        os.remove(os.path.join(self.root, "sys/dev/block/8:17"))
        self.assertFalse(identity.usb_identity(self.root)["present"])
        with tempfile.TemporaryDirectory() as other:
            fake_laptop.build(other, boot_mount="/somewhere/else")
            self.assertFalse(identity.usb_identity(other)["present"])


class SocketTest(LinkCase):
    def ask(self, raw):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(5)
            s.connect(self.path("link.sock"))
            s.sendall(raw)
            return json.loads(s.makefile().readline())

    def test_commands(self):
        link = self.approved()
        srv = serve(link, self.path("link.sock"))
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertEqual(os.stat(self.path("link.sock")).st_mode & 0o777, 0o600)
        st = self.ask(b'{"cmd":"status"}\n')
        self.assertEqual(set(st), {"state", "message", "code", "org_name", "network", "permit_expires_at"})
        self.assertEqual(st["state"], "approved")
        self.assertEqual(self.ask(b'{"cmd":"wifi_list"}\n')["networks"][0]["ssid"], "Bench")
        self.assertEqual(self.ask(b'{"cmd":"wifi_join","ssid":" B","password":"12345678"}\n')["ok"], True)
        self.assertEqual(self.net.joined, [(" B", "12345678")])
        self.assertEqual(self.ask(json.dumps({"cmd": "erasing", "on": True, "laptop": LAPTOP}).encode() + b"\n"), {"ok": True})
        link.step()
        self.assertEqual(self.srv.bodies("eraser/checkin")[-1]["laptop"], LAPTOP)
        for bad in (b"\n", b"{\n", b"[]\n", b'{"cmd":"format"}\n', b'{"cmd":"erasing","on":"yes"}\n', b'{"cmd":"wifi_join","ssid":1}\n',
                    b"x" * 8192):   # the longest line it reads
            with self.subTest(bad=bad[:30]):
                self.assertFalse(self.ask(bad)["ok"])


class ServiceFileTest(unittest.TestCase):
    def test_no_drive_access(self):
        path = os.path.join(os.path.dirname(__file__), "../image/rootfs-company/etc/systemd/system/nw-link.service")
        with open(path) as f:
            unit = f.read()
        for line in ("PrivateDevices=yes", "DevicePolicy=closed", "ProtectSystem=strict", "NoNewPrivileges=yes", "CapabilityBoundingSet=",
                     "RuntimeDirectory=nw-link", "RuntimeDirectoryPreserve=restart", "UMask=0077"):
            self.assertIn(line + "\n", unit)
        self.assertEqual([l for l in unit.splitlines() if l.startswith("ReadWritePaths=")],
                         ["ReadWritePaths=-/var/lib/nweraser/link -/run/NetworkManager/system-connections"])


if __name__ == "__main__":
    unittest.main()
