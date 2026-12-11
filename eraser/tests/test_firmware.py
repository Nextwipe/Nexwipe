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
        if argv[1] == "id-ns" and "id-ns" not in self.answers:
            return json.dumps({"flbas": 0}), None, 0
        if argv[1] == "list-ns" and "-a" in argv:
            return self.answers.get("list-ns -a", ("", "exit 1: no message", 1))   # like the real Dell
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
        self.assertEqual(run.argv, ["nvme id-ns /dev/nvme0n1 -o json",
                                    "nvme format /dev/nvme0n1 --lbaf=0 --ses=1 --timeout=3600000"])
        self.assertEqual((log[0]["step"], log[0]["exit"], log[0]["command"]),
                         ("NVMe Format (user data)", 0, "nvme format /dev/nvme0n1 --lbaf=0 --ses=1 --timeout=3600000"))

    def test_format_keeps_current_sector_format(self):
        """nvme-cli switches to format 0 when the drive formats all namespaces (FNA bit 0, as on the Dell)."""
        for flbas, lbaf in ((0x01, 1), (0x21, 17), (0x10, 0)):
            run = Fake({"id-ns": (json.dumps({"flbas": flbas}), None, 0)})
            F.run_nvme("nf_ude", "nvme0n1", run, [])
            self.assertIn(f"--lbaf={lbaf} ", run.argv[-1])

    def test_format_refused_when_format_unreadable(self):
        run = Fake({"id-ns": ("", "exit 1", 1)})
        with self.assertRaises(F.FirmwareFailed):
            F.run_nvme("nf_ude", "nvme0n1", run, [])
        self.assertFalse([a for a in run.argv if " format " in a])

    def test_format_crypto_uses_ses2(self):
        run = Fake()
        F.run_nvme("nf_ce", "nvme0n1", run, [])
        self.assertIn("--ses=2", run.argv[-1])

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

    def test_hidden_allocated_section_refused(self):
        run = self.ns([1])
        run.answers["list-ns -a"] = (json.dumps({"nsid_list": [{"nsid": 1}, {"nsid": 2}]}), None, 0)
        self.assertIn("hidden sections", F.nvme_controller_ok("nvme0n1", {"nvme0n1"}, run))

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


def hdparm_i(enabled=False, locked=False, frozen=False):
    """The Security block of `hdparm -I` as hdparm 9.65 prints it (identify.c: "\tnot\t" or "\t\t" + name)."""
    flag = lambda on, name: f"\t{'' if on else 'not'}\t{name}"  # noqa: E731
    return "\n".join(["Security: ", "\tMaster password revision code = 65534", "\t\tsupported",
                      flag(enabled, "enabled"), flag(locked, "locked"), flag(frozen, "frozen"),
                      "\tnot\texpired: security count", "\t\tsupported: enhanced erase",
                      "\t2min for SECURITY ERASE UNIT. 2min for ENHANCED SECURITY ERASE UNIT.", "Logical Unit WWN Device Identifier: 5002538e40000000", ""])


IDLE_OK = "\nSanitize status:\n    State:    SD0 Sanitize Idle\n    Last Sanitize Operation Completed Without Error\n"
RUNNING = "\nSanitize status:\n    State:    SD2 Sanitize operation In Process\n    Progress: 0x4000 (25%)\n"


class FakeAta:
    """Fake firmware.run for hdparm: -I answers come from a list (state over time); other commands by option."""

    def __init__(self, states, answers=None, status=()):
        self.argv, self.states, self.answers, self.status = [], list(states), answers or {}, list(status)

    def __call__(self, argv, timeout, binary=False):
        F.check(argv)
        self.argv.append(" ".join(argv))
        if argv[1] == "-I":
            return self.states.pop(0), None, 0
        if argv[1] == "--sanitize-status":
            return self.status.pop(0)
        opt = next(a for a in argv[1:] if a.startswith("--") and a not in ("--user-master", "--yes-i-know-what-i-am-doing"))
        return self.answers.get(opt, ("", None, 0))


SIZE = 500 * 10 ** 9


