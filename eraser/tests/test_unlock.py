"""Part 2 unlocking (freeze lock, DCO, HPA) against a fake SATA drive. Run from eraser/: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_erase import unlock as U  # noqa: E402


class FakeDrive:
    """Answers hdparm like a drive: native size, HPA limit, DCO real size; frozen until a sleep-wake."""

    def __init__(self, current, native, real, frozen=False, fail=()):
        self.current, self.native, self.real, self.frozen, self.fail = current, native, real, frozen, fail
        self.cmds = []

    def run(self, argv):
        cmd = " ".join(argv)
        assert any(s.fullmatch(cmd) for s in U.SHAPES), cmd  # every command has an allowed shape
        self.cmds.append(cmd)
        if any(f in cmd for f in self.fail):
            return "", "hdparm exit 5: SG_IO: bad/missing sense data"
        if argv[0] == "rtcwake":
            self.frozen = False
            return "", None
        if argv[1] == "-N":
            return f"\n/dev/sda:\n max sectors   = {self.current}/{self.native}, HPA is {'enabled' if self.current < self.native else 'disabled'}\n", None
        if argv[1] == "--dco-identify":
            return f"\n/dev/sda:\nDCO Revision: 0x0002\n\tReal max sectors: {self.real}\n", None
        if argv[1].startswith("-Np"):
            if self.frozen:
                return "", "hdparm exit 5: frozen"
            self.current = int(argv[1][3:])
            return "", None
        if "--dco-restore" in argv:
            if self.frozen or self.current < self.native:
                return "", "hdparm exit 5: rejected"
            self.native = self.current = self.real
            return "", None
        raise AssertionError(cmd)


def go(drive, transport="sata", sleep=None):
    rescanned = []
    with mock.patch.object(U, "_frozen", lambda s, name: drive.frozen):
        notes = U.unlock("sda", transport, None, run=drive.run, sleep_wake=sleep or U.SleepWake(run=drive.run, root="/nonexistent"),
                         rescan=rescanned.append)
    return notes, rescanned


class Unlock(unittest.TestCase):
    def test_nothing_hidden_changes_nothing(self):
        d = FakeDrive(1000000, 1000000, 1000000)
        notes, rescanned = go(d)
        self.assertEqual((notes, rescanned), ([], []))
        self.assertTrue(all("-Np" not in c and "restore" not in c for c in d.cmds))

    def test_hpa_removed_to_native_size(self):
        d = FakeDrive(976771055, 976773168, 976773168)
        notes, rescanned = go(d)
        self.assertEqual(d.current, 976773168)
        self.assertIn("hdparm -Np976773168 /dev/sda", d.cmds)
        self.assertEqual((notes, rescanned), ([], ["sda"]))

    def test_hpa_first_then_dco(self):
        d = FakeDrive(900000, 950000, 1000000)  # an HPA on top of a DCO limit
        notes, rescanned = go(d)
        self.assertEqual((d.current, d.native), (1000000, 1000000), notes)
        hpa = d.cmds.index("hdparm -Np950000 /dev/sda")
        restore = d.cmds.index("hdparm --yes-i-know-what-i-am-doing --dco-restore /dev/sda")
        self.assertLess(hpa, restore)
        self.assertEqual((notes, rescanned), ([], ["sda"]))

    def test_dco_only(self):
        d = FakeDrive(950000, 950000, 1000000)
        notes, _ = go(d)
        self.assertEqual((d.current, notes), (1000000, []))
        self.assertFalse(any("-Np" in c for c in d.cmds))

    def test_failed_dco_restore_is_reported(self):
        d = FakeDrive(950000, 950000, 1000000, fail=("--dco-restore",))
        notes, _ = go(d)
        self.assertTrue(notes[0].startswith("DCO hidden-area removal failed (optional step)"))

    def test_frozen_drive_sleeps_once_then_unlocks(self):
        d = FakeDrive(976771055, 976773168, 976773168, frozen=True)
        sleep = U.SleepWake(run=d.run, root="/nonexistent")
        notes, _ = go(d, sleep=sleep)
        self.assertEqual(d.cmds.count(f"rtcwake -m mem -s {U.SLEEP_SECONDS}"), 1)
        self.assertEqual(d.current, 976773168)
        self.assertTrue(any("light sleep" in n for n in notes))  # no /sys/power/mem_sleep here -> warned
        d2 = FakeDrive(10000, 20000, 20000, frozen=True)
        go(d2, sleep=sleep)  # same start-up: no second sleep
        self.assertNotIn(f"rtcwake -m mem -s {U.SLEEP_SECONDS}", d2.cmds)

    def test_still_frozen_leaves_hidden_area_and_says_so(self):
        d = FakeDrive(976771055, 976773168, 976773168, frozen=True, fail=("rtcwake",))
        notes, rescanned = go(d)
        self.assertTrue(any(n.startswith("Freeze lock could not be removed") for n in notes))
        self.assertTrue(all("-Np" not in c for c in d.cmds))
        self.assertEqual(rescanned, [])

    def test_failed_removal_is_reported(self):
        d = FakeDrive(976771055, 976773168, 976773168, fail=("-Np",))
        notes, _ = go(d)
        self.assertIn("HPA hidden-area removal failed (optional step): data there may remain.", notes)

    def test_usb_and_nvme(self):
        self.assertIn("USB adapter", go(FakeDrive(1, 2, 3), transport="usb")[0][0])
        self.assertEqual(go(FakeDrive(1, 2, 3), transport="nvme")[0], [])

    def test_only_allowed_command_shapes_run(self):
        for bad in (["hdparm", "--security-erase", "x", "/dev/sda"], ["hdparm", "-Np100", "/dev/nvme0n1"],
                    ["rtcwake", "-m", "off", "-s", "5"], ["hdparm", "-Np100", "/dev/sda;rm"]):
            with self.assertRaises(U.Refused):
                U.run(bad)

    def test_mem_sleep_reading(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "sys/power"))
            with open(os.path.join(t, "sys/power/mem_sleep"), "w") as f:
                f.write("s2idle [deep]\n")
            self.assertEqual(U.mem_sleep(t), "deep")


if __name__ == "__main__":
    unittest.main()
