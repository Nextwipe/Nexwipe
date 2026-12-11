"""
NVMe areas where data may remain, self-encrypting drive (TCG) state and eMMC RPMB — read-only.

Every value is v(value, source) or unknown(reason). Lessons from a real Dell Inspiron 3585 (tests/fixtures/real/):
some drives reject "list all allocated namespaces", Secure Boot blocks reading controller registers, and nvme-cli
can crash on the write-protect query — each becomes "unknown", never a guess.
"""
from __future__ import annotations

import json
import re
import struct
from typing import Optional

from .ata import unknown, v

BOOT_UNKNOWN = "Could not check for NVMe boot partitions"


def _json(raw: str) -> Optional[dict]:
    try:
        js = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return js if isinstance(js, dict) and "error" not in js else None


# ------------------------------------------------------------------ NVMe
def parse_id_ctrl(js: dict) -> Optional[dict]:
    try:
        return {"unallocated_bytes": int(js["unvmcap"]), "rpmb_units": int(js["rpmbs"]) & 0x7,
                "namespace_count": int(js["nn"]), "write_protect_supported": bool(int(js["nwpc"]) & 0x1)}
    except (KeyError, TypeError, ValueError):
        return None


def parse_fw_support_nvme(js: dict) -> Optional[dict]:
    """Built-in erase commands (read-only check): OACS bit 1 Format; FNA bit 2 crypto Format, bit 0 Format hits every
    namespace; SANICAP bit 0 crypto, bit 1 block, bit 2 overwrite. TCG crypto erase stays off until a lab drive proves it."""
    try:
        oacs, fna, sani = int(js["oacs"]), int(js["fna"]), int(js["sanicap"])
    except (KeyError, TypeError, ValueError):
        return None
    fmt = bool(oacs & 0x2)
    return {"nf_ude": fmt, "nf_ce": fmt and bool(fna & 0x4), "san_be": bool(sani & 0x2), "san_ce": bool(sani & 0x1),
            "san_ow": bool(sani & 0x4), "se": False, "ese": False, "tcg_ce": False,
            "format_all_namespaces": bool(fna & 0x1)}


def parse_regs(js: Optional[dict]) -> Optional[dict]:
    """Controller CAP register bit 45 (BPS): boot partitions supported."""
    if not js or "cap" not in js:
        return None
    try:
        return {"boot_partitions": bool(int(js["cap"]) >> 45 & 1)}
    except (TypeError, ValueError):
        return None


def boot_from_log(ctrl: str, run) -> dict:
    """Second way to ask, used when Secure Boot blocks register reads (real Dell): the Boot Partition log (0x15),
    an ordinary admin command. Bytes 4-7 BPINFO, bits 14:0 = size in 128 KiB units. A drive without boot partitions
    has no such log and answers Invalid Log Page / Invalid Field."""
    raw, why = run(["nvme", "get-log", f"/dev/{ctrl}", "--log-id=21", "--log-len=16", "--raw-binary"])
    if why:
        if re.search(r"invalid.?(log.?page|field)", why, re.I):
            return v({"boot_partitions": False}, "nvme get-log 0x15")
        return unknown(f"{BOOT_UNKNOWN}: {why}")
    data = raw.encode("latin-1")
    if len(data) < 8 or data[0] != 0x15:
        return unknown(f"{BOOT_UNKNOWN}: unrecognised answer")
    units = struct.unpack_from("<I", data, 4)[0] & 0x7FFF
    return v({"boot_partitions": True, "size_kib": units * 128} if units else {"boot_partitions": False},
             "nvme get-log 0x15")


def _nsids(js: Optional[dict]) -> Optional[list]:
    if not js or not isinstance(js.get("nsid_list"), list):
        return None
    return sorted(int(n["nsid"]) for n in js["nsid_list"])


def namespaces(ctrl: str, block_devs: list, run) -> dict:
    raw, why = run(["nvme", "list-ns", f"/dev/{ctrl}", "-o", "json"])
    attached = None if why else _nsids(_json(raw))
    if attached is None:
        return unknown(why or "unrecognised nvme output")
    out: dict = {"attached": attached,
                 "attached_without_block_device": [n for n in attached if f"{ctrl}n{n}" not in block_devs]}
    raw, why = run(["nvme", "list-ns", f"/dev/{ctrl}", "-a", "-o", "json"])
    allocated = None if why else _nsids(_json(raw))
    if allocated is None:
        out["allocated"] = out["detached"] = unknown(f"drive did not list allocated namespaces ({why or 'unrecognised output'})")
    else:
        out["allocated"] = allocated
        out["detached"] = [n for n in allocated if n not in attached]
    return v(out, "nvme list-ns")


