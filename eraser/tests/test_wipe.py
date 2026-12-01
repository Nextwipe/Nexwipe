"""Overwrite engine on virtual disks (temp files). Run from eraser/: python3 -m unittest discover -s tests"""
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_overwrite import wipe  # noqa: E402
from nw_overwrite.standards import BLOCK, STANDARDS, Fixed  # noqa: E402

SIZE = 3 * BLOCK + 512  # a partial last block on purpose


def last_pattern_everywhere(path, steps_log, rng_seed, standard):
    """Independent checker: re-plan with the same seed and compare every byte against the last overwrite pattern."""
    from nw_overwrite.standards import plan
    rng = random.Random(rng_seed)
    rng.getrandbits(64)  # run() draws the verification seed first
    last = [p for k, p in plan(standard, rng) if k == "write"][-1]
    with open(path, "rb") as f:
        return f.read() == last.data(0, os.path.getsize(path))


class VirtualDisk(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        os.write(fd, b"SECRET DATA " * (SIZE // 12) + b"x" * (SIZE % 12))
        os.close(fd)
        self.addCleanup(os.unlink, self.path)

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
