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
        os.makedirs(os.path.join(t, "sys", "sdz"))
        with open(os.path.join(t, "sys", "sdz", "removable"), "w") as f:
            f.write("0\n")
        self.state = os.path.join(t, "state")

    def jobs(self, lab=("LAB123",), **kw):
        t = self.tmp.name
        return J.Jobs(self.state, set(lab), by_id_dir=os.path.join(t, "by-id"), dev_dir=os.path.join(t, "dev"),
                      sys_block=os.path.join(t, "sys"), **kw)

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
        args = {"standard": "hmg_is5_lower", "verify_pct": 1, "confirm": "ERASE", "serial_seen": "LAB123", **kw}
        with self.assertRaises(J.Refused) as e:
            jobs.start(drive, **args)
        self.assertEqual(str(e.exception), msg)
        self.assertEqual(self.content(), SECRET)  # nothing touched

    def test_every_safety_check(self):
        self.refused(self.jobs(lab=()), "This stick cannot erase.")
        self.refused(self.jobs(lab=("OTHER",)), "This drive is not on this lab stick's list of test drives.")
        self.refused(self.jobs(), "This drive is not on this lab stick's list of test drives.", drive={**DRIVE, "serial": None})
        self.refused(self.jobs(), "Type ERASE to confirm.", confirm="erase")
        self.refused(self.jobs(), "Unknown erasure standard.", standard="bogus")
        for pct in (0, 101, "5"):
            self.refused(self.jobs(), "Verification must be above 0% and at most 100%.", verify_pct=pct)

    def test_drive_swapped_since_scan(self):
        changed = "The drive changed since the scan. Scan again."
        self.refused(self.jobs(), changed, serial_seen="OTHER")  # page confirmed a different drive
        link = os.path.join(self.tmp.name, "by-id", "ata-Spare_HDD_LAB123")
        os.unlink(link)
        os.symlink("../dev/sdy", link)
        self.refused(self.jobs(), changed)

    def test_serial_must_match_exactly_not_inside_another_name(self):
        by_id = os.path.join(self.tmp.name, "by-id")
        os.unlink(os.path.join(by_id, "ata-Spare_HDD_LAB123"))
        os.symlink("../dev/sdz", os.path.join(by_id, "ata-Samsung_SSD_870_EVO_S5XYZ"))   # "870" only in the model
        os.symlink("../dev/sdz", os.path.join(by_id, "usb-Generic_Stick_870-0:0"))
        self.refused(self.jobs(lab=("870",)), "The drive changed since the scan. Scan again.",
                     drive={**DRIVE, "serial": "870"}, serial_seen="870")

    def test_usb_or_removable_device_refused_at_start(self):
        with open(os.path.join(self.tmp.name, "sys", "sdz", "removable"), "w") as f:
            f.write("1\n")
        self.refused(self.jobs(), "The drive changed since the scan. Scan again.")

    def test_dry_run_needs_no_confirmation_and_touches_nothing(self):
        r = self.jobs().start(DRIVE, "dod_5220_22_m", 10, confirm="", dry_run=True)
        self.assertEqual(r["steps"], ["0x55", "0xAA", "random byte", "verification"])
        self.assertEqual((r["device"], r["verify_pct"]), ("/dev/sdz", 10))
        self.assertEqual(self.content(), SECRET)


