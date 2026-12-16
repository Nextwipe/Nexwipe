"""Erasure methods that use the drive's own erase command (part 4.5), on a file standing in for the disk and a fake
erase command. Run from eraser/: python3 -m unittest discover -s tests"""
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_erase import methods as M  # noqa: E402
from nw_erase.firmware import FirmwareFailed  # noqa: E402
from nw_erase.standards import BLOCK  # noqa: E402

SIZE = 12 * BLOCK + 512  # partial last block on purpose
NONE = dict.fromkeys(("nf_ude", "nf_ce", "san_be", "san_ce", "san_ow", "se", "ese", "tcg_ce"), False)


def drive(interface, **cmds):
    return {"interface": interface, "transport": "nvme" if interface == "nvme_ssd" else "sata",
            "firmware_support": {"value": {**NONE, **cmds}, "source": "test"}}


DELL = drive("nvme_ssd", nf_ude=True)


class Methods(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        os.write(fd, b"SECRET DATA " * (SIZE // 12) + b"x" * (SIZE % 12))
        os.close(fd)
        self.addCleanup(os.unlink, self.path)
        self.used = []

    def fill(self, byte=None):
        """A fake erase command: the drive rewrites itself with one byte, or with fresh random data (byte None)."""
        def fw(key, log):
            self.used.append(key)
            log.append({"step": key, "exit": 0})
            with open(self.path, "r+b") as f:
                f.write(bytes([byte]) * SIZE if byte is not None else random.Random(99).randbytes(SIZE))
        return fw

    def run_m(self, method, drv=DELL, fw=None, **kw):
        kw.setdefault("rng", random.Random(1))
        return M.run_method(self.path, method, drv, kw.pop("verify_pct", 1), fw or self.fill(0), **kw)

    def test_purge_dell_shape(self):
        r = self.run_m("nist_purge")
        self.assertEqual(r["result"], "Erased", r["reason"])
        self.assertEqual((r["level"], r["firmware_commands"]), ("Purge (vendor-dependent)", ["nf_ude"]))
        self.assertIn("strength is set by the drive maker", r["level_note"])
        self.assertIn("all 0x00", " ".join(r["notes"]))

    def test_steps_have_ended_at(self):
        for method in ("nist_purge", "nexwipe_ssd"):
            r = self.run_m(method)
            self.assertTrue(r["steps"], method)
            for step in r["steps"]:
                self.assertRegex(step.get("ended_at", ""), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", (method, step))

    def test_fw_returns_random_data(self):
        r = self.run_m("nist_purge", fw=self.fill(None))
        self.assertEqual(r["result"], "Erased", r["reason"])
        self.assertIn("mixed", " ".join(r["notes"]))

    def test_fw_noop_leaves_markers(self):
        r = self.run_m("nist_purge", fw=lambda key, log: None)
        self.assertEqual((r["result"], r["level"]), ("Not erased", "none"))
        self.assertIn("test marks were still on the drive", r["reason"])

    def test_fw_failure_not_erased(self):
        inflight = self.path + ".inflight"

        def fw(key, log):
            self.assertTrue(os.path.exists(inflight))  # saved before the command is sent
            with open(inflight) as f:
                self.assertEqual(json.load(f)["command"], "nf_ude")
            raise FirmwareFailed("Drive's NVMe format failed: exit 1")

        r = self.run_m("nist_purge", fw=fw, inflight_path=inflight)
        self.assertEqual((r["result"], r["level"]), ("Not erased", "none"))
        self.assertIn("Drive's NVMe format failed", r["reason"])
        self.assertFalse(os.path.exists(inflight))

    def test_drive_changed_after_fw(self):
        r = self.run_m("nist_purge", still_same=lambda: False)
        self.assertEqual(r["result"], "Not erased")
        self.assertIn("serial or size", r["reason"])

    def test_no_supported_command(self):
        bare = drive("nvme_ssd")
        self.assertIn("none of the built-in commands", M.available("nist_purge", bare))
        r = self.run_m("nist_purge", bare)
        self.assertEqual(r["result"], "Not erased")
        self.assertEqual(self.used, [])

    def test_unknown_support_not_available(self):
        d = {"interface": "nvme_ssd", "transport": "nvme", "firmware_support": {"value": None, "unknown": "timed out"}}
        self.assertIn("Could not read", M.available("nist_purge", d))
        self.assertIsNone(M.available("nist_clear", d))   # overwrite-only on NVMe: needs no built-in command

    def test_tcg_never_picked(self):
        self.assertIsNone(M.pick(["tcg_ce"], {"tcg_ce": True}))

    def test_hidden_areas_mandatory_sata(self):
        r = self.run_m("nist_purge", drive("sata_ssd", san_be=True), hidden=lambda: ["DCO hidden-area removal failed"])
        self.assertEqual(r["result"], "Not erased")
        self.assertIn("Hidden areas could not be removed", r["reason"])
        self.assertEqual(self.used, [])

    def test_next_steps_after_hidden_area_failure(self):
        r = self.run_m("nist_purge", drive("sata_ssd", san_be=True), hidden=lambda: ["DCO hidden-area removal failed"])
        self.assertTrue(r["next_steps"][0].startswith("Restart the laptop"))
        self.assertIn("physical destruction", r["next_steps"][-1])

    def test_next_steps_for_password_and_frozen(self):
        self.assertIn("removes the temporary password NexWipe",
                      M.next_steps("Drive's secure erase failed: Drive is locked with password NexWipe", "sata_ssd")[0])
        self.assertIn("on its own", M.next_steps("the drive is frozen (locked against erase commands)", "sata_hdd")[0])
        self.assertEqual(M.next_steps("Drive's NVMe format failed", "nvme"), [])

    def test_nvme_step_numbers_match_the_screen(self):
        """NVMe skips the hidden-area step, so the drive's own erase is step 1 of 2 (was shown as 2 of 2)."""
        seen = []
        self.run_m("nist_purge", progress=lambda i, done, total: seen.append((i, done, total)))
        names = M.step_names("nist_purge", DELL)
        self.assertEqual(len(names), 2)
        self.assertEqual({i for i, _, _ in seen}, {0, 1})
        marks = [(d, t) for i, d, t in seen if i == 0 and t]
        self.assertTrue(marks and marks[-1][0] > marks[0][0])   # the bar moves while marks are written and checked
        self.assertEqual(marks[-1][0], marks[-1][1] - 1)   # last mark checked

    def test_no_next_steps_when_erased(self):
        self.assertEqual(self.run_m("nist_purge")["next_steps"], [])

    def test_sata_result_has_ama_note(self):
        r = self.run_m("nist_purge", drive("sata_ssd", san_be=True), hidden=lambda: [])
        self.assertEqual((r["result"], r["level"]), ("Erased", "Purge"))
        self.assertIn("Newer hidden areas (AMA) and disabled storage areas were not checked", r["notes"])

    def test_verify_pct_floor(self):
        self.assertEqual(self.run_m("nist_purge", verify_pct=1)["verify_pct"], 10)
        self.assertEqual(self.run_m("nist_purge", verify_pct=100)["verify_pct"], 100)

    def test_nist_800_88_overwrites_zero(self):
        r = self.run_m("nist_800_88", fw=self.fill(0xFF))
        self.assertEqual((r["result"], r["level"]), ("Erased", "Purge (vendor-dependent)"))
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"\0" * SIZE)

    def test_nexwipe_ssd_runs_twice(self):
        r = self.run_m("nexwipe_ssd", drive("nvme_ssd", san_be=True), fw=self.fill(0))
        self.assertEqual((r["result"], r["level"]), ("Erased", "Purge"))
        self.assertEqual(self.used, ["san_be", "san_be"])

    def test_nexwipe_ssd_not_for_hard_disks(self):
        self.assertIn("SSD", M.available("nexwipe_ssd", drive("sata_hdd", se=True)))

    def test_sata_ssd_nist_clear_is_clear(self):
        r = self.run_m("nist_clear", drive("sata_ssd", se=True), hidden=lambda: [])
        self.assertEqual((r["result"], r["level"]), ("Erased", "Clear"))
        self.assertEqual(self.used, ["se"])
        self.assertIn("only Secure Erase", r["level_note"])

    def test_nvme_nist_clear_overwrite_only(self):
        r = self.run_m("nist_clear")
        self.assertEqual((r["result"], r["level"], self.used), ("Erased", "Clear", []))

    def test_hdd_purge_by_enhanced_secure_erase(self):
        r = self.run_m("nist_purge", drive("sata_hdd", ese=True, se=True, spins=True), hidden=lambda: [])
        self.assertEqual((r["level"], self.used), ("Purge", ["ese"]))

    def test_ssd_listed_as_hdd_gets_clear_not_purge(self):
        """An SSD that leaves its spin speed blank is listed as a hard disk; its Secure Erase is still only Clear."""
        r = self.run_m("nist_purge", drive("sata_hdd", ese=True), hidden=lambda: [])
        self.assertEqual((r["result"], r["level"]), ("Erased", "Clear"))

    def test_hidden_area_removed_makes_drive_larger(self):
        def hidden():
            with open(self.path, "ab") as f:
                f.write((b"HIDDEN AREA " * (BLOCK // 12)).ljust(BLOCK, b"."))
            return []

        def fw(key, log):
            with open(self.path, "r+b") as f:
                f.write(b"\0" * os.path.getsize(self.path))
        r = self.run_m("nist_purge", drive("sata_ssd", san_be=True), fw=fw, hidden=hidden)
        self.assertEqual(r["result"], "Erased", r["reason"])
        self.assertEqual(r["size_bytes"], os.path.getsize(self.path))

    def test_password_failure_keeps_power_cut_note(self):
        inflight = self.path + ".inflight"

        def fw(key, log):
            raise FirmwareFailed("Drive's secure erase failed: Drive is locked with password NexWipe (exit 5)")
        self.run_m("nist_clear", drive("sata_ssd", se=True), fw=fw, hidden=lambda: [], inflight_path=inflight)
        self.assertTrue(os.path.exists(inflight))   # the next job removes the password first
        os.remove(inflight)

    def test_chains_follow_plan_order(self):
        self.assertEqual(M.CHAINS[("nist_purge", "nvme")], ["nf_ude", "san_be", "tcg_ce", "nf_ce", "san_ce", "san_ow"])
        self.assertEqual(M.CHAINS[("ieee_2883_purge", "nvme")], ["san_ce", "san_be", "san_ow", "tcg_ce", "nf_ce"])
        self.assertEqual(M.CHAINS[("nist_r2_purge", "nvme")], ["san_ce", "san_be", "san_ow", "tcg_ce"])
        self.assertEqual(M.pick(M.CHAINS[("nist_purge", "nvme")], {"san_ce": True, "nf_ce": True}), "nf_ce")


if __name__ == "__main__":
    unittest.main()
