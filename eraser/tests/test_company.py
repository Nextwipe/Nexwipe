"""Company stick: which drives it may erase, when, and what the screen says. Run from eraser/: python3 -m unittest tests.test_company"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from nw_erase import jobs as J  # noqa: E402
from nw_eraser import company, erasure_report, server, text_view  # noqa: E402
from test_jobs import DRIVE, SECRET, Lab  # noqa: E402
from test_permit import C, FIX, USB  # noqa: E402

CLEAN = {"hpa": {"value": {"current": 9999, "native": 9999, "hpa": False}}, "dco": {"value": {"real_max": 9999, "hidden_sectors": 0}}}
SATA = {**DRIVE, "transport": "sata", "interface": "sata_hdd", **CLEAN, "firmware_support": {"value": {"se": True, "ese": True}}}
NVME = {**DRIVE, "transport": "nvme", "interface": "nvme_ssd", "firmware_support": {"value": {"nf_ude": True}}}
UNREADABLE = {"value": None, "unknown": "timed out"}


class CompanyJobs(Lab):
    def company(self, problem=None, **kw):
        self.asked = []

        def gate():
            self.asked.append(1)
            return problem
        return self.jobs(lab=(), gate=gate, **kw)

    def begin(self, jobs, drive, standard="hmg_is5_lower", **kw):
        return jobs.start(drive, standard, 100, **{"confirm": "ERASE", "serial_seen": "LAB123", **kw})

    def refused(self, drive, contains, problem=None, **kw):
        with self.assertRaises(J.Refused) as e:
            self.begin(self.company(problem), drive, **kw)
        self.assertIn(contains, str(e.exception))
        self.assertEqual(self.content(), SECRET)

    def erased(self, jobs, drive):
        done = self.wait_done(jobs, self.begin(jobs, drive)["id"])
        self.assertEqual(done["result"]["result"], "Erased", done["result"])
        self.assertEqual(self.content(), b"\0" * len(SECRET))

    def test_nvme_with_permit_is_erased(self):
        self.erased(self.company(), NVME)
        self.assertEqual(self.asked, [1])

    def test_clean_sata_is_overwritten(self):
        self.erased(self.company(), SATA)

    def test_every_start_asks_for_the_permit(self):
        self.refused(NVME, "no permit", problem="no permit")
        self.refused(SATA, "no permit", problem="no permit")

    def test_sata_only_overwrite_and_never_with_a_hidden_area(self):
        self.refused(SATA, "overwrite", standard="nist_purge")
        self.refused(SATA, "overwrite", standard="nist_clear")
        self.refused({**SATA, "hpa": {"value": {"current": 5000, "native": 9999, "hpa": True}}}, "hidden area")
        self.refused({**SATA, "dco": {"value": {"real_max": 12000, "hidden_sectors": 2001}}}, "hidden area")
        for part in ("hpa", "dco"):
            self.refused({**SATA, part: UNREADABLE}, "could not be read")
            self.refused({k: v for k, v in SATA.items() if k != part}, "could not be read")

    def test_nvme_with_known_hidden_sections_is_never_erased(self):
        """An overwrite only reaches the visible section, so "Erased" would be false."""
        ns = {"attached": [1], "attached_without_block_device": [], "allocated": [1], "detached": []}
        for change in ({"namespaces": {"value": {**ns, "detached": [2]}}}, {"areas": {"value": {"unallocated_bytes": 1}}},
                       {"namespaces": {"value": {**ns, "attached_without_block_device": [2]}}}):
            for standard in ("hmg_is5_lower", "nist_clear", "nist_purge"):
                with self.subTest(change=change, standard=standard):
                    self.refused({**NVME, **change}, "hidden sections", standard=standard)

    def test_nvme_that_does_not_list_its_sections_says_so_in_the_result(self):
        clean = {"areas": {"value": {"unallocated_bytes": 0}},
                 "namespaces": {"value": {"attached": [1], "attached_without_block_device": [], "allocated": [1], "detached": []}}}
        for change, expected in (({}, True), (clean, False),
                                 ({**clean, "namespaces": {"value": {**clean["namespaces"]["value"], "detached": UNREADABLE}}}, True)):
            with self.subTest(change=change):
                jobs = self.company(unlocker=lambda *a, **k: ["other note"])
                notes = self.wait_done(jobs, self.begin(jobs, {**NVME, **change})["id"])["result"]["notes"]
                self.assertEqual(any("did not say whether it has hidden sections" in n for n in notes), expected, notes)
                self.assertIn("other note", notes)

    def test_other_kinds_of_drive_refused(self):
        for transport, interface in (("usb", "sata_ssd"), ("usb", "other"), ("mmc", "other"), ("scsi", "other"), (None, None)):
            with self.subTest(transport=transport):
                self.refused({**NVME, "transport": transport, "interface": interface}, "internal NVMe and SATA")
        self.refused({**NVME, "serial": None}, "no serial number", serial_seen=None)

    def test_dry_run_needs_no_permit_and_writes_nothing(self):
        jobs = self.company("no permit")
        r = self.begin(jobs, NVME, confirm="", dry_run=True)
        self.assertEqual((r["dry_run"], r["device"]), (True, "/dev/sdz"))
        self.assertEqual((self.content(), self.asked, os.listdir(self.state)), (SECRET, [], []))
        with self.assertRaises(J.Refused):   # it never promises what the real start would refuse
            self.begin(jobs, {**SATA, "hpa": UNREADABLE}, confirm="", dry_run=True)

    def test_permit_ending_during_a_wipe_does_not_stop_it(self):
        problem, go, seen = [None], threading.Event(), []

        def runner(path, standard, **kw):
            go.wait(5)
            seen.append(jobs.gate())
            return {"result": "Erased", "reason": None, "notes": []}
        jobs = self.jobs(lab=(), gate=lambda: problem[0], runner=runner)
        job = self.begin(jobs, NVME)
        self.assertTrue(jobs.busy())
        problem[0] = "The permit has ended."
        go.set()
        self.assertEqual(self.wait_done(jobs, job["id"])["result"]["result"], "Erased")
        self.assertEqual(seen, ["The permit has ended."])
        self.assertFalse(jobs.busy())
        with self.assertRaises(J.Refused):
            self.begin(jobs, NVME)

    def test_lab_stick_ignores_permits(self):
        with self.assertRaises(J.Refused) as e:
            self.begin(self.jobs(lab=("OTHER",)), NVME)
        self.assertIn("list of test drives", str(e.exception))

    def test_options_for_the_screen(self):
        o = self.company("no permit").options([{**NVME, "id": "d1"}, {**SATA, "id": "d2"}, {**SATA, "id": "d3", "hpa": UNREADABLE}])
        self.assertEqual((o["enabled"], o["company"], o["lab_image"], o["lab_serials"]), (True, True, False, []))
        self.assertEqual((o["blocked"]["d1"], o["blocked"]["d2"]), (None, None))
        self.assertIn("could not be read", o["blocked"]["d3"])
        self.assertIsNone(o["available"]["d1"]["nist_purge"])
        self.assertIn("overwrite", o["available"]["d2"]["nist_purge"])
        lab = self.jobs().options([{**SATA, "id": "d2"}])
        self.assertEqual((lab["company"], lab["blocked"], lab["available"]["d2"]["nist_clear"]), (False, {}, None))


def link(state, message="", **kw):
    return {"state": state, "message": message, "code": "A1A1A1", "org_name": "Permit Org", "network": None, "permit_expires_at": None, **kw}


class CompanyStick(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now, self.usb, self.answers, self.said = C["issued_at"] + 60, dict(USB), {"status": link("approved")}, []
        self.put("identity.json", json.dumps({"stick_id": C["stick_id"]}))
        self.put("permit", FIX["token"])

        def ask(cmd, timeout=3, **kw):
            self.said.append((cmd, kw))
            return self.answers.get(cmd)
        self.stick = company.Stick(self.tmp.name, FIX["keys"], lambda: self.usb, ask, now=lambda: self.now)

    def put(self, name, text):
        with open(os.path.join(self.tmp.name, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_gate_reads_permit_and_stick_every_time(self):
        self.assertIsNone(self.stick.gate())
        self.usb["present"] = False
        self.assertIn("not plugged in", self.stick.gate())
        self.usb["present"] = True
        self.put("server_time", str(C["issued_at"] + 5 * 86400))
        self.assertIn("clock is wrong", self.stick.gate())
        self.put("server_time", "junk")
        self.assertIsNone(self.stick.gate())
        self.put("identity.json", "{broken")
        self.assertIn("another USB stick", self.stick.gate())
        self.put("identity.json", json.dumps({"stick_id": C["stick_id"]}))
        os.remove(os.path.join(self.tmp.name, "permit"))
        self.assertIn("no permit", self.stick.gate())

    def test_gate_refuses_when_the_check_itself_breaks(self):
        def broken():
            raise RuntimeError("x")
        self.assertIn("could not be checked", company.Stick(self.tmp.name, FIX["keys"], broken, None).gate())

    def state(self, status=None, drop=False):
        if drop and os.path.exists(os.path.join(self.tmp.name, "permit")):
            os.remove(os.path.join(self.tmp.name, "permit"))
        self.answers["status"] = status
        s = self.stick.status()
        for k in ("state", "tone", "title", "help", "can_erase", "code", "org_name", "network"):
            self.assertIn(k, s)
        for word in ("verified", "certified"):
            self.assertNotIn(word, (s["title"] + s["help"]).lower())
        return s

    def test_ready_and_ends_soon(self):
        s = self.state(link("no_internet", "No network."))   # offline does not matter while the permit is valid
        self.assertEqual((s["state"], s["title"], s["can_erase"]), ("ready", "Ready to erase until 22 Jan 2027", True))
        self.now = C["expires_at"] - 5 * 86400
        s = self.state(link("no_internet"))
        self.assertEqual((s["state"], s["can_erase"], s["tone"]), ("ends_soon", True, "warn"))
        self.assertIn("22 Jan 2027", s["title"])

    def test_permit_problems(self):
        self.now = C["expires_at"] + 1
        self.assertEqual(self.state(link("no_internet"))["state"], "expired")
        self.assertEqual(self.state(link("not_enabled"))["state"], "not_enabled")   # online: "connect once" would mislead
        self.now = C["issued_at"] - 2 * 86400
        self.assertEqual(self.state(link("no_internet"))["state"], "clock")
        self.usb["present"] = False
        self.assertEqual(self.state(link("approved"))["state"], "unplugged")

    def test_every_link_state_has_words_and_none_can_erase(self):
        from nw_link import client
        states = {"no_setup", "bad_setup", "no_internet", "approved", "no_usb_serial", "stick_problem", *client.STATUSES}
        seen = {}
        for name in states:
            s = self.state(link(name, "The reason."), drop=True)
            self.assertEqual((s["state"], s["can_erase"]), (name, False))
            self.assertTrue(s["title"] and s["help"], name)
            seen[name] = s
        self.assertEqual(len({s["title"] for s in seen.values()}), len(states))
        self.assertIn("The reason.", seen["bad_setup"]["help"])
        self.assertIn("A1A1A1", seen["waiting"]["title"])
        self.assertEqual(self.state(None, drop=True)["state"], "starting")
        self.assertFalse(self.state(link("something new"), drop=True)["can_erase"])

    def test_wifi(self):
        self.answers["wifi_list"] = {"ok": True, "networks": [{"ssid": "Bench"}]}
        self.assertEqual(self.stick.wifi(), {"ok": True, "networks": [{"ssid": "Bench"}]})
        self.answers["wifi_join"] = {"ok": False, "message": "Could not join"}
        self.assertEqual(self.stick.join("Bench", "secret123"), {"ok": False, "message": "Could not join"})
        self.assertIn(("wifi_join", {"ssid": "Bench", "password": "secret123"}), self.said)
        self.answers.clear()
        self.assertFalse(self.stick.join("Bench", "")["ok"])
        self.assertEqual(self.stick.wifi()["networks"], [])

    def test_notices_follow_the_wipes_and_are_repeated_until_taken(self):
        busy, laptop = [False], {"manufacturer": "Dell Inc.", "model": "Inspiron 3585", "serial": "S1", "cpu": "x"}
        tell = self.stick.notices(lambda: busy[0], lambda: laptop)
        tell()   # at start-up: not taken yet, so asked again
        tell()
        self.answers["erasing"] = {"ok": True}
        tell()
        tell()
        off = ("erasing", {"on": False, "laptop": None})
        self.assertEqual(self.said, [off, off, off])
        busy[0] = True
        tell()
        tell()
        busy[0] = False
        tell()
        self.assertEqual(self.said[3:], [("erasing", {"on": True, "laptop": {k: laptop[k] for k in ("manufacturer", "model", "serial")}}), off])

    def test_socket_against_the_real_service(self):
        from nw_link.__main__ import serve

        class FakeLink:
            def status(self):
                return link("waiting")
        with tempfile.TemporaryDirectory(dir="/tmp") as d:   # short path: macOS limits socket names
            path = os.path.join(d, "s")
            srv = serve(FakeLink(), path)
            try:
                ask = company.asker(path)
                self.assertEqual(ask("status")["state"], "waiting")
                self.assertEqual(ask("bogus"), {"ok": False, "message": "bad request"})
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertIsNone(company.asker(path + "x")("status"))


class CompanyServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        class Stick:
            joined = []

            def status(self):
                return {"state": "waiting"}

            def wifi(self):
                return {"ok": True, "networks": []}

            def join(self, ssid, password):
                self.joined.append((ssid, password))
                return {"ok": True, "message": ""}
        self.stick = Stick()

    def start(self, stick):
        import test_server
        self.http = test_server.ServerTest()
        jobs = J.Jobs(self.tmp.name, set(), gate=lambda: "no permit")
        srv = server.make_server(self.tmp.name, detect=lambda: {"drives": []}, port=0, jobs=jobs, stick=stick)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.http.base = f"http://127.0.0.1:{srv.server_address[1]}"
        return self.http

    def test_link_and_wifi(self):
        h = self.start(self.stick)
        self.assertEqual(json.loads(h.get("/api/link")[1]), {"state": "waiting"})
        self.assertEqual(h.get("/api/link")[2]["Cache-Control"], "no-store")
        self.assertEqual(json.loads(h.get("/api/wifi")[1])["networks"], [])
        self.assertEqual(h.post("/api/wifi", {"ssid": " a:b", "password": "secret123"}), (200, {"ok": True, "message": ""}))
        self.assertEqual(self.stick.joined, [(" a:b", "secret123")])
        self.assertEqual(h.post("/api/wifi", {"ssid": 5})[0], 400)
        self.assertEqual(h.post("/api/wifi", {"ssid": "a"}, headers={"Content-Type": "application/json"})[0], 403)
        self.assertEqual(h.get("/api/wifi", host="evil.example")[0], 403)
        self.assertEqual(len(self.stick.joined), 1)

    def test_not_there_on_other_sticks(self):
        h = self.start(None)
        self.assertEqual((h.get("/api/link")[0], h.get("/api/wifi")[0], h.post("/api/wifi", {"ssid": "a"})[0]), (404, 404, 404))


class CompanyTexts(unittest.TestCase):
    def test_report_stamp(self):
        with tempfile.TemporaryDirectory() as d:
            s = erasure_report.Session(d, scan=lambda: {}, lab=False, image_release="x-company")
            s.drive_started({"serial": "S", "model": "M", "name": "nvme0n1", "standard": "x"})
            self.assertIn("Company record — not a certificate (unsigned)", s.html())
            self.assertNotIn("TEST REPORT", s.html())

    def test_text_screen(self):
        rep = {"version": "1", "machine": {}, "drives": []}
        t = text_view.render(rep, company={"title": "Waiting for approval — stick A1A1A1", "help": "Ask an admin."})
        self.assertIn("Waiting for approval — stick A1A1A1", t)
        self.assertIn("Ask an admin.", t)
        self.assertNotIn("LAB", t)
        self.assertNotIn("cannot erase", t)


if __name__ == "__main__":
    unittest.main()
