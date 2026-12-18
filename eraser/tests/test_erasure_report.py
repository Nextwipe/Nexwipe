"""Erasure report (part 5): one report per laptop session, kept on the stick. Run from eraser/:
python3 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_eraser import erasure_report as R  # noqa: E402

ISO = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$"


def scan(serial="TESTSN00001", model="Inspiron 3585", drives=None):
    return {"version": "0.1.0-preview", "scanned_at": "2026-12-18T10:00:00Z",
            "machine": {"manufacturer": "Dell Inc.", "model": model, "serial": serial, "bios_version": "2.21.0",
                        "cpu": "AMD Ryzen 3 2200U", "memory_kb": 7000000},
            "machine_warnings": [{"code": "x", "level": "info", "text": "A laptop note"}],
            "drives": drives if drives is not None else [
                {"id": "d1", "name": "nvme0n1", "serial": "TESTSN00002", "model": "SM2263 128GB", "kind": "NVMe SSD",
                 "capacity_bytes": 128035676160, "warnings": [{"code": "w", "level": "info", "text": "Drive note"}],
                 "health": {"value": {"percent_used": 3, "temperature_c": 35}}},
                {"id": "d2", "name": "sda", "serial": "TESTSN00003", "model": "Spare HDD", "kind": "SATA HDD",
                 "capacity_bytes": 500107862016, "warnings": []}]}


def job(serial="TESTSN00002", model="SM2263 128GB", name="nvme0n1"):
    return {"serial": serial, "model": model, "name": name, "standard": "NIST 800-88 Purge", "total_bytes": 128035676160}


def result(ok=True, reason=None):
    return {"result": "Erased" if ok else "Not erased", "reason": reason, "standard": "NIST 800-88 Purge",
            "level": "Purge (vendor-dependent)" if ok else "none", "level_note": "Strength is set by the drive maker.",
            "started_at": "2026-12-18T10:01:00Z", "finished_at": "2026-12-18T10:05:00Z",
            "steps": [{"step": "NVMe format", "seconds": 40.0, "ended_at": "2026-12-18T10:02:00Z"}],
            "notes": ["all 0x00 after the erase"], "next_steps": [] if ok else ["Try again"],
            "verify_pct": 10, "write_error_offsets": [], "read_error_offsets": []}


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scan = scan()

    def session(self, lab=True, **kw):
        return R.Session(self.tmp.name, scan=lambda: self.scan, lab=lab, image_release="0.1.0-preview-lab", **kw)

    def test_one_report_two_drives(self):
        s = self.session()
        s.drive_started(job())
        s.drive_finished(job(), result())
        s.drive_started(job("TESTSN00003", "Spare HDD", "sda"))
        s.drive_finished(job("TESTSN00003", "Spare HDD", "sda"), result(False, "x"))
        d = s.data()
        self.assertEqual([e["result"] for e in d["drives"]], ["Erased", "Not erased"])
        self.assertEqual(d["drives"][1]["reason"], "x")
        self.assertRegex(d["report_id"], r"^[0-9a-f-]{36}$")
        self.assertRegex(d["created_at"], ISO)

    def test_in_progress_then_interrupted(self):
        s = self.session()
        s.drive_started(job())
        self.assertEqual(s.data()["drives"][0]["result"], "In progress — not erased yet")
        again = self.session()  # engine restarted (crash or power cut)
        self.assertEqual(again.data()["report_id"], s.data()["report_id"])
        self.assertEqual(again.data()["drives"][0]["result"], "Interrupted — not erased")

    def test_interrupted_written_to_stick_at_restart(self):
        self.session().drive_started(job())
        self.session()  # engine restarted; the stick then goes to another laptop or is switched off
        folder = os.path.join(self.tmp.name, "reports")
        name = next(f for f in os.listdir(folder) if f.endswith("_report.json"))
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["drives"][0]["result"], "Interrupted — not erased")

    def test_no_serial_laptops_never_share_a_report(self):
        self.scan = scan(serial=None)
        s = self.session()
        s.drive_started(job())
        first = s.data()["report_id"]
        s.drive_started(job("TESTSN00003", "Spare HDD", "sda"))  # same engine run: same laptop
        self.assertEqual(s.data()["report_id"], first)
        again = self.session()  # next start-up: may be another white-box laptop
        again.drive_started(job())
        self.assertNotEqual(again.data()["report_id"], first)

    def test_resume_updates_same_entry(self):
        self.session().drive_started(job())
        again = self.session()
        again.drive_started(job())
        again.drive_finished(job(), result())
        erased = [e for e in again.data()["drives"] if e["serial"] == "TESTSN00002"]
        self.assertEqual([e["result"] for e in erased], ["Erased"])

    def test_other_laptop_new_session(self):
        s = self.session()
        s.drive_started(job())
        first = s.data()["report_id"]
        self.scan = scan(serial="TESTSN00099", model="Latitude 5490")
        again = self.session()
        again.drive_started(job())
        self.assertNotEqual(again.data()["report_id"], first)
        self.assertEqual(again.data()["laptop"]["model"]["value"], "Latitude 5490")

    def test_drives_not_erased_listed(self):
        s = self.session()
        s.drive_started(job())
        s.drive_finished(job(), result())
        other = [e for e in s.data()["drives"] if e["serial"] == "TESTSN00003"]
        self.assertEqual([e["result"] for e in other], ["Not erased in this session"])

    def test_scan_not_ready_keeps_session(self):
        s = self.session()
        s.drive_started(job())
        first = s.data()["report_id"]
        self.scan = {}  # a rescan is running: no laptop data right now
        s.drive_started(job("TESTSN00003", "Spare HDD", "sda"))
        self.assertEqual(s.data()["report_id"], first)
        self.assertEqual(s.data()["laptop"]["serial"]["value"], "TESTSN00001")

    def test_lab_stamp(self):
        s = self.session(lab=True)
        s.drive_started(job())
        self.assertIs(s.data()["lab"], True)
        self.assertIn("TEST REPORT — lab stick, not for customers", s.html())
        n = self.session(lab=False)
        self.assertNotIn("TEST REPORT", n.html())

    def test_html_escapes_hardware_text(self):
        self.scan = scan(drives=[{"id": "d1", "name": "nvme0n1", "serial": "TESTSN00002", "model": '<script>&"x',
                                  "kind": "NVMe SSD", "capacity_bytes": 1, "warnings": []}])
        s = self.session()
        s.drive_started(job(model='<script>&"x'))
        page = s.html()
        self.assertIn("&lt;script&gt;&amp;&quot;x", page)
        self.assertNotIn("<script>", page)

    def test_wording(self):
        s = self.session()
        s.drive_started(job())
        s.drive_finished(job(), result())
        page, data = s.html().lower(), json.dumps(s.data(), ensure_ascii=False).lower()
        for text in (page, data):
            self.assertNotIn("verified", text)
            self.assertNotIn("certified", text)
        self.assertIn("checked by nexwipe eraser", page)
        self.assertIn("signature: planned (milestone 2)", page)
        self.assertIn("uploaded to nexwipe: planned (milestone 2)", page)
        self.assertIn("laptop clock (utc as linux reads it; not checked against the internet)", page)
        self.assertIn("purge (vendor-dependent)", page)

    def test_schema_and_unknowns(self):
        self.scan = scan(serial=None)
        s = self.session()
        s.drive_started(job())
        d = s.data()
        self.assertEqual(d["schema"], "nexwipe-erasure-report/1")
        self.assertIsNone(d["laptop"]["serial"]["value"])
        self.assertTrue(d["laptop"]["serial"]["unknown"])
        self.assertEqual(d["eraser"]["image"], "0.1.0-preview-lab")
        self.assertEqual(d["time_source"], "laptop clock (UTC as Linux reads it; not checked against the internet)")

    def test_page_made_from_data_only(self):
        s = self.session()
        s.drive_started(job())
        s.drive_finished(job(), result())
        self.assertEqual(R.render_html(s.data()), s.html())

    def test_scan_failure_still_reports(self):
        def boom():
            raise RuntimeError("smartctl hung")
        s = R.Session(self.tmp.name, scan=boom, lab=True, image_release="x")
        s.drive_started(job())
        s.drive_finished(job(), result())
        d = s.data()
        self.assertEqual(d["drives"][0]["result"], "Erased")
        self.assertIn("smartctl hung", d["laptop"]["serial"]["unknown"])



class Saving(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")
        self.visible = os.path.join(self.tmp.name, "stick", "reports")
        os.makedirs(self.visible)

    def run_one(self, visible):
        s = R.Session(self.state, scan=lambda: scan(), lab=True, image_release="x", visible_dir=visible,
                      now=lambda: 1797600000.0)  # 2026-12-18 13:20:00 UTC
        s.drive_started(job())
        s.drive_finished(job(), result())
        return s

    def names(self, d):
        return sorted(f for f in os.listdir(d) if f != "session.json")

    def test_save_both(self):
        s = self.run_one(self.visible)
        want = ["20261218_132000_TESTSN00001_report.html", "20261218_132000_TESTSN00001_report.json"]
        self.assertEqual(self.names(self.visible), want)
        self.assertEqual(self.names(os.path.join(self.state, "reports")), want)
        with open(os.path.join(self.visible, want[1]), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["drives"][0]["result"], "Erased")
        self.assertEqual(s.status(), {"saved_to": "reports/" + want[0], "error": None})

    def test_visible_readonly(self):
        os.chmod(self.visible, 0o500)
        self.addCleanup(os.chmod, self.visible, 0o700)
        s = self.run_one(self.visible)
        self.assertEqual(len(self.names(os.path.join(self.state, "reports"))), 2)
        self.assertIsNone(s.status()["saved_to"])
        self.assertTrue(s.status()["error"].startswith("Report could not be saved to the stick:"), s.status())

    def test_visible_missing(self):
        s = self.run_one(os.path.join(self.tmp.name, "no-stick", "reports"))
        self.assertTrue(s.status()["error"].startswith("Report could not be saved to the stick:"))
        self.assertEqual(len(self.names(os.path.join(self.state, "reports"))), 2)

    def test_rewrite_replaces(self):
        s = self.run_one(self.visible)
        s.drive_finished(job(), result(False, "second try failed"))
        self.assertEqual(len(self.names(self.visible)), 2)
        with open(os.path.join(self.visible, self.names(self.visible)[1]), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["drives"][0]["reason"], "second try failed")

    def test_unsafe_serial_in_name(self):
        s = R.Session(self.state, scan=lambda: scan(serial="AB/12 ..\\x"), lab=True, image_release="x",
                      visible_dir=self.visible, now=lambda: 1797600000.0)
        s.drive_started(job())
        self.assertEqual(self.names(self.visible)[0], "20261218_132000_AB_12_.._x_report.html")
        s2 = R.Session(os.path.join(self.tmp.name, "s2"), scan=lambda: scan(serial=None), lab=True, image_release="x",
                       visible_dir=os.path.join(self.tmp.name, "v2"), now=lambda: 1797600000.0)
        os.makedirs(os.path.join(self.tmp.name, "v2"))
        s2.drive_started(job())
        self.assertIn("unknown-serial", os.listdir(os.path.join(self.tmp.name, "v2"))[0])


if __name__ == "__main__":
    unittest.main()