def nvme_extras(disk: str, run, block_devs: list) -> dict:
    ctrl = re.sub(r"n\d+$", "", disk)
    raw, why = run(["nvme", "id-ctrl", f"/dev/{ctrl}", "-o", "json"])
    areas = None if why else parse_id_ctrl(_json(raw) or {})
    out = {"areas": v(areas, "nvme id-ctrl") if areas else unknown(why or "unrecognised nvme output")}
    fw = None if why else parse_fw_support_nvme(_json(raw) or {})
    out["firmware_support"] = v(fw, "nvme id-ctrl") if fw else unknown(why or "unrecognised nvme output")
    out["namespaces"] = namespaces(ctrl, block_devs, run)

    raw, why = run(["nvme", "show-regs", f"/dev/{ctrl}", "-o", "json"])
    regs = None if why else parse_regs(_json(raw))
    out["boot_partitions"] = v(regs, "nvme show-regs") if regs else boot_from_log(ctrl, run)

    if not areas:
        out["write_protect"] = unknown("controller identify not readable")
    elif not areas["write_protect_supported"]:
        out["write_protect"] = v({"supported": False}, "nvme id-ctrl")
    else:
        raw, why = run(["nvme", "get-feature", f"/dev/{disk}", "-f", "0x84", "-o", "json"])
        js = None if why else _json(raw)
        state = None if js is None else js.get("result", js.get("value"))   # output shape: confirm in lab
        out["write_protect"] = (unknown(why or "unrecognised nvme output") if state is None
                                else v({"supported": True, "protected": int(state) != 0}, "nvme get-feature 0x84"))
    return out


# ------------------------------------------------------------------ self-encrypting drives (TCG)
# Level 0 discovery feature codes as printed by sedutil-cli --query. Opalite/Pyrite/Ruby/Block SID: confirm in lab.
_TCG = [("0x0203", "opal2"), ("0x0200", "opal1"), ("0x0100", "enterprise"), ("0x0301", "opalite"),
        ("0x0302", "pyrite"), ("0x0303", "pyrite"), ("0x0304", "ruby")]


def _yn(text: str, key: str) -> Optional[bool]:
    m = re.search(rf"\b{key}\s*=\s*([YN])\b", text)
    return None if not m else m.group(1) == "Y"


def parse_sedutil(text: str) -> Optional[dict]:
    text = text or ""
    if re.search(r"is NOT OPAL|not an? OPAL", text, re.I):
        return {"tcg": "none"}
    tcg = next((name for code, name in _TCG if code in text), None)
    if tcg is None:
        return None
    out: dict = {"tcg": tcg}
    for key, name in (("LockingEnabled", "locking_enabled"), ("Locked", "locked"), ("MBREnabled", "mbr_shadow")):
        val = _yn(text, key)
        if val is not None:
            out[name] = val
    if "0x0402" in text:
        out["block_sid"] = bool(_yn(text, "SID Blocked State"))
    return out


_TCG_CODES = {code: name for code, name in [(int(c, 16), n) for c, n in _TCG]}


def parse_level0(raw: bytes) -> Optional[dict]:
    """TCG Level 0 Discovery: 48-byte header (bytes 0-3 = length after them), then features (code u16, version,
    length). Locking feature 0x0002 byte 4: bit 1 enabled, bit 2 locked, bit 4 MBR shadow enabled. Block SID 0x0402
    byte 4 bit 1. Same output as parse_sedutil."""
    if len(raw) < 48:
        return None
    end, pos, out, flags = min(len(raw), 4 + struct.unpack_from(">I", raw)[0]), 48, {}, {}
    while pos + 4 <= end:
        code, _, n = struct.unpack_from(">HBB", raw, pos)
        data = raw[pos + 4:pos + 4 + n]
        if code in _TCG_CODES and "tcg" not in out:
            out["tcg"] = _TCG_CODES[code]
        elif code == 0x0002 and data:
            flags.update(locking_enabled=bool(data[0] & 0x02), locked=bool(data[0] & 0x04), mbr_shadow=bool(data[0] & 0x10))
        elif code == 0x0402 and data:
            flags["block_sid"] = bool(data[0] & 0x02)
        pos += 4 + n
    return {"tcg": out["tcg"], **flags} if out else {"tcg": "none"}


def sed_extras(disk: str, run) -> dict:
    """NVMe: TCG discovery read directly (sedutil-cli crashed on the real Dell). SATA: sedutil-cli."""
    if disk.startswith("nvme"):
        ctrl = re.sub(r"n\d+$", "", disk)
        raw, why = run(["nvme", "security-recv", f"/dev/{ctrl}", "--secp=1", "--spsp=1", "--size=2048", "--al=2048",
                        "--raw-binary"])
        if why:  # a drive without security commands answers Invalid Opcode / Field: no self-encryption
            return v({"tcg": "none"}, "nvme security-recv") if re.search(r"invalid", why, re.I) else unknown(why)
        data = raw.encode("latin-1")
        data = data.split(b"Success\n", 1)[1] if data.startswith(b"NVME Security Receive") else data
        p = parse_level0(data)
        return v(p, "TCG discovery (nvme security-recv)") if p else unknown("unrecognised self-encryption answer")
    raw, why = run(["sedutil-cli", "--query", f"/dev/{disk}"])
    if why:
        return unknown("the self-encryption check program crashed on this drive" if why.startswith("exit 136") else why)
    p = parse_sedutil(raw)
    return v(p, "sedutil-cli --query") if p else unknown("unrecognised sedutil output")


# ------------------------------------------------------------------ eMMC
def emmc_extras(disk: str, run) -> dict:
    raw, why = run(["mmc", "extcsd", "read", f"/dev/{disk}"])
    if why:
        return unknown(why)
    m = re.search(r"RPMB_SIZE_MULT\]:\s*0x([0-9a-fA-F]+)", raw or "")
    return v({"rpmb_bytes": int(m.group(1), 16) * 128 * 1024}, "mmc extcsd") if m else unknown("unrecognised mmc output")