class Runs(Lab):
    def test_wipe_saves_result_and_clears_progress(self):
        jobs = self.jobs()
        job = jobs.start(DRIVE, "hmg_is5_lower", 100, "ERASE", serial_seen="LAB123")
        done = self.wait_done(jobs, job["id"])
        self.assertEqual(done["result"]["result"], "Erased", done["result"])
        self.assertEqual(self.content(), b"\0" * len(SECRET))
        saved = os.listdir(os.path.join(self.state, "results"))
        self.assertEqual(len(saved), 1)
        with open(os.path.join(self.state, "results", saved[0])) as f:
            self.assertEqual(json.load(f)["drive"]["serial"], "LAB123")
        self.assertEqual(os.listdir(os.path.join(self.state, "resume")), [])

    def test_result_has_clock_times(self):
        jobs = self.jobs()
        self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 100, "ERASE", serial_seen="LAB123")["id"])
        with open(os.path.join(self.state, "results", os.listdir(os.path.join(self.state, "results"))[0])) as f:
            saved = json.load(f)
        iso = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$"
        self.assertRegex(saved["started_at"], iso)
        self.assertRegex(saved["finished_at"], iso)
        self.assertLessEqual(saved["started_at"], saved["finished_at"])
        self.assertTrue(saved["steps"])
        for step in saved["steps"]:
            self.assertRegex(step["ended_at"], iso)

    def test_reporter_called_start_and_finish(self):
        calls = []

        class Rep:
            def drive_started(self, job):
                calls.append(("started", job["serial"]))

            def drive_finished(self, job, result):
                calls.append(("finished", job["serial"], result["result"], bool(result.get("finished_at"))))

        jobs = self.jobs(reporter=Rep())
        self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 100, "ERASE", serial_seen="LAB123")["id"])
        self.assertEqual(calls, [("started", "LAB123"), ("finished", "LAB123", "Erased", True)])

    def test_reporter_error_does_not_break_erase(self):
        class Rep:
            def drive_started(self, job):
                raise OSError("stick full")

            def drive_finished(self, job, result):
                raise OSError("stick full")

        jobs = self.jobs(reporter=Rep())
        done = self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 100, "ERASE", serial_seen="LAB123")["id"])
        self.assertEqual(done["result"]["result"], "Erased")
        self.assertEqual(sum("Report could not be written" in n for n in done["result"]["notes"]), 2)

    def test_unsaveable_stick_still_erases_and_says_why(self):
        os.rmdir(self.state)
        open(self.state, "w").close()  # results folder cannot be made
        jobs = self.jobs()
        done = self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 100, "ERASE", serial_seen="LAB123")["id"])
        self.assertEqual(done["result"]["result"], "Erased")
        notes = " ".join(done["result"]["notes"])
        self.assertIn("Progress folder could not be made", notes)
        self.assertIn("Result could not be saved to the stick", notes)
        self.assertIn("NOT writable", notes)

    def test_pause_then_cancel_is_not_erased(self):
        gate = threading.Event()
        jobs = self.jobs(runner=lambda *a, **k: (gate.wait(5), wipe.run(*a, **k))[1])
        job = jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE", serial_seen="LAB123")
        self.assertEqual(jobs.act(job["id"], "pause")["state"], "paused")
        with self.assertRaises(J.Refused):  # one job per drive
            jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE", serial_seen="LAB123")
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

    def test_unlocking_runs_first_and_its_notes_reach_the_result(self):
        calls = []

        def unlocker(name, transport, log, may_sleep=True):
            calls.append(may_sleep)
            calls.append((name, transport))
            log({"step": "unlock", "command": "hdparm -Np100 /dev/sdz", "ok": True})
            return ["HPA hidden-area removal failed (optional step): data there may remain."]

        jobs = self.jobs(unlocker=unlocker)
        done = self.wait_done(jobs, jobs.start({**DRIVE, "transport": "sata"}, "hmg_is5_lower", 1, "ERASE",
                                               serial_seen="LAB123")["id"])
        self.assertEqual(calls, [True, ("sdz", "sata")])  # alone: may sleep
        self.assertEqual(done["result"]["result"], "Erased")  # optional step (plan 11 R4)
        self.assertIn("HPA hidden-area removal failed (optional step): data there may remain.", done["result"]["notes"])
        self.assertEqual(done["result"]["steps"][0]["command"], "hdparm -Np100 /dev/sdz")

    def test_unlocking_can_be_switched_off_and_never_crashes_the_job(self):
        def boom(*a, **k):
            raise RuntimeError("hdparm missing")

        jobs = self.jobs(unlocker=boom)
        done = self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE", serial_seen="LAB123")["id"])
        self.assertEqual(done["result"]["result"], "Erased")
        self.assertIn("Hidden-area check failed (optional step): hdparm missing", done["result"]["notes"])
        jobs2 = self.jobs(unlocker=lambda *a, **k: self.fail("unlocker ran"))
        self.wait_done(jobs2, jobs2.start(DRIVE, "hmg_is5_lower", 1, "ERASE", serial_seen="LAB123", remove_hidden=False)["id"])

    def test_engine_crash_is_never_erased(self):
        def boom(*a, **k):
            raise RuntimeError("disk vanished")

        jobs = self.jobs(runner=boom)
        done = self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE", serial_seen="LAB123")["id"])
        self.assertEqual(done["result"]["result"], "Not erased")
        self.assertIn("Engine error: disk vanished", done["result"]["reason"])


