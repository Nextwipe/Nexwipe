"""The drive's own erase commands (part 4), with a fake command runner. Run from eraser/: python3 -m unittest discover -s tests"""
import json
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_erase import firmware as F  # noqa: E402

NONE = 0xFFFFFFFF


def sanlog(status, sprog=0, eto=NONE, etbe=NONE, etce=NONE, sanact=2):
    """Sanitize Status log page (NVMe 1.4 fig. 194): SPROG, SSTAT, SCDW10, ETO, ETBE, ETCE; rest zero."""
    return struct.pack("<HHIIII", sprog, status, sanact, eto, etbe, etce).ljust(512, b"\0")


class Fake:
    """Fake firmware.run: answers by command (argv without the device), records every argv."""

    def __init__(self, answers=None, logs=()):
        self.argv, self.answers, self.logs = [], answers or {}, list(logs)

    def __call__(self, argv, timeout, binary=False):
        F.check(argv)  # the real shape check runs even in tests
        self.argv.append(" ".join(argv))
        if argv[1] == "sanitize-log":
            return self.logs.pop(0), None, 0
        return self.answers.get(argv[1], ("", None, 0))


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class NvmeFormat(unittest.TestCase):
    def test_format_ude_argv(self):
        run, log = Fake(), []
        F.run_nvme("nf_ude", "nvme0n1", run, log)
        self.assertEqual(run.argv, ["nvme format /dev/nvme0n1 --ses=1 --timeout=3600000"])
        self.assertEqual((log[0]["step"], log[0]["exit"], log[0]["command"]),
                         ("NVMe Format (user data)", 0, "nvme format /dev/nvme0n1 --ses=1 --timeout=3600000"))

    def test_format_crypto_uses_ses2(self):
        run = Fake()
        F.run_nvme("nf_ce", "nvme0n1", run, [])
        self.assertIn("--ses=2", run.argv[0])

    def test_format_failure_message(self):
        run, log = Fake({"format": ("", "nvme exit 1: NVMe status: Invalid Field", 1)}), []
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_nvme("nf_ude", "nvme0n1", run, log)
        self.assertIn("Drive's NVMe format failed", str(e.exception))
        self.assertEqual(log[0]["exit"], 1)


class NvmeSanitize(unittest.TestCase):
    def test_sanitize_polls_until_success(self):
        c = Clock()
        run = Fake(logs=[sanlog(2, 0x4000, etbe=120), sanlog(2, 0x8000, etbe=120), sanlog(1, sanact=2)])
        log = []
        F.run_nvme("san_be", "nvme0n1", run, log, clock=c, sleep=c.sleep)
        self.assertEqual(run.argv[0], "nvme sanitize /dev/nvme0 --sanact=2")
        self.assertEqual(run.argv.count("nvme sanitize-log /dev/nvme0 --raw-binary"), 3)
        self.assertEqual(log[-1]["exit"], 0)

    def test_overwrite_one_pass_zero_pattern(self):
        run = Fake(logs=[sanlog(1, sanact=3)])
        F.run_nvme("san_ow", "nvme0n1", run, [], clock=Clock(), sleep=lambda s: None)
        self.assertEqual(run.argv[0], "nvme sanitize /dev/nvme0 --sanact=3 --owpass=1 --ovrpat=0")

    def test_sanitize_failed_state(self):
        run = Fake(logs=[sanlog(2), sanlog(3)])
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_nvme("san_be", "nvme0n1", run, [], clock=Clock(), sleep=lambda s: None)
        self.assertIn("Drive's sanitize block erase failed", str(e.exception))

    def test_sanitize_timeout_default(self):
        c = Clock()
        run = Fake(logs=[sanlog(2)] * 2000)
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_nvme("san_ce", "nvme0n1", run, [], clock=c, sleep=c.sleep)
        self.assertIn("did not finish in time", str(e.exception))
        self.assertGreaterEqual(c.t, 3600)

    def test_sanitize_limit_from_drive_estimate(self):
        c = Clock()
        run = Fake(logs=[sanlog(2, etce=100)] * 2000)
        with self.assertRaises(F.FirmwareFailed):
            F.run_nvme("san_ce", "nvme0n1", run, [], clock=c, sleep=c.sleep)
        self.assertLess(c.t, 100 * 2 + 600 + 10)

    def test_unreadable_log_fails(self):
        run = Fake(logs=[b"short"])
        with self.assertRaises(F.FirmwareFailed):
            F.run_nvme("san_be", "nvme0n1", run, [], clock=Clock(), sleep=lambda s: None)

    def test_start_refused_by_drive(self):
        run = Fake({"sanitize": ("", "nvme exit 1: Invalid Field", 1)})
        with self.assertRaises(F.FirmwareFailed):
            F.run_nvme("san_be", "nvme0n1", run, [], clock=Clock(), sleep=lambda s: None)
        self.assertEqual(len(run.argv), 1)  # no polling after a refused start


class Controller(unittest.TestCase):
    def ns(self, ids):
        return Fake({"list-ns": (json.dumps({"nsid_list": [{"nsid": i} for i in ids]}), None, 0)})

    def test_single_namespace_ok(self):
        self.assertIsNone(F.nvme_controller_ok("nvme0n1", {"nvme0n1"}, self.ns([1])))

    def test_other_namespace_refused(self):
        why = F.nvme_controller_ok("nvme0n1", {"nvme0n1"}, self.ns([1, 2]))
        self.assertIn("nvme0n2", why)

    def test_unreadable_list_refused(self):
        run = Fake({"list-ns": ("", "nvme exit 1", 1)})
        self.assertIsNotNone(F.nvme_controller_ok("nvme0n1", {"nvme0n1"}, run))


class Shapes(unittest.TestCase):
    def test_shape_refused(self):
        for bad in (["nvme", "format", "/dev/sda", "--ses=1", "--timeout=1"],
                    ["nvme", "format", "/dev/nvme0n1", "--ses=1", "--force", "--timeout=1"],   # never skip the busy check
                    ["nvme", "sanitize", "/dev/nvme0", "--sanact=1"],
                    ["nvme", "format", "/dev/nvme0n1p1", "--ses=1", "--timeout=1"],
                    ["sh", "-c", "nvme format /dev/nvme0n1"]):
            with self.assertRaises(F.Refused, msg=bad):
                F.run(bad, 5)

    def test_unknown_command_key(self):
        with self.assertRaises(F.Refused):
            F.run_nvme("se", "nvme0n1", Fake(), [])


if __name__ == "__main__":
    unittest.main()
