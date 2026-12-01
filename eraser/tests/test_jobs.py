"""Erase jobs on a lab stick, against a fake /dev with a file as the disk. Run from eraser/: python3 -m unittest discover -s tests"""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_erase import jobs as J  # noqa: E402
from nw_erase import wipe  # noqa: E402
from nw_erase.standards import BLOCK  # noqa: E402
from nw_eraser import server  # noqa: E402

SECRET = b"SECRET DATA ".ljust(512, b".") * (2 * BLOCK // 512)
DRIVE = {"id": "d1", "name": "sdz", "serial": "LAB123", "model": "Spare HDD", "capacity_bytes": len(SECRET)}


class Lab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        for d in ("dev", "by-id", "state"):
            os.mkdir(os.path.join(t, d))
        self.disk = os.path.join(t, "dev", "sdz")
        with open(self.disk, "wb") as f:
            f.write(SECRET)
        os.symlink("../dev/sdz", os.path.join(t, "by-id", "ata-Spare_HDD_LAB123"))
        self.state = os.path.join(t, "state")

    def jobs(self, lab=("LAB123",), **kw):
        t = self.tmp.name
        return J.Jobs(self.state, set(lab), by_id_dir=os.path.join(t, "by-id"), dev_dir=os.path.join(t, "dev"), **kw)

    def wait_done(self, jobs, job_id):
        for _ in range(200):
            if jobs.options()["jobs"][int(job_id[1:]) - 1]["state"] == "done":
                return jobs.options()["jobs"][int(job_id[1:]) - 1]
            time.sleep(0.05)
        self.fail("job did not finish")

    def content(self):
        with open(self.disk, "rb") as f:
            return f.read()


class Refusals(Lab):
    def refused(self, jobs, msg, drive=DRIVE, **kw):
        args = {"standard": "hmg_is5_lower", "verify_pct": 1, "confirm": "ERASE", **kw}
        with self.assertRaises(J.Refused) as e:
            jobs.start(drive, **args)
        self.assertEqual(str(e.exception), msg)
        self.assertEqual(self.content(), SECRET)  # nothing touched

    def test_every_safety_check(self):
        self.refused(self.jobs(lab=()), "This stick cannot erase.")
        self.refused(self.jobs(lab=("OTHER",)), "This drive is not on this lab stick's list of test drives.")
        self.refused(self.jobs(), "This drive is not on this lab stick's list of test drives.", drive={**DRIVE, "serial": None})
        self.refused(self.jobs(), "Type ERASE to confirm.", confirm="erase")
        self.refused(self.jobs(), "Unknown erasure standard.", standard="nist_purge")
        for pct in (0, 101, "5"):
            self.refused(self.jobs(), "Verification must be above 0% and at most 100%.", verify_pct=pct)

    def test_drive_swapped_since_scan(self):
        os.unlink(os.path.join(self.tmp.name, "by-id", "ata-Spare_HDD_LAB123"))
        os.symlink("../dev/sdy", os.path.join(self.tmp.name, "by-id", "ata-Spare_HDD_LAB123"))
        self.refused(self.jobs(), "The drive changed since the scan. Scan again.")

    def test_dry_run_needs_no_confirmation_and_touches_nothing(self):
        r = self.jobs().start(DRIVE, "dod_5220_22_m", 10, confirm="", dry_run=True)
        self.assertEqual(r["steps"], ["0x55", "0xAA", "random byte", "verification"])
        self.assertEqual((r["device"], r["verify_pct"]), ("/dev/sdz", 10))
        self.assertEqual(self.content(), SECRET)


class Runs(Lab):
    def test_wipe_saves_result_and_clears_progress(self):
        jobs = self.jobs()
        job = jobs.start(DRIVE, "hmg_is5_lower", 100, "ERASE")
        done = self.wait_done(jobs, job["id"])
        self.assertEqual(done["result"]["result"], "Erased", done["result"])
        self.assertEqual(self.content(), b"\0" * len(SECRET))
        saved = os.listdir(os.path.join(self.state, "results"))
        self.assertEqual(len(saved), 1)
        with open(os.path.join(self.state, "results", saved[0])) as f:
            self.assertEqual(json.load(f)["drive"]["serial"], "LAB123")
        self.assertEqual(os.listdir(os.path.join(self.state, "resume")), [])

    def test_pause_then_cancel_is_not_erased(self):
        gate = threading.Event()
        jobs = self.jobs(runner=lambda *a, **k: (gate.wait(5), wipe.run(*a, **k))[1])
        job = jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE")
        self.assertEqual(jobs.act(job["id"], "pause")["state"], "paused")
        with self.assertRaises(J.Refused):  # one job per drive
            jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE")
        gate.set()
        jobs.act(job["id"], "cancel")
        done = self.wait_done(jobs, job["id"])
        self.assertEqual(done["result"]["result"], "Not erased")
        self.assertEqual(done["result"]["reason"], "Cancelled by technician")
        self.assertEqual(self.content(), SECRET)  # paused before the first block

    def test_interrupted_run_is_offered(self):
        os.makedirs(os.path.join(self.state, "resume"))
        with open(os.path.join(self.state, "resume", "LAB123.json"), "w") as f:
            json.dump({"standard": "gutmann", "step": 6}, f)
        self.assertEqual(self.jobs().options()["interrupted"], [{"serial": "LAB123", "standard": "gutmann", "step": 7}])

    def test_engine_crash_is_never_erased(self):
        def boom(*a, **k):
            raise RuntimeError("disk vanished")

        jobs = self.jobs(runner=boom)
        done = self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE")["id"])
        self.assertEqual(done["result"]["result"], "Not erased")
        self.assertIn("Engine error: disk vanished", done["result"]["reason"])


class LabServer(Lab):
    def test_screen_can_start_a_lab_wipe(self):
        jobs = self.jobs()
        with redirect_stderr(io.StringIO()):
            srv = server.make_server(self.tmp.name, detect=lambda: {"drives": [DRIVE]}, port=0, jobs=jobs)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertTrue(srv.scan.done.wait(5))
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def post(path, body):
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "X-NexWipe": "1"})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        with urllib.request.urlopen(base + "/api/erase", timeout=5) as r:
            opts = json.loads(r.read())
        self.assertTrue(opts["enabled"])
        self.assertEqual(post("/api/erase", {"drive": "d9", "confirm": "ERASE"}), (400, {"error": "Drive not found. Scan again."}))
        code, job = post("/api/erase", {"drive": "d1", "standard": "hmg_is5_lower", "verify_pct": 1, "confirm": "ERASE"})
        self.assertEqual(code, 200, job)
        self.assertEqual(self.wait_done(jobs, job["id"])["result"]["result"], "Erased")
        self.assertEqual(post("/api/jobs/j1/cancel", {}), (400, {"error": "No such running job."}))


if __name__ == "__main__":
    unittest.main()