class AtaSecureErase(unittest.TestCase):
    def test_se_sequence(self):
        run, log = FakeAta([hdparm_i(), hdparm_i()]), []
        F.run_ata("se", "sda", run, log, SIZE)
        self.assertEqual(run.argv, ["hdparm -I /dev/sda",
                                    "hdparm --user-master u --security-set-pass NexWipe /dev/sda",
                                    "hdparm --user-master u --security-erase NexWipe /dev/sda",
                                    "hdparm -I /dev/sda"])
        self.assertEqual([e["step"] for e in log], ["Secure Erase: set temporary password", "Secure Erase"])

    def test_ese_uses_enhanced(self):
        run = FakeAta([hdparm_i(), hdparm_i()])
        F.run_ata("ese", "sda", run, [], SIZE)
        self.assertIn("hdparm --user-master u --security-erase-enhanced NexWipe /dev/sda", run.argv)

    def test_password_left_then_disabled(self):
        run, log = FakeAta([hdparm_i(), hdparm_i(enabled=True), hdparm_i()]), []
        F.run_ata("se", "sda", run, log, SIZE)
        self.assertIn("hdparm --user-master u --security-disable NexWipe /dev/sda", run.argv)

    def test_password_stuck(self):
        run = FakeAta([hdparm_i(), hdparm_i(enabled=True), hdparm_i(enabled=True)],
                      {"--security-disable": ("", "hdparm exit 5: Input/output error", 5)})
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_ata("se", "sda", run, [], SIZE)
        self.assertIn("password NexWipe", str(e.exception))

    def test_erase_fails_password_removed(self):
        run = FakeAta([hdparm_i(), hdparm_i(enabled=True), hdparm_i()],
                      {"--security-erase": ("", "hdparm exit 5: Input/output error", 5)})
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_ata("se", "sda", run, [], SIZE)
        self.assertIn("Drive's secure erase failed", str(e.exception))
        self.assertNotIn("NexWipe", str(e.exception))   # the password was removed again
        self.assertIn("hdparm --user-master u --security-disable NexWipe /dev/sda", run.argv)

    def test_set_pass_late_answer_password_removed(self):
        """set-pass reported an error but the drive took the password: it is removed, no erase is sent."""
        run = FakeAta([hdparm_i(), hdparm_i(enabled=True), hdparm_i()],
                      {"--security-set-pass": ("", "hdparm timed out", -1)})
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_ata("se", "sda", run, [], SIZE)
        self.assertIn("could not be set", str(e.exception))
        self.assertIn("hdparm --user-master u --security-disable NexWipe /dev/sda", run.argv)
        self.assertFalse([a for a in run.argv if "--security-erase" in a])

    def test_state_unreadable_after_erase_names_password(self):
        run = FakeAta([hdparm_i(), "garbage"])
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_ata("se", "sda", run, [], SIZE)
        self.assertIn("may be locked with password NexWipe", str(e.exception))

    def test_someone_elses_password_refused(self):
        run = FakeAta([hdparm_i(enabled=True)])
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_ata("se", "sda", run, [], SIZE)
        self.assertIn("already has a password", str(e.exception))
        self.assertEqual(len(run.argv), 1)

    def test_frozen_sleepwake_once(self):
        calls = []
        run = FakeAta([hdparm_i(frozen=True), hdparm_i(), hdparm_i()])
        F.run_ata("se", "sda", run, [], SIZE, sleepwake=lambda: calls.append(1) or [])
        self.assertEqual(len(calls), 1)

    def test_still_frozen_sends_nothing(self):
        run = FakeAta([hdparm_i(frozen=True), hdparm_i(frozen=True)])
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_ata("se", "sda", run, [], SIZE, sleepwake=lambda: [])
        self.assertIn("frozen", str(e.exception))
        self.assertFalse([a for a in run.argv if "--security" in a])

    def test_erase_wait_longer_than_hdparms_own(self):
        """Never kill hdparm mid-erase: our wait must exceed hdparm's own limit (estimate x2 + 60 min, hdparm.c)."""
        self.assertEqual(F.ata_erase_limit(2, SIZE), SIZE // (2048 * 512 * 30) + 1800 + 600)
        self.assertGreater(F.ata_erase_limit(None, 2 * 10 ** 12), 18 * 3600)
        self.assertGreater(F.ata_erase_limit(510, SIZE), (508 + 90) * 60)        # hdparm: word 89 = 0xFF
        self.assertGreater(F.ata_erase_limit(65534, SIZE), (65532 + 90) * 60)    # hdparm: 0x7FFF
        self.assertGreaterEqual(F.ata_erase_limit(None, 0), 12 * 3600)


class AtaSanitize(unittest.TestCase):
    def test_block_erase_polls(self):
        c = Clock()
        run = FakeAta([hdparm_i()], status=[(RUNNING, None, 0), (RUNNING, None, 0), (IDLE_OK, None, 0)])
        log = []
        F.run_ata("san_be", "sda", run, log, SIZE, clock=c, sleep=c.sleep)
        self.assertIn("hdparm --yes-i-know-what-i-am-doing --sanitize-block-erase /dev/sda", run.argv)
        self.assertEqual(run.argv.count("hdparm --sanitize-status /dev/sda"), 3)
        self.assertEqual(log[-1]["exit"], 0)

    def test_overwrite_one_pass(self):
        run = FakeAta([hdparm_i()], status=[(IDLE_OK, None, 0)])
        F.run_ata("san_ow", "sda", run, [], SIZE, clock=Clock(), sleep=lambda s: None)
        self.assertIn("hdparm --yes-i-know-what-i-am-doing --sanitize-overwrite-passes 1 --sanitize-overwrite hex:00000000 /dev/sda",
                      run.argv)

    def test_sanitize_failed(self):
        failed = ("", "hdparm exit 5: SANITIZE device error reason: Last Sanitize Command completed unsuccessfully", 5)
        run = FakeAta([hdparm_i()], status=[(RUNNING, None, 0), failed])
        with self.assertRaises(F.FirmwareFailed) as e:
            F.run_ata("san_ce", "sda", run, [], SIZE, clock=Clock(), sleep=lambda s: None)
        self.assertIn("Drive's cryptographic erase failed", str(e.exception))

    def test_idle_without_success_is_failure(self):
        run = FakeAta([hdparm_i()], status=[("\nSanitize status:\n    State:    SD0 Sanitize Idle\n", None, 0)])
        with self.assertRaises(F.FirmwareFailed):
            F.run_ata("san_be", "sda", run, [], SIZE, clock=Clock(), sleep=lambda s: None)

    def test_security_state_parse(self):
        self.assertEqual(F.ata_security_state(hdparm_i(enabled=True, frozen=True)),
                         {"enabled": True, "locked": False, "frozen": True})
        self.assertIsNone(F.ata_security_state("no security block here"))


class Recover(unittest.TestCase):
    def test_sata_password_left_by_power_cut_removed(self):
        run, log = FakeAta([hdparm_i(enabled=True, locked=True), hdparm_i()]), []
        notes = F.recover("sata_ssd", "sda", run, log)
        self.assertEqual(run.argv[1:3], ["hdparm --user-master u --security-unlock NexWipe /dev/sda",
                                         "hdparm --user-master u --security-disable NexWipe /dev/sda"])
        self.assertIn("Removed the temporary password NexWipe", notes[0])

    def test_sata_clean_drive_untouched(self):
        run = FakeAta([hdparm_i()])
        self.assertEqual(F.recover("sata_hdd", "sda", run, []), [])
        self.assertEqual(len(run.argv), 1)

    def test_sata_password_stuck_named(self):
        run = FakeAta([hdparm_i(enabled=True), hdparm_i(enabled=True)], {"--security-disable": ("", "exit 5", 5)})
        self.assertIn("still locked with password NexWipe", F.recover("sata_ssd", "sda", run, [])[0])

    def test_nvme_unreadable_status_not_called_finished(self):
        run = Fake(logs=[b"bad"])
        self.assertIn("Could not read", F.recover("nvme", "nvme0n1", run, [])[0])

    def test_nvme_waits_for_restarted_sanitize(self):
        c = Clock()
        run = Fake(logs=[sanlog(2), sanlog(2), sanlog(1)])
        notes = F.recover("nvme", "nvme0n1", run, [], clock=c, sleep=c.sleep)
        self.assertIn("finished the erase", notes[0])
        self.assertEqual(c.t, 2 * F.POLL)


if __name__ == "__main__":
    unittest.main()
