"""Full detection report with plain-language warnings. Run from eraser/: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from nw_eraser import allowlist, report  # noqa: E402
from fake_laptop import build, w  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
REAL = "real/dell-inspiron-3585/"


def fx(name):
    with open(os.path.join(FIX, name)) as f:
        return f.read()


def runner(outputs=None, failures=None):
    """Fake allowlist.run that also proves every command the report runs is allow-listed."""
    outputs, failures = outputs or {}, failures or {}

    def run(argv):
        allowlist.check(argv)
        key = " ".join(argv)
        if key in failures:
            return "", failures[key]
        return (outputs[key], None) if key in outputs else ("", "tool not on this stick")
    return run


SATA_HPA = {"hdparm -N /dev/sda": fx("hdparm-N-hpa.txt"), "smartctl -a -j /dev/sda": fx("smart-a-sata-worn.json")}


def codes(ws):
    return [x["code"] for x in ws]


def all_codes(r):
    return codes(r["machine_warnings"]) + [c for d in r["drives"] for c in codes(d["warnings"])]


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.seen = set()

    def tearDown(self):
        self.tmp.cleanup()

    def detect(self, run=None):
        r = report.detect_all(self.root, run or runner())
        self.seen.update(all_codes(r))
        for c in all_codes(r):
            self.assertIn(c, report.WARNINGS, f"warning code {c} has no plain-language text")
        return r

    def test_nvme_and_sata_cards(self):
        build(self.root)
        r = self.detect(runner(SATA_HPA))
        self.assertEqual([d["name"] for d in r["drives"]], ["nvme0n1", "sda"])
        self.assertEqual([d["kind"] for d in r["drives"]], ["NVMe SSD", "SATA SSD"])
        self.assertEqual([d["id"] for d in r["drives"]], ["d1", "d2"])
        sda = r["drives"][1]
        self.assertIn("hpa", codes(sda["warnings"]))
        self.assertIn("health_failed", codes(sda["warnings"]))
        self.assertIn("pending_sectors", codes(sda["warnings"]))
        self.assertEqual(sda["health"]["value"]["remapped"], 12)
        self.assertNotIn("4C530001234567", [d.get("serial") for d in r["drives"]])  # boot stick never listed

    def test_warning_text_is_plain_language(self):
        build(self.root)
        sda = self.detect(runner(SATA_HPA))["drives"][1]
        hpa = next(x for x in sda["warnings"] if x["code"] == "hpa")
        self.assertEqual(hpa["level"], "warn")
        self.assertIn("hidden", hpa["text"].lower())

    def test_most_serious_warnings_first(self):
        build(self.root, raid=True, other_usb=True)
        r = self.detect(runner(dict(SATA_HPA, **{"sedutil-cli --query /dev/sda": fx("sedutil-query-opal-locked.txt")})))
        order = {"block": 0, "warn": 1, "info": 2}
        for ws in [r["machine_warnings"]] + [d["warnings"] for d in r["drives"]]:
            levels = [order[x["level"]] for x in ws]
            self.assertEqual(levels, sorted(levels))
        self.assertEqual(r["drives"][1]["warnings"][0]["code"], "tcg_locked")

    def test_only_boot_stick(self):
        build(self.root, nvme=False, sata=False)
        r = self.detect()
        self.assertEqual(r["drives"], [])
        self.assertEqual(r["hidden_removable"], [])
        self.assertIn("no_internal_drives", codes(r["machine_warnings"]))

    def test_boot_stick_found_after_toram(self):
        # toram lets go of the live medium; the stick's own NW-ERASER section stays mounted read-only.
        build(self.root, nvme=False, sata=False, boot_mount="/var/lib/nweraser")
        # toram moves a tmpfs copy onto /run/live/medium (device 0:NN); it comes first in mountinfo
        mi = os.path.join(self.root, "proc/self/mountinfo")
        with open(mi) as f:
            lines = f.read().splitlines(True)
        with open(mi, "w") as f:
            f.write(lines[0] + "25 22 0:30 / /run/live/medium ro - tmpfs tmpfs ro\n" + "".join(lines[1:]))
        r = self.detect()
        self.assertEqual(r["hidden_removable"], [])
        self.assertNotIn("boot_medium_not_identified", codes(r["machine_warnings"]))

    def _mmc(self, card_type):
        from fake_laptop import disk
        m = "/sys/devices/pci0000:00/0000:00:1a.0/mmc_host/mmc0/mmc0:0001"
        disk(self.root, m, "mmcblk0", "179:0", 61071360, device_files={"type": card_type, "name": "DG4064", "serial": "0x0001"})
        return m

    def test_emmc_boot_areas_not_listed(self):
        build(self.root, nvme=False, sata=False)
        m = self._mmc("MMC")
        from fake_laptop import disk
        for i, n in enumerate(("mmcblk0boot0", "mmcblk0boot1", "mmcblk0rpmb")):
            disk(self.root, m, n, f"179:{8 + i}", 8192)
        r = self.detect()
        self.assertEqual([(d["name"], d["kind"]) for d in r["drives"]], [("mmcblk0", "eMMC")])

    def test_sd_card_hidden(self):
        build(self.root, nvme=False, sata=False)
        self._mmc("SD")
        r = self.detect()
        self.assertEqual(r["drives"], [])
        self.assertEqual([h["name"] for h in r["hidden_removable"]], ["mmcblk0"])

    def test_removable_hidden(self):
        build(self.root, other_usb=True)
        r = self.detect()
        self.assertNotIn("sdd", [d["name"] for d in r["drives"]])
        self.assertEqual([h["name"] for h in r["hidden_removable"]], ["sdd"])
        self.assertIn("removable_hidden", codes(r["machine_warnings"]))

    def test_rst_warning(self):
        build(self.root, raid=True)
        w_ = next(x for x in self.detect()["machine_warnings"] if x["code"] == "raid_or_vmd_controller")
        self.assertIn("AHCI", w_["text"])

    def test_low_memory(self):
        build(self.root, mem_kb=3800000)
        self.assertNotIn("low_memory", codes(self.detect()["machine_warnings"]))
        w(self.root, "/proc/meminfo", "MemTotal:       3400000 kB\n")
        self.assertIn("low_memory", codes(self.detect()["machine_warnings"]))

    def test_unknown_has_reason(self):
        build(self.root)
        r = self.detect()   # no tools at all: everything unknown

        def walk(x):
            if isinstance(x, dict):
                if "value" in x and x["value"] is None:
                    self.assertTrue(x.get("unknown"), x)
                for y in x.values():
                    walk(y)
            elif isinstance(x, list):
                for y in x:
                    walk(y)
        walk(r)
        self.assertIn("unknown_value", codes(r["drives"][0]["warnings"]))
        self.assertEqual(r["machine"]["bios_password"]["value"], None)

    def test_hybrid_model(self):
        build(self.root, nvme=False, sata_model="ST1000LX015-1U7172")
        self.assertIn("hybrid", codes(self.detect()["drives"][0]["warnings"]))

    def test_one_failing_extra_does_not_break_the_drive(self):
        build(self.root)

        def boom(argv):
            if argv[0] == "hdparm":
                raise RuntimeError("bug")
            return runner(SATA_HPA)(argv)
        r = self.detect(boom)
        self.assertEqual(len(r["drives"]), 2)
        self.assertEqual(r["drives"][1]["hpa"]["value"], None)
        self.assertEqual(r["drives"][1]["health"]["value"]["remapped"], 12)

    def test_machine_facts(self):
        build(self.root)
        m = self.detect()["machine"]
        self.assertEqual(m["memory_kb"], 16127236)
        self.assertEqual(m["tpm"]["value"], {"present": True, "version": 2})
        self.assertEqual(m["battery"]["value"], {"charge_pct": 68, "status": "Discharging", "health_pct": 43, "on_mains": False})

    def test_real_dell_report(self):
        """The Dell Inspiron 3585 readings, end to end: one healthy 128 GB SSD, boot partitions unknown."""
        build(self.root, sata=False, nvme_model="SSD 128GB")
        r = self.detect(runner({
            "nvme id-ctrl /dev/nvme0 -o json": fx(REAL + "nvme0-id-ctrl.json"),
            "nvme list-ns /dev/nvme0 -o json": fx(REAL + "nvme0-list-ns.json"),
            "smartctl -a -j /dev/nvme0n1": fx(REAL + "nvme0n1-smart-a.json")},
            failures={"nvme list-ns /dev/nvme0 -a -o json": "exit 1: no message",
                      "nvme show-regs /dev/nvme0 -o json": "exit 1: get-property: Operation not permitted"}))
        [d] = r["drives"]
        self.assertEqual((d["kind"], d["health"]["value"]["percent_used"]), ("NVMe SSD", 1))
        c = codes(d["warnings"])
        self.assertIn("nvme_boot_partitions_unknown", c)
        for bad in ("hpa", "dco", "health_failed", "nvme_unallocated", "nvme_detached_ns", "nvme_write_protect"):
            self.assertNotIn(bad, c)
        fw = d["firmware_support"]["value"]
        self.assertEqual([k for k in ("nf_ude", "nf_ce", "san_be", "san_ce", "san_ow") if fw[k]], ["nf_ude"])

    def test_every_drive_has_firmware_support(self):
        build(self.root)
        r = self.detect(runner(SATA_HPA))
        for d in r["drives"]:
            self.assertIn("firmware_support", d)


if __name__ == "__main__":
    unittest.main()