class LabServer(Lab):
    def test_duplicate_serials_refused(self):
        jobs = self.jobs()
        with redirect_stderr(io.StringIO()):
            srv = server.make_server(self.tmp.name, detect=lambda: {"drives": [DRIVE, {**DRIVE, "id": "d2", "name": "sdy"}]},
                                     port=0, jobs=jobs)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertTrue(srv.scan.done.wait(5))
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/erase", method="POST",
                                     data=json.dumps({"drive": "d1", "serial": "LAB123", "standard": "hmg_is5_lower",
                                                      "verify_pct": 1, "confirm": "ERASE"}).encode(),
                                     headers={"Content-Type": "application/json", "X-NexWipe": "1"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertIn("same serial number", json.loads(e.exception.read())["error"])
        self.assertEqual(self.content(), SECRET)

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
        self.assertIn("nist_purge", opts["available"]["d1"])   # GET passes the latest scan's drives
        self.assertEqual(post("/api/erase", {"drive": "d9", "confirm": "ERASE"}), (400, {"error": "Drive not found. Scan again."}))
        self.assertEqual(post("/api/erase", {"drive": "d1", "standard": "hmg_is5_lower", "verify_pct": 1, "confirm": "ERASE"}),
                         (400, {"error": "The drive changed since the scan. Scan again."}))  # no confirmed serial
        nested = urllib.request.Request(base + "/api/erase", data=b"[" * 4000, method="POST",
                                        headers={"Content-Type": "application/json", "X-NexWipe": "1"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(nested, timeout=5)
        self.assertEqual(e.exception.code, 400)
        code, job = post("/api/erase", {"drive": "d1", "serial": "LAB123", "standard": "hmg_is5_lower", "verify_pct": 1, "confirm": "ERASE"})
        self.assertEqual(code, 200, job)
        self.assertEqual(self.wait_done(jobs, job["id"])["result"]["result"], "Erased")
        self.assertEqual(post("/api/jobs/j1/cancel", {}), (400, {"error": "No such running job."}))


FW_DRIVE = {**DRIVE, "interface": "sata_hdd", "transport": "sata",
            "firmware_support": {"value": {"se": True, "ese": False, "spins": True}, "source": "test"}}


def power(root, *supplies):
    """Fake /sys/class/power_supply entries: (name, type, online)."""
    for name, kind, online in supplies:
        d = os.path.join(root, "sys/class/power_supply", name)
        os.makedirs(d)
        with open(os.path.join(d, "type"), "w") as f:
            f.write(kind + "\n")
        if online is not None:
            with open(os.path.join(d, "online"), "w") as f:
                f.write(f"{online}\n")


class FirmwareJobs(Lab):
    """Methods with the drive's own erase command, through the job runner, with a fake command."""

    def fw_jobs(self, gate=None, **kw):
        self.calls = []

        def fw_for(drive, **_):
            def fw(key, log):
                self.calls.append(key)
                if gate:
                    gate.wait(5)
                with open(self.disk, "r+b") as f:
                    f.write(b"\0" * len(SECRET))
                log.append({"step": key, "exit": 0})
            return fw
        kw.setdefault("root", self.tmp.name)
        return self.jobs(fw_for=fw_for, **kw)

    def start(self, jobs, method="nist_purge", drive=FW_DRIVE, **kw):
        return jobs.start(drive, method, kw.pop("pct", 1), kw.pop("confirm", "ERASE"), serial_seen="LAB123", **kw)

    def test_method_runs_and_reports_level(self):
        jobs = self.fw_jobs()
        done = self.wait_done(jobs, self.start(jobs)["id"])
        r = done["result"]
        self.assertEqual((r["result"], r["level"]), ("Erased", "Purge"), r)
        self.assertEqual(self.calls, ["se"])
        self.assertEqual(self.content(), b"\0" * len(SECRET))

    def test_real_unlock_failure_wording_stops_a_method(self):
        """unlock.py words a failed removal "...: data there may remain." - a firmware method must stop on it."""
        note = "HPA hidden-area removal failed (optional step): data there may remain."
        jobs = self.fw_jobs(unlocker=lambda name, transport, log, may_sleep=True: [note])
        done = self.wait_done(jobs, self.start(jobs)["id"])
        self.assertEqual(done["result"]["result"], "Not erased")
        self.assertIn("Hidden areas could not be removed", done["result"]["reason"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.content(), SECRET)

    def test_no_sleep_while_another_drive_is_erased(self):
        t = self.tmp.name
        with open(os.path.join(t, "dev", "sdy"), "wb") as f:
            f.write(SECRET)
        os.symlink("../dev/sdy", os.path.join(t, "by-id", "ata-Other_SSD_LAB456"))
        os.makedirs(os.path.join(t, "sys", "sdy"))
        with open(os.path.join(t, "sys", "sdy", "removable"), "w") as f:
            f.write("0\n")
        gate, slept = threading.Event(), []

        def fw_for(drive, sleepwake=None, **_):
            def fw(key, log):
                sleepwake()   # the drive is frozen: it asks for a sleep-wake
            return fw
        jobs = self.jobs(lab=("LAB123", "LAB456"), root=t, fw_for=fw_for, sleepwake=lambda: slept.append(1) or [],
                         runner=lambda *a, **k: (gate.wait(5), wipe.run(*a, **k))[1])
        first = jobs.start(DRIVE, "hmg_is5_lower", 1, "ERASE", serial_seen="LAB123")
        other = {**FW_DRIVE, "id": "d2", "name": "sdy", "serial": "LAB456"}
        second = jobs.start(other, "nist_purge", 1, "ERASE", serial_seen="LAB456")
        done = self.wait_done(jobs, second["id"])
        gate.set()
        self.wait_done(jobs, first["id"])
        self.assertEqual(slept, [])
        self.assertEqual(done["result"]["result"], "Not erased")
        self.assertIn("erase this drive on its own", done["result"]["reason"])

    def test_method_refused_when_unsupported(self):
        bare = {**FW_DRIVE, "firmware_support": {"value": {}, "source": "test"}}
        with self.assertRaises(J.Refused) as e:
            self.start(self.fw_jobs(), drive=bare)
        self.assertIn("none of the built-in commands", str(e.exception))

    def test_method_refused_on_battery(self):
        power(self.tmp.name, ("AC", "Mains", 0), ("BAT0", "Battery", None))
        with self.assertRaises(J.Refused) as e:
            self.start(self.fw_jobs())
        self.assertEqual(str(e.exception), "Plug the laptop into mains power before a drive erases itself.")
        self.assertEqual(self.content(), SECRET)

    def test_on_mains_allowed_and_desktop_allowed(self):
        self.assertIsNone(J.on_mains(self.tmp.name))   # nothing reported: a desktop
        power(self.tmp.name, ("AC", "Mains", 1), ("BAT0", "Battery", None))
        self.assertTrue(J.on_mains(self.tmp.name))

    def test_no_pause_or_cancel_during_firmware(self):
        gate = threading.Event()
        jobs = self.fw_jobs(gate)
        job = self.start(jobs)
        for _ in range(100):
            if jobs.options()["jobs"][0].get("firmware_running"):
                break
            time.sleep(0.02)
        for action in ("pause", "cancel"):
            with self.assertRaises(J.Refused) as e:
                jobs.act(job["id"], action)
            self.assertEqual(str(e.exception), "The drive is erasing itself; it cannot be paused or stopped.")
        gate.set()
        self.assertEqual(self.wait_done(jobs, job["id"])["result"]["result"], "Erased")

    def test_inflight_listed_after_restart_and_cleared_by_next_job(self):
        os.makedirs(os.path.join(self.state, "inflight"))
        with open(os.path.join(self.state, "inflight", "LAB123.json"), "w") as f:
            json.dump({"command": "se", "name": "Secure Erase", "started": 1}, f)
        recovered = []
        jobs = self.fw_jobs(recover=lambda drive, log: recovered.append(drive["serial"]) or [])
        self.assertIn({"serial": "LAB123", "kind": "firmware", "command": "Secure Erase"}, jobs.options()["interrupted"])
        self.wait_done(jobs, self.start(jobs)["id"])
        self.assertEqual(recovered, ["LAB123"])
        self.assertEqual(os.listdir(os.path.join(self.state, "inflight")), [])

    def test_dry_run_shows_command(self):
        r = self.start(self.fw_jobs(), confirm="", dry_run=True)
        self.assertEqual((r["dry_run"], r["command"]), (True, "Secure Erase"))
        self.assertEqual(self.calls, [])

    def test_options_available_per_drive(self):
        o = self.fw_jobs().options([{**FW_DRIVE, "id": "d1"}, {"id": "d2", "interface": "other"}])
        self.assertIsNone(o["available"]["d1"]["nist_purge"])
        self.assertIn("SSD", o["available"]["d1"]["nexwipe_ssd"])
        self.assertIn("internal SATA and NVMe", o["available"]["d2"]["nist_purge"])
        self.assertIn("nist_purge", [m["key"] for m in o["methods"]])


class LabList(unittest.TestCase):
    def test_two_files_windows_line_ends_and_comments(self):
        from nw_erase.jobs import read_lab_list
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a"), os.path.join(d, "b")
            open(a, "w").write("# built in\nAAA\n")
            open(b, "wb").write(b"\xef\xbb\xbf# on the stick\r\n  BBB  \r\n\r\n  # indented comment\r\n")
            self.assertEqual(read_lab_list(a, b, os.path.join(d, "missing")), {"AAA", "BBB"})
            open(b, "wb").write(b"\xff\xfe junk")
            self.assertEqual(read_lab_list(a, b), {"AAA"})  # unreadable file adds nothing


class Writable(unittest.TestCase):
    def test_reports_writable_and_why_not(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(J.writable(d), "writable")
            self.assertEqual(os.listdir(d), [])  # test file removed
            self.assertTrue(J.writable(os.path.join(d, "missing")).startswith("NOT writable"))


class LateStick(Lab):
    def test_list_read_again_when_the_stick_appears_late(self):
        found = set()
        jobs = J.Jobs(self.state, lambda: set(found),
                                                        by_id_dir=os.path.join(self.tmp.name, "by-id"),
                                                        dev_dir=os.path.join(self.tmp.name, "dev"),
                                                        sys_block=os.path.join(self.tmp.name, "sys"))
        self.assertFalse(jobs.options()["enabled"])
        self.assertTrue(jobs.options()["lab_image"])  # screen shows "LAB BUILD · test list empty"
        found.add("LAB123")
        self.assertTrue(jobs.options()["enabled"])

    def test_drive_warning_temperature_sets_the_pause_limit(self):
        jobs = self.jobs(temperature=lambda name: 70, heat_limit=lambda name: 80)  # 70 °C: below this drive's limit
        done = self.wait_done(jobs, jobs.start(DRIVE, "hmg_is5_lower", 100, "ERASE", serial_seen="LAB123")["id"])
        self.assertEqual(done["result"]["result"], "Erased")
        self.assertFalse(any("cool down" in n for n in done["result"]["notes"]))


class NvmePauseAt(unittest.TestCase):
    def idc(self, kelvin):
        b = bytearray(4096)
        b[266:268] = kelvin.to_bytes(2, "little")
        return lambda dev: bytes(b)

    def test_limits(self):
        self.assertEqual(J.nvme_pause_at("nvme0n1", self.idc(273 + 80)), 77)
        self.assertIsNone(J.nvme_pause_at("nvme0n1", self.idc(0)))          # not reported
        self.assertIsNone(J.nvme_pause_at("nvme0n1", self.idc(273 + 120)))  # implausible
        self.assertIsNone(J.nvme_pause_at("sda", self.idc(273 + 80)))       # not NVMe

        def broken(dev):
            raise OSError(5, "I/O error")
        self.assertIsNone(J.nvme_pause_at("nvme0n1", broken))


if __name__ == "__main__":
    unittest.main()
