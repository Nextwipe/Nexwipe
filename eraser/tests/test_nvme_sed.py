"""NVMe areas, self-encrypting drive state, eMMC. Run from eraser/: python3 -m unittest discover -s tests"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_eraser import nvme_sed  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
REAL = "real/dell-inspiron-3585/"
UNKNOWN_BOOT = {"value": None, "unknown": "boot partition presence unknown — may hold system data"}


def fx(name):
    with open(os.path.join(FIX, name)) as f:
        return f.read()


def runner(outputs):
    """Fake allowlist.run. outputs: argv string -> stdout, or (None, reason) for a failed command."""
    def run(argv):
        out = outputs.get(" ".join(argv), (None, "tool not on this stick"))
        return ("", out[1]) if isinstance(out, tuple) else (out, None)
    return run


class FirmwareSupportTest(unittest.TestCase):
    """Which built-in erase commands an NVMe drive has (read-only, from nvme id-ctrl)."""

    def test_dell_nvme_support(self):
        p = nvme_sed.parse_fw_support_nvme(json.loads(fx(REAL + "nvme0-id-ctrl.json")))
        self.assertEqual(p, {"nf_ude": True, "nf_ce": False, "san_be": False, "san_ce": False, "san_ow": False,
                             "se": False, "ese": False, "tcg_ce": False, "format_all_namespaces": True})

    def test_nvme_full_support(self):
        p = nvme_sed.parse_fw_support_nvme(json.loads(fx("nvme-id-ctrl-full.json")))  # oacs 15, fna 4, sanicap 3
        self.assertEqual({k: p[k] for k in ("nf_ude", "nf_ce", "san_ce", "san_be", "san_ow", "format_all_namespaces")},
                         {"nf_ude": True, "nf_ce": True, "san_ce": True, "san_be": True, "san_ow": False,
                          "format_all_namespaces": False})

    def test_crypto_format_needs_format(self):
        p = nvme_sed.parse_fw_support_nvme({"oacs": 0, "fna": 4, "sanicap": 0})
        self.assertEqual((p["nf_ude"], p["nf_ce"]), (False, False))

    def test_garbage_is_none(self):
        self.assertIsNone(nvme_sed.parse_fw_support_nvme({"oacs": "x"}))

    def test_extras_carry_support(self):
        out = nvme_sed.nvme_extras("nvme0n1", runner({"nvme id-ctrl /dev/nvme0 -o json": fx(REAL + "nvme0-id-ctrl.json")}), ["nvme0n1"])
        self.assertEqual(out["firmware_support"]["source"], "nvme id-ctrl")
        self.assertTrue(out["firmware_support"]["value"]["nf_ude"])

    def test_extras_unknown_when_unreadable(self):
        out = nvme_sed.nvme_extras("nvme0n1", runner({}), ["nvme0n1"])
        self.assertIsNone(out["firmware_support"]["value"])
        self.assertTrue(out["firmware_support"]["unknown"])


class IdCtrlTest(unittest.TestCase):
    def test_unallocated_space(self):
        self.assertEqual(nvme_sed.parse_id_ctrl(json.loads(fx("nvme-id-ctrl-full.json")))["unallocated_bytes"], 256060514304)

    def test_rpmb_and_wp(self):
        p = nvme_sed.parse_id_ctrl(json.loads(fx("nvme-id-ctrl-full.json")))
        self.assertEqual((p["rpmb_units"], p["write_protect_supported"], p["namespace_count"]), (1, True, 4))

    def test_real_dell_ssd_has_no_special_areas(self):
        p = nvme_sed.parse_id_ctrl(json.loads(fx(REAL + "nvme0-id-ctrl.json")))
        self.assertEqual(p, {"unallocated_bytes": 0, "rpmb_units": 0, "namespace_count": 1, "write_protect_supported": False})

    def test_nvme_garbage(self):
        self.assertIsNone(nvme_sed.parse_id_ctrl({"error": "x"}))


class NamespaceTest(unittest.TestCase):
    def test_detached_namespace(self):
        run = runner({"nvme list-ns /dev/nvme0 -o json": fx("nvme-list-ns-attached.json"),
                      "nvme list-ns /dev/nvme0 -a -o json": fx("nvme-list-ns-allocated.json")})
        ns = nvme_sed.namespaces("nvme0", ["nvme0n1"], run)["value"]
        self.assertEqual((ns["attached"], ns["allocated"], ns["detached"]), ([1], [1, 2], [2]))

    def test_namespace_without_block_device(self):
        run = runner({"nvme list-ns /dev/nvme0 -o json": fx("nvme-list-ns-allocated.json"),
                      "nvme list-ns /dev/nvme0 -a -o json": fx("nvme-list-ns-allocated.json")})
        self.assertEqual(nvme_sed.namespaces("nvme0", ["nvme0n1"], run)["value"]["attached_without_block_device"], [2])

    def test_real_drive_rejects_allocated_listing(self):
        # Real Dell SSD: "list-ns -a" exits 1 with an error; attached list still known, detached unknown
        run = runner({"nvme list-ns /dev/nvme0 -o json": fx(REAL + "nvme0-list-ns.json"),
                      "nvme list-ns /dev/nvme0 -a -o json": (None, "exit 1: no message")})
        ns = nvme_sed.namespaces("nvme0", ["nvme0n1"], run)["value"]
        self.assertEqual(ns["attached"], [1])
        self.assertEqual(ns["attached_without_block_device"], [])
        self.assertEqual(ns["detached"], {"value": None, "unknown": "drive did not list allocated namespaces (exit 1: no message)"})


class BootAndWriteProtectTest(unittest.TestCase):
    def test_boot_partitions_present(self):
        self.assertEqual(nvme_sed.parse_regs(json.loads(fx("nvme-show-regs-bps.json"))), {"boot_partitions": True})

    def test_boot_partitions_unknown_when_regs_fail(self):
        # Real Dell: registers blocked under Secure Boot ("get-property: Operation not permitted", exit 1)
        out = nvme_sed.nvme_extras("nvme0n1", runner({"nvme show-regs /dev/nvme0 -o json": (None, "exit 1: no message")}), ["nvme0n1"])
        self.assertEqual(out["boot_partitions"], UNKNOWN_BOOT)
        self.assertIsNone(nvme_sed.parse_regs(json.loads(fx(REAL + "nvme0-show-regs.json"))))

    def test_write_protect_not_supported_skips_query(self):
        calls = []
        base = runner({"nvme id-ctrl /dev/nvme0 -o json": fx(REAL + "nvme0-id-ctrl.json")})
        out = nvme_sed.nvme_extras("nvme0n1", lambda a: calls.append(" ".join(a)) or base(a), ["nvme0n1"])
        self.assertEqual(out["write_protect"], {"value": {"supported": False}, "source": "nvme id-ctrl"})
        self.assertFalse([c for c in calls if "get-feature" in c])

    def test_write_protect_tool_crash_is_unknown(self):
        # Real Dell: nvme-cli get-feature 0x84 crashed (exit 139)
        out = nvme_sed.nvme_extras("nvme0n1", runner({"nvme id-ctrl /dev/nvme0 -o json": fx("nvme-id-ctrl-full.json"),
                                                      "nvme get-feature /dev/nvme0n1 -f 0x84 -o json": (None, "exit 139: no message")}), ["nvme0n1"])
        self.assertEqual(out["write_protect"], {"value": None, "unknown": "exit 139: no message"})

    def test_areas_from_id_ctrl(self):
        out = nvme_sed.nvme_extras("nvme0n1", runner({"nvme id-ctrl /dev/nvme0 -o json": fx("nvme-id-ctrl-full.json")}), ["nvme0n1"])
        self.assertEqual(out["areas"]["value"]["unallocated_bytes"], 256060514304)
        self.assertEqual(out["areas"]["source"], "nvme id-ctrl")

    def test_everything_unknown_without_tool(self):
        out = nvme_sed.nvme_extras("nvme0n1", runner({}), ["nvme0n1"])
        self.assertEqual(out["areas"], {"value": None, "unknown": "tool not on this stick"})
        self.assertEqual(out["boot_partitions"], UNKNOWN_BOOT)


class SedTest(unittest.TestCase):
    def test_opal_locked(self):
        p = nvme_sed.parse_sedutil(fx("sedutil-query-opal-locked.txt"))
        self.assertEqual(p, {"tcg": "opal2", "locking_enabled": True, "locked": True, "mbr_shadow": False})

    def test_opal_mbr(self):
        p = nvme_sed.parse_sedutil(fx("sedutil-query-opal-mbr.txt"))
        self.assertEqual((p["locked"], p["mbr_shadow"]), (False, True))

    def test_enterprise_block_sid(self):
        p = nvme_sed.parse_sedutil(fx("sedutil-query-enterprise.txt"))
        self.assertEqual((p["tcg"], p["block_sid"], p["locking_enabled"]), ("enterprise", True, False))

    def test_no_tcg(self):
        self.assertEqual(nvme_sed.parse_sedutil(fx("sedutil-query-none.txt")), {"tcg": "none"})

    def test_sed_garbage(self):
        self.assertIsNone(nvme_sed.parse_sedutil("bad output"))
        self.assertEqual(nvme_sed.sed_extras("sda", runner({"sedutil-cli --query /dev/sda": "bad output"})),
                         {"value": None, "unknown": "unrecognised sedutil output"})

    def test_sed_tool_missing(self):
        self.assertEqual(nvme_sed.sed_extras("sda", runner({})), {"value": None, "unknown": "tool not on this stick"})


class EmmcTest(unittest.TestCase):
    def test_emmc_rpmb(self):
        out = nvme_sed.emmc_extras("mmcblk0", runner({"mmc extcsd read /dev/mmcblk0": fx("mmc-extcsd.txt")}))
        self.assertEqual(out, {"value": {"rpmb_bytes": 4194304}, "source": "mmc extcsd"})

    def test_emmc_garbage(self):
        self.assertEqual(nvme_sed.emmc_extras("mmcblk0", runner({"mmc extcsd read /dev/mmcblk0": "x"})),
                         {"value": None, "unknown": "unrecognised mmc output"})


if __name__ == "__main__":
    unittest.main()
