"""SATA extras: hidden areas, passwords, health. Run from eraser/: python3 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_eraser import ata  # noqa: E402
from nw_eraser.vendored.discovery import Sys  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def fx(name):
    with open(os.path.join(FIX, name)) as f:
        return f.read()


def runner(outputs):
    """Fake allowlist.run: argv joined -> stdout; anything else -> tool missing."""
    return lambda argv: (outputs[" ".join(argv)], None) if " ".join(argv) in outputs else ("", "tool not on this stick")


def words_with(w128=0, w82=0x0002):
    w = [0] * 256
    w[82], w[128] = w82, w128
    return w


def fw_words(w82=0x0002, w128=0, w89=0, w90=0, w59=0):
    w = words_with(w128, w82)
    w[89], w[90], w[59] = w89, w90, w59
    return w


class FirmwareSupportTest(unittest.TestCase):
    """Which built-in erase commands a SATA drive has, from the IDENTIFY words (read-only)."""

    def test_ata_support_words(self):
        p = ata.parse_fw_support_ata(fw_words(w128=0x0021, w89=0x8010, w90=0, w59=0xF000))
        self.assertEqual(p, {"nf_ude": False, "nf_ce": False, "se": True, "ese": True, "san_be": True, "san_ce": True,
                             "san_ow": True, "tcg_ce": False, "security_enabled": False, "locked": False,
                             "frozen": False, "spins": False, "se_minutes": 32, "ese_minutes": None})

    def test_spin_speed_word_217(self):
        w = fw_words()
        for value, spins in ((0, False), (1, False), (5400, True), (0xFFFF, False)):
            w[217] = value
            self.assertEqual(ata.parse_fw_support_ata(w)["spins"], spins, value)

    def test_short_time_format(self):
        self.assertEqual(ata.parse_fw_support_ata(fw_words(w89=0x0005))["se_minutes"], 10)

    def test_frozen_and_locked(self):
        p = ata.parse_fw_support_ata(fw_words(w128=0x0006))
        self.assertEqual((p["se"], p["locked"], p["security_enabled"]), (False, True, True))
        self.assertTrue(ata.parse_fw_support_ata(fw_words(w128=0x0008))["frozen"])

    def test_no_security(self):
        p = ata.parse_fw_support_ata(fw_words(w82=0, w128=0x0021))
        self.assertFalse(p["se"] or p["ese"])

    def test_sanitize_bits_need_feature_set(self):
        p = ata.parse_fw_support_ata(fw_words(w59=0xE000))  # bit 12 (sanitize feature set) missing
        self.assertFalse(p["san_be"] or p["san_ce"] or p["san_ow"])


class ParseTest(unittest.TestCase):
    def test_hpa_detected(self):
        self.assertEqual(ata.parse_hdparm_n(fx("hdparm-N-hpa.txt")), {"current": 976771055, "native": 976773168, "hpa": True})

    def test_no_hpa(self):
        self.assertEqual(ata.parse_hdparm_n(fx("hdparm-N-nohpa.txt"))["hpa"], False)

    def test_newer_hdparm_wording(self):
        self.assertEqual(ata.parse_hdparm_n(fx("hdparm-N-ama.txt")), {"current": 500118192, "native": 500118192, "hpa": False})

    def test_hdparm_garbage(self):
        self.assertIsNone(ata.parse_hdparm_n("bad output"))
        self.assertIsNone(ata.parse_dco("bad output"))

    def test_dco_real_max(self):
        self.assertEqual(ata.parse_dco(fx("hdparm-dco.txt")), {"real_max": 976773168})

    def test_password_locked(self):
        self.assertEqual(ata.ata_passwords(words_with(0x0007)), {"user_password_set": True, "locked": True, "master_level": "high"})

    def test_master_maximum(self):
        self.assertEqual(ata.ata_passwords(words_with(0x0102))["master_level"], "maximum")

    def test_no_password(self):
        self.assertEqual(ata.ata_passwords(words_with(0x0001))["user_password_set"], False)

    def test_security_not_supported(self):
        self.assertIsNone(ata.ata_passwords(words_with(0, w82=0)))

    def test_smart_worn(self):
        self.assertEqual(ata.parse_smart(json.loads(fx("smart-a-sata-worn.json"))),
                         {"health_passed": False, "remapped": 12, "pending": 3, "temperature_c": 41})

    def test_smart_ok(self):
        self.assertEqual(ata.parse_smart(json.loads(fx("smart-a-sata-ok.json"))),
                         {"health_passed": True, "remapped": 0, "temperature_c": 33})

    def test_nvme_smart(self):
        self.assertEqual(ata.parse_smart(json.loads(fx("smart-a-nvme.json"))),
                         {"health_passed": True, "temperature_c": 38, "available_spare_pct": 100, "percent_used": 7})


class RealReadingsTest(unittest.TestCase):
    """Outputs recorded on a real Dell Inspiron 3585 (fixtures/real/dell-inspiron-3585/README.md)."""
    R = "real/dell-inspiron-3585/"

    def test_usb_bridge_nonsense_is_not_a_hidden_area(self):
        # hdparm exits 0 but prints "0/1, HPA is enabled" through a USB bridge: must not raise a hidden-area warning
        self.assertIsNone(ata.parse_hdparm_n(fx(self.R + "sda-hdparm-N.txt")))
        self.assertIsNone(ata.parse_dco(fx(self.R + "sda-hdparm-dco.txt")))

    def test_usb_bridge_extras_are_unknown(self):
        out = ata.sata_extras(Sys("/nonexistent-test-root"), "sda", runner({"hdparm -N /dev/sda": fx(self.R + "sda-hdparm-N.txt"),
                                                                     "hdparm --dco-identify /dev/sda": fx(self.R + "sda-hdparm-dco.txt")}))
        self.assertEqual(out["hpa"], {"value": None, "unknown": "unrecognised hdparm output"})
        self.assertEqual(out["dco"], {"value": None, "unknown": "unrecognised hdparm output"})

    def test_real_nvme_health(self):
        self.assertEqual(ata.parse_smart(json.loads(fx(self.R + "nvme0n1-smart-a.json"))),
                         {"health_passed": True, "temperature_c": 33, "available_spare_pct": 92, "percent_used": 1})


class ExtrasTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Sys(self.tmp.name)  # empty tree: ATA identify not findable

    def tearDown(self):
        self.tmp.cleanup()

    def test_dco_hides_space(self):
        out = ata.sata_extras(self.s, "sda", runner({"hdparm -N /dev/sda": fx("hdparm-N-dcolimited.txt"),
                                                     "hdparm --dco-identify /dev/sda": fx("hdparm-dco.txt")}))
        self.assertEqual(out["dco"]["value"], {"real_max": 976773168, "hidden_sectors": 2113})
        self.assertEqual(out["dco"]["source"], "hdparm --dco-identify")
        self.assertFalse(out["hpa"]["value"]["hpa"])

    def test_hpa_and_health(self):
        out = ata.sata_extras(self.s, "sda", runner({"hdparm -N /dev/sda": fx("hdparm-N-hpa.txt"),
                                                     "smartctl -a -j /dev/sda": fx("smart-a-sata-worn.json")}))
        self.assertTrue(out["hpa"]["value"]["hpa"])
        self.assertEqual(out["health"]["value"]["remapped"], 12)

    def test_tool_missing(self):
        out = ata.sata_extras(self.s, "sda", runner({}))
        for k in ("hpa", "dco", "health"):
            self.assertEqual(out[k], {"value": None, "unknown": "tool not on this stick"}, k)
        self.assertIsNone(out["passwords"]["value"])
        self.assertTrue(out["passwords"]["unknown"])

    def test_garbage_is_unknown(self):
        out = ata.sata_extras(self.s, "sda", runner({"hdparm -N /dev/sda": "bad output", "smartctl -a -j /dev/sda": "{not json"}))
        self.assertEqual(out["hpa"], {"value": None, "unknown": "unrecognised hdparm output"})
        self.assertEqual(out["health"], {"value": None, "unknown": "unrecognised smartctl output"})


if __name__ == "__main__":
    unittest.main()
