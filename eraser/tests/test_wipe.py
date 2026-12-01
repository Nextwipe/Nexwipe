"""Overwrite engine on virtual disks (temp files). Run from eraser/: python3 -m unittest discover -s tests"""
import os
import random
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_overwrite import wipe  # noqa: E402
from nw_overwrite.standards import BLOCK, STANDARDS, Fixed  # noqa: E402

SIZE = 3 * BLOCK + 512  # a partial last block on purpose


def last_pattern_everywhere(path, steps_log, rng_seed, standard):
    """Independent checker: re-plan with the same seed and compare every byte against the last overwrite pattern."""
    from nw_overwrite.standards import plan
    seed = random.Random(rng_seed).getrandbits(64)  # run() plans from Random(seed)
    last = [p for k, p in plan(standard, random.Random(seed)) if k == "write"][-1]
    with open(path, "rb") as f:
        return f.read() == last.data(0, os.path.getsize(path))


class DiskFile(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        os.write(fd, b"SECRET DATA " * (SIZE // 12) + b"x" * (SIZE % 12))
        os.close(fd)
        self.addCleanup(os.unlink, self.path)


class VirtualDisk(DiskFile):
    def test_every_standard_erases_every_byte(self):
        for key in STANDARDS:
            with self.subTest(key):
                r = wipe.run(self.path, key, verify_pct=100, rng=random.Random(5))
                self.assertEqual(r["result"], "Erased", r["reason"])
                self.assertTrue(last_pattern_everywhere(self.path, r["steps"], 5, key))
                self.assertEqual(r["steps"][-1]["step"], "verify")

    def test_bad_sectors_halve_retry_three_times_and_count_one_error_each(self):
        bad = {BLOCK + 1024, 2 * BLOCK + 4096}
        tries = []
        real = wipe.Disk.pwrite

        def flaky(disk, data, offset):
            hit = {b for b in bad if offset <= b < offset + len(data)}
            if hit:
                tries.append((offset, len(data)))
                raise OSError(5, "I/O error")
            return real(disk, data, offset)

        with mock.patch.object(wipe.Disk, "pwrite", flaky):
            r = wipe.run(self.path, "hmg_is5_lower", verify_pct=100)
        self.assertEqual(r["result"], "Not erased")
        self.assertEqual(sorted(r["write_error_offsets"]), sorted(bad))
        self.assertEqual(sum(1 for t in tries if t == (BLOCK + 1024, 512)), wipe.TRIES)
        with open(self.path, "rb") as f:  # every reachable sector still erased
            data = f.read()
        self.assertEqual(data.count(b"\x00"), SIZE - 512 * len(bad))

    def test_error_limit_stops_the_job(self):
        def broken(disk, data, offset):
            raise OSError(5, "I/O error")

        with mock.patch.object(wipe.Disk, "pwrite", broken):
            r = wipe.run(self.path, "dod_5220_22_m", error_limit=5)
        self.assertEqual(r["result"], "Not erased")
        self.assertEqual(r["reason"], "Stopped: write-error limit (5) reached")
        self.assertEqual(len(r["write_error_offsets"]), 5)

    def test_verification_catches_a_leftover_block(self):
        real = wipe.Disk.pread

        def stale(disk, length, offset):
            data = real(disk, length, offset)
            return b"SECRET" + data[6:] if offset == 2 * BLOCK else data

        with mock.patch.object(wipe.Disk, "pread", stale):
            r = wipe.run(self.path, "hmg_is5_lower", verify_pct=100)
        self.assertEqual(r["result"], "Not erased")
        self.assertEqual(r["read_error_offsets"], [2 * BLOCK])

    def test_refuses_devices_and_bad_settings(self):
        with self.assertRaises(ValueError):
            wipe.run("/dev/null", "hmg_is5_lower")
        for pct in (0, 101):
            with self.assertRaises(ValueError):
                wipe.run(self.path, "hmg_is5_lower", verify_pct=pct)
        with self.assertRaises(ValueError):
            wipe.run(self.path, "nist_purge")


class Resume(DiskFile):
    def interrupted(self, standard, at_step, rng_seed=5, fail_sector=None):
        """Run until the overwrite pass at_step starts, then 'lose power' (an exception run() does not catch)."""
        state = self.path + ".resume.json"
        self.addCleanup(lambda: os.path.exists(state) and os.unlink(state))
        real_pass, real_write, n = wipe.write_pass, wipe.Disk.pwrite, [0]

        def cut(*a, **k):
            if n[0] == at_step:
                raise KeyboardInterrupt("power lost")
            n[0] += 1
            return real_pass(*a, **k)

        def flaky(disk, data, offset):
            if fail_sector is not None and offset <= fail_sector < offset + len(data):
                raise OSError(5, "I/O error")
            return real_write(disk, data, offset)

        with mock.patch.object(wipe, "write_pass", cut), mock.patch.object(wipe.Disk, "pwrite", flaky):
            with self.assertRaises(KeyboardInterrupt):
                wipe.run(self.path, standard, rng=random.Random(rng_seed), state_path=state)
        return state

    def test_power_cut_restarts_the_interrupted_step_and_finishes(self):
        state = self.interrupted("dod_5220_22_m", at_step=2)
        passes = []
        real = wipe.write_pass
        with mock.patch.object(wipe, "write_pass", lambda d, p, *a, **k: passes.append(p.label) or real(d, p, *a, **k)):
            r = wipe.run(self.path, "dod_5220_22_m", verify_pct=100, rng=random.Random(99), state_path=state)
        self.assertEqual(r["result"], "Erased", r["reason"])
        self.assertEqual((r["resumed_from_step"], r["attempt"]), (2, 2))
        self.assertEqual(len(passes), 1)  # only the random-byte pass is redone
        self.assertTrue(last_pattern_everywhere(self.path, r["steps"], 5, "dod_5220_22_m"))  # same seed as attempt 1
        self.assertFalse(os.path.exists(state))  # job ended, progress file removed

    def test_errors_before_the_power_cut_are_never_forgotten(self):
        state = self.interrupted("dod_5220_22_m", at_step=1, fail_sector=BLOCK)
        r = wipe.run(self.path, "dod_5220_22_m", state_path=state)
        self.assertEqual(r["result"], "Not erased")
        self.assertEqual(r["write_error_offsets"], [BLOCK])

    def test_other_standard_or_other_size_starts_afresh(self):
        state = self.interrupted("dod_5220_22_m", at_step=2)
        r = wipe.run(self.path, "hmg_is5_lower", state_path=state)
        self.assertIsNone(r["resumed_from_step"])
        self.interrupted("dod_5220_22_m", at_step=2)
        with open(self.path, "ab") as f:
            f.write(b"\0" * 512)
        self.assertIsNone(wipe.run(self.path, "dod_5220_22_m", state_path=state)["resumed_from_step"])

    def test_bsi_gsk_never_resumes(self):
        state = self.path + ".resume.json"
        r = wipe.run(self.path, "bsi_gsk", state_path=state)
        self.assertEqual(r["result"], "Erased")
        self.assertFalse(os.path.exists(state))

    def test_unsavable_progress_turns_resume_off_but_still_erases(self):
        r = wipe.run(self.path, "hmg_is5_lower", state_path="/nonexistent-dir/x.json")
        self.assertEqual(r["result"], "Erased")
        self.assertIn("Resume after interruption is off", r["notes"][0])


class FakeClock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


class HeatPause(DiskFile):
    def heat(self, temps, **kw):
        c, seq = FakeClock(), iter(temps)
        h = wipe.Heat(lambda: next(seq, 40), clock=c.clock, sleep=c.sleep, **kw)
        return h, c

    def test_pauses_when_hot_and_continues_when_cooled(self):
        h, c = self.heat([70, 62, 58, 54])
        r = wipe.run(self.path, "hmg_is5_lower", heat=h)
        self.assertEqual(r["result"], "Erased")
        self.assertEqual(c.slept, [60, 60, 60])  # 62 and 58 still too warm, 54 is cool enough
        self.assertIn("Paused 3.0 min to let the drive cool down", r["notes"])

    def test_checks_only_once_a_minute(self):
        reads = []
        c = FakeClock()
        h = wipe.Heat(lambda: reads.append(c.now) or 40, clock=c.clock, sleep=c.sleep)
        for _ in range(5):
            h.check()
        c.now = 61
        h.check()
        self.assertEqual(reads, [0, 61])

    def test_stuck_hot_stops_as_not_erased(self):
        h, _ = self.heat([90] * 100)
        r = wipe.run(self.path, "hmg_is5_lower", heat=h)
        self.assertEqual(r["result"], "Not erased")
        self.assertEqual(r["reason"], "Stopped: drive stayed above 55 °C for 30 minutes")

    def test_unreadable_temperature_does_not_stop_the_wipe(self):
        def broken():
            raise OSError("smartctl failed")

        r = wipe.run(self.path, "hmg_is5_lower", heat=wipe.Heat(broken))
        self.assertEqual(r["result"], "Erased")
        self.assertIn("Drive temperature could not always be read; the wipe was not paused for heat then", r["notes"])


class ManyDrives(unittest.TestCase):
    def setUp(self):
        self.paths = []
        for _ in range(3):
            fd, p = tempfile.mkstemp()
            os.write(fd, b"SECRET DATA ".ljust(512, b".") * (2 * BLOCK // 512))
            os.close(fd)
            self.addCleanup(os.unlink, p)
            self.paths.append(p)

    def test_one_bad_drive_does_not_affect_the_others(self):
        real, started = wipe.Disk.pwrite, threading.Barrier(3, timeout=10)
        first = set()

        def flaky(disk, data, offset):
            if disk.path not in first:  # all three must reach their first write together, or the barrier breaks
                first.add(disk.path)
                started.wait()
            if disk.path == self.paths[1] and offset <= 4096 < offset + len(data):
                raise OSError(5, "I/O error")
            return real(disk, data, offset)

        with mock.patch.object(wipe.Disk, "pwrite", flaky):
            rs = wipe.run_many([{"path": p, "standard": "dod_5220_22_m", "verify_pct": 100} for p in self.paths])
        self.assertEqual([r["result"] for r in rs], ["Erased", "Not erased", "Erased"])
        self.assertEqual(rs[1]["write_error_offsets"], [4096] * 3)  # one per overwrite pass
        self.assertEqual([r["path"] for r in rs], self.paths)

    def test_engine_error_on_one_drive_is_that_drive_only(self):
        rs = wipe.run_many([{"path": self.paths[0], "standard": "hmg_is5_lower"},
                            {"path": self.paths[1], "standard": "no_such_standard"}])
        self.assertEqual(rs[0]["result"], "Erased")
        self.assertEqual(rs[1], {"path": self.paths[1], "result": "Not erased",
                                 "reason": "Engine error: unknown standard no_such_standard"})

    def test_same_disk_twice_is_refused(self):
        link = self.paths[0] + ".link"
        os.symlink(self.paths[0], link)
        self.addCleanup(os.unlink, link)
        with self.assertRaises(ValueError):
            wipe.run_many([{"path": self.paths[0], "standard": "hmg_is5_lower"},
                           {"path": link, "standard": "hmg_is5_lower"}])


class Sampling(unittest.TestCase):
    def test_spread_over_every_section(self):
        picks = wipe.sample_blocks(1000, 10, random.Random(3))
        self.assertEqual(len(picks), 100)
        self.assertEqual(len(set(picks)), 100)
        for i in range(50):  # 50 sections of 20 blocks, two picks each
            self.assertEqual(sum(i * 20 <= p < (i + 1) * 20 for p in picks), 2)

    def test_small_percent_still_reads_something_and_100_reads_all(self):
        self.assertEqual(len(wipe.sample_blocks(1000, 0.01, random.Random(1))), 2)  # one section, two picks
        self.assertEqual(wipe.sample_blocks(7, 100, random.Random(1)), list(range(7)))


class Fixedpattern(unittest.TestCase):
    def test_verify_mismatch_counts_each_bad_sector(self):
        errs = wipe._Errors(100)
        disk = mock.Mock(size=BLOCK, sector=512)
        disk.pread.return_value = b"\x00" * (BLOCK - 1024) + b"\x01" * 1024
        wipe.verify(disk, Fixed(b"\x00"), 100, random.Random(1), errs)
        self.assertEqual(errs.read, [BLOCK - 1024, BLOCK - 512])


if __name__ == "__main__":
    unittest.main()
