"""Plain-text fallback screen (tty1). Run from eraser/: python3 -m unittest discover -s tests"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_eraser import text_view  # noqa: E402

REPORT = {
    "version": "0.1.0-preview",
    "machine": {"manufacturer": "Dell Inc.", "model": "Inspiron 3585"},
    "machine_warnings": [{"code": "raid_or_vmd_controller", "level": "block", "text": "Storage is set to RAID / Intel RST. Switch it to AHCI in BIOS setup so drives can be erased."}],
    "drives": [
        {"id": "d1", "name": "nvme0n1", "kind": "NVMe SSD", "model": "SSD 128GB", "serial": "TESTSN00001", "capacity_bytes": 128035676160,
         "health": {"value": {"health_passed": True, "percent_used": 1}, "source": "smartctl -a"},
         "firmware_support": {"value": {"nf_ude": True, "nf_ce": False, "san_be": False, "san_ce": False, "san_ow": False,
                                        "se": False, "ese": False, "tcg_ce": False}, "source": "nvme id-ctrl"},
         "warnings": [{"code": "nvme_boot_partitions_unknown", "level": "info", "text": "Could not check whether this NVMe drive has boot partitions. They may hold system data."}]},
        {"id": "d2", "name": "sda", "kind": "SATA HDD", "model": "ST1000LM035-1RK172", "serial": "WD-X", "capacity_bytes": 1000204886016,
         "health": {"value": None, "unknown": "timed out"},
         "firmware_support": {"value": {"se": True, "ese": True, "san_be": False, "frozen": True}, "source": "ATA IDENTIFY (sysfs)"},
         "warnings": [{"code": "hpa", "level": "warn", "text": "Hidden area (HPA): part of this drive is hidden from normal use. Data there survives a normal wipe."}]},
    ],
    "hidden_removable": [{"name": "sdd", "model": "Cruzer Blade", "size_bytes": 16000000000}],
}


class TextViewTest(unittest.TestCase):
    def test_text_view(self):
        t = text_view.render(REPORT, lab=False)
        for s in ("NexWipe Eraser", "no erasing", "SSD 128GB", "128 GB", "TESTSN00001", "ST1000LM035-1RK172", "1000 GB",
                  "Switch it to AHCI", "Hidden area (HPA)", "boot partitions", "Health: passed", "Health: unknown (timed out)",
                  "Hidden: Cruzer Blade"):
            self.assertIn(s, t)
        self.assertIn("BLOCK", t)
        self.assertNotIn("verified", t.lower())

    def test_own_erase_commands_line(self):
        t = text_view.render(REPORT, lab=False)
        self.assertIn("Own erase commands: NVMe Format (user data)", t)
        self.assertEqual(text_view.own_erase(REPORT["drives"][1]),
                         "Own erase commands: Secure Erase, Enhanced Secure Erase (blocked until a short sleep)")
        self.assertIn("Own erase commands: Secure Erase", t)
        self.assertEqual(text_view.own_erase({"firmware_support": {"value": {"se": False}}}), "Own erase commands: none found")
        self.assertEqual(text_view.own_erase({"firmware_support": {"value": None, "unknown": "timed out"}}),
                         "Own erase commands: unknown (timed out)")
        self.assertIsNone(text_view.own_erase({}))

    def test_drive_strings_cannot_drive_the_terminal(self):
        rep = {"version": "x", "machine": {}, "machine_warnings": [], "hidden_removable": [],
               "drives": [{"id": "d1", "kind": "SATA SSD", "model": "EVIL\x1b[2J\x07", "serial": "S\x1b]0;x\x07", "warnings": []}]}
        out = text_view.render(rep, lab=False)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)

    def test_lines_fit_width(self):
        self.assertTrue(all(len(line) <= 80 for line in text_view.render(REPORT, lab=False).splitlines()))

    def test_text_view_empty(self):
        t = text_view.render({"version": "x", "machine": {}, "machine_warnings": [], "drives": [], "hidden_removable": []}, lab=False)
        self.assertIn("No internal drives found", t)

    def test_states(self):
        self.assertIn("Scanning", text_view.render_state({"state": "scanning"}))
        self.assertIn("disk on fire", text_view.render_state({"state": "error", "reason": "RuntimeError: disk on fire"}))
        self.assertIn("SSD 128GB", text_view.render_state({"state": "ready", "report": REPORT}))


class LabText(unittest.TestCase):
    def test_company_stick_is_never_called_a_lab_stick(self):
        with mock.patch.dict(os.environ, {"NW_MODE": "company"}), mock.patch.object(text_view, "_lab", lambda: True):
            t = text_view.render(REPORT)   # the stick's state could not be asked
        self.assertNotIn("LAB", t)
        self.assertNotIn("test drives", t)
        self.assertNotIn("cannot erase", t)

    def test_lab_stick_never_claims_it_cannot_erase(self):
        t = text_view.render(REPORT, lab=True)
        self.assertIn("LAB BUILD", t)
        self.assertNotIn("cannot erase", t)
        self.assertNotIn("no erasing", t)


if __name__ == "__main__":
    unittest.main()
