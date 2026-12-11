"""NVMe areas, self-encrypting drive state, eMMC. Run from eraser/: python3 -m unittest discover -s tests"""
import json
import struct
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_eraser import nvme_sed  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
REAL = "real/dell-inspiron-3585/"
UNKNOWN_BOOT = {"value": None, "unknown": "Could not check for NVMe boot partitions: tool not on this stick"}
REGS_BLOCKED = "exit 1: get-property: Operation not permitted"   # real Dell, Secure Boot on


def level0(*features):
    """TCG Level 0 Discovery answer: 48-byte header (first 4 bytes = length after them), then features."""
    body = b"".join(struct.pack(">HBB", code, 0x10, len(data)) + data for code, data in features)
    return struct.pack(">I", 44 + len(body)) + bytes(44) + body


def recv_out(raw):
    """What nvme-cli 2.13 security-recv --raw-binary prints: a text line, then the bytes (decoded as allowlist does)."""
    return "NVME Security Receive Command Success\n" + raw.decode("latin-1")


def boot_log(bpsz):
    return (bytes([0x15, 0, 0, 0]) + struct.pack("<I", bpsz) + bytes(8)).decode("latin-1")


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
        out = nvme_sed.nvme_extras("nvme0n1", runner({"nvme show-regs /dev/nvme0 -o json": (None, REGS_BLOCKED)}), ["nvme0n1"])
        self.assertEqual(out["boot_partitions"], UNKNOWN_BOOT)

    def boot_via_log(self, answer):
        return nvme_sed.nvme_extras("nvme0n1", runner({"nvme show-regs /dev/nvme0 -o json": (None, REGS_BLOCKED),
                                                       "nvme get-log /dev/nvme0 --log-id=21 --log-len=16 --raw-binary": answer}),
                                    ["nvme0n1"])["boot_partitions"]

    def test_boot_log_invalid_means_none(self):
        """A drive without boot partitions has no boot-partition log: it answers Invalid Log Page."""
        b = self.boot_via_log((None, "exit 1: NVMe status: Invalid Log Page: The log page indicated is invalid(0x109)"))
        self.assertEqual(b, {"value": {"boot_partitions": False}, "source": "nvme get-log 0x15"})

    def test_boot_log_present(self):
        b = self.boot_via_log(boot_log(2))   # BPSZ 2 x 128 KiB
        self.assertEqual(b, {"value": {"boot_partitions": True, "size_kib": 256}, "source": "nvme get-log 0x15"})

    def test_boot_log_zero_size_is_none(self):
        self.assertFalse(self.boot_via_log(boot_log(0))["value"]["boot_partitions"])

    def test_boot_log_other_failure_unknown(self):
        b = self.boot_via_log((None, "exit 1: Operation not permitted"))
        self.assertEqual(b["unknown"], "Could not check for NVMe boot partitions: exit 1: Operation not permitted")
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

    def test_level0_opal2_unlocked(self):
        raw = level0((0x0001, bytes(12)), (0x0002, bytes([0x0B]) + bytes(11)), (0x0203, bytes(16)))  # locking on, not locked
        self.assertEqual(nvme_sed.parse_level0(raw), {"tcg": "opal2", "locking_enabled": True, "locked": False,
                                                      "mbr_shadow": False})

    def test_level0_locked_mbr_blocksid(self):
        raw = level0((0x0002, bytes([0x17]) + bytes(11)), (0x0203, bytes(16)), (0x0402, bytes([0x02]) + bytes(11)))
        self.assertEqual(nvme_sed.parse_level0(raw), {"tcg": "opal2", "locking_enabled": True, "locked": True,
                                                      "mbr_shadow": True, "block_sid": True})

    def test_level0_empty_is_none(self):
        self.assertEqual(nvme_sed.parse_level0(level0()), {"tcg": "none"})
        self.assertIsNone(nvme_sed.parse_level0(b"\0" * 10))

    def test_nvme_uses_security_recv(self):
        cmd = "nvme security-recv /dev/nvme0 --secp=1 --spsp=1 --size=2048 --al=2048 --raw-binary"
        out = nvme_sed.sed_extras("nvme0n1", runner({cmd: recv_out(level0((0x0203, bytes(16))))}))
        self.assertEqual(out, {"value": {"tcg": "opal2"}, "source": "TCG discovery (nvme security-recv)"})

    def test_nvme_without_security_commands_is_none(self):
        cmd = "nvme security-recv /dev/nvme0 --secp=1 --spsp=1 --size=2048 --al=2048 --raw-binary"
        out = nvme_sed.sed_extras("nvme0n1", runner({cmd: (None, "exit 1: NVMe status: Invalid Command Opcode(0x1)")}))
        self.assertEqual(out["value"], {"tcg": "none"})

    def test_sedutil_136_plain(self):
        """Real Dell: sedutil-cli crashed (exit 136 = killed by a floating-point error)."""
        out = nvme_sed.sed_extras("sda", runner({"sedutil-cli --query /dev/sda": (None, "exit 136: no message")}))
        self.assertEqual(out["unknown"], "the self-encryption check program crashed on this drive")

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
