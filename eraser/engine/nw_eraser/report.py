"""
Full detection report: the frozen station discovery + the eraser's extra read-only checks + machine checks,
with every warning in plain language. This is what the laptop screen shows. Nothing here can erase.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass

from . import VERSION, allowlist, ata, nvme_sed
from .ata import unknown, v
from .vendored import discovery

LOW_MEMORY_KB = 3_500_000   # a 4 GB laptop reports ~3.8 GB after firmware reservations

# code -> (level, plain-language text). level: info | warn | block (blocks erasure until fixed)
WARNINGS = {
    # drive
    "ata_security_frozen": ("warn", "Freeze lock is on: the laptop locked this drive's built-in erase commands at start-up. Unlocking comes in part 2."),
    "ata_security_locked": ("block", "This drive is locked with a password. It cannot be erased until the password is entered."),
    "password_set": ("warn", "A drive password is set. Built-in erase commands may need it."),
    "hpa": ("warn", "Hidden area (HPA): part of this drive is hidden from normal use. Data there survives a normal wipe."),
    "dco": ("warn", "Hidden area (DCO): the drive's size has been reduced at factory level. Data there survives a normal wipe."),
    "health_failed": ("warn", "The drive's own health check FAILED. It may fail during erasure."),
    "pending_sectors": ("warn", "Some sectors are unreadable and waiting to be replaced. Erasure may report errors."),
    "remapped_sectors": ("info", "Some worn sectors were replaced by spares. Old data can remain in replaced sectors."),
    "tcg_locked": ("block", "Self-encrypting drive is locked. It must be unlocked (password or PSID) before erasure."),
    "tcg_password": ("warn", "Self-encrypting drive has a password set. Its encryption-based erase needs unlocking."),
    "tcg_crypto_not_supported": ("info", "Self-encrypting drive type (Opalite/Pyrite/Ruby) detected; encryption-based erase for it is planned, not built."),
    "mbr_shadow": ("warn", "Self-encrypting drive has a hidden start-up area (Shadow MBR)."),
    "block_sid": ("warn", "Block SID is on: the laptop blocks changes to this drive's encryption settings until restarted."),
    "nvme_unallocated": ("warn", "Part of this NVMe drive is not given to any section (unallocated). Data there survives a normal wipe."),
    "nvme_detached_ns": ("warn", "This NVMe drive has sections the laptop cannot see (detached namespaces). They may hold data."),
    "nvme_ns_no_block": ("warn", "This NVMe drive has a section without a visible disk. It may hold data."),
    "nvme_boot_partitions": ("info", "NVMe boot partitions exist outside normal storage. The report will say whether they are empty."),
    "nvme_boot_partitions_unknown": ("info", "Could not check whether this NVMe drive has boot partitions. They may hold system data."),
    "nvme_rpmb": ("info", "Protected memory area (RPMB) present. It cannot be erased and is not for user data."),
    "nvme_write_protect": ("block", "This NVMe section is write-protected. It cannot be erased."),
    "emmc": ("info", "Soldered eMMC storage chip."),
    "hybrid": ("warn", "Hybrid drive (disk with a flash cache). The cache may keep old data."),
    "drive_serial_missing": ("warn", "The drive did not report a serial number."),
    "drive_model_missing": ("info", "The drive did not report a model name."),
    "unsupported_storage": ("warn", "This kind of storage connection is not supported yet."),
    "drive_capabilities_unknown": ("info", "Could not read which built-in erase commands this drive supports."),
    "unknown_value": ("info", "Some details could not be read."),   # text replaced per value
    # machine
    "low_memory": ("warn", "Less than 4 GB of memory. NexWipe Eraser needs 4 GB."),
    "raid_or_vmd_controller": ("block", "Storage is set to RAID / Intel RST. Switch it to AHCI in BIOS setup so drives can be erased."),
    "no_internal_drives": ("warn", "No internal drives found."),
    "removable_hidden": ("info", "Removable media (USB sticks, SD cards) are hidden and will not be erased."),
    "boot_medium_not_identified": ("warn", "Could not tell which stick NexWipe started from; all USB devices are treated as excluded."),
    "duplicate_drive_serial": ("warn", "Two drives report the same serial number."),
    "virtual_machine": ("info", "This is a virtual machine, not a physical laptop."),
    "system_serial_missing": ("info", "The laptop did not report a serial number."),
    "system_serial_placeholder": ("info", "The laptop reports a placeholder serial number."),
    "manufacturer_missing": ("info", "The laptop did not report its maker."),
    "model_missing": ("info", "The laptop did not report its model."),
}

_PER_RUN_FLAGS = {"no_internal_drives", "boot_medium_not_identified", "duplicate_drive_serial", "multiple_nvme_namespaces"}
_LABELS = {"hpa": "hidden area (HPA)", "dco": "hidden area (DCO)", "passwords": "drive password state", "health": "drive health",
           "tcg": "self-encrypting drive state", "areas": "NVMe areas", "namespaces": "NVMe namespaces",
           "write_protect": "NVMe write protection", "emmc": "eMMC details"}


_SEVERITY = {"block": 0, "warn": 1, "info": 2}


def by_severity(ws: list) -> list:
    return sorted(ws, key=lambda x: _SEVERITY[x["level"]])   # stable: same-level order kept


def warning(code: str, text: str = "") -> dict:
    level, default = WARNINGS[code]
    return {"code": code, "level": level, "text": text or default}


@dataclass
class _OneDisk(discovery.Sys):
    """The frozen station code, shown a /sys/block with only one disk, so each result maps to its kernel name."""
    only: str = ""

    def listdir(self, *parts):
        if os.path.normpath("/".join(parts)) == "/sys/block":
            return [self.only]
        return super().listdir(*parts)


def _hybrid_patterns() -> list:
    with open(os.path.join(os.path.dirname(__file__), "hybrid-models.txt")) as f:
        return [re.compile(l.strip(), re.I) for l in f if l.strip() and not l.startswith("#")]


def _guarded(run):
    """A tool or parser failure becomes 'unknown' for that one value. A command missing from the allow-list is a
    bug, not an odd drive: it still raises, so tests catch it and the screen shows a scan error."""
    def safe_run(argv):
        try:
            return run(argv)
        except allowlist.Refused:
            raise
        except Exception as e:  # noqa: BLE001 - one odd drive must never stop the whole report
            return "", f"could not read ({e.__class__.__name__})"
    return safe_run


def _safe(fn, *args, keys=None):
    """Run one extra; if its own parsing breaks, its value(s) become unknown and the rest of the drive still shows."""
    try:
        return fn(*args)
    except allowlist.Refused:
        raise
    except Exception as e:  # noqa: BLE001
        u = unknown(f"could not read ({e.__class__.__name__})")
        return {k: u for k in keys} if keys else u


def _drive_warnings(d: dict, flags: list) -> list:
    out = [warning(f["code"]) for f in flags if f["code"] in WARNINGS]
    val = lambda k: (d.get(k) or {}).get("value") or {}  # noqa: E731
    hpa, dco, pw, health, tcg = val("hpa"), val("dco"), val("passwords"), val("health"), val("tcg")
    if hpa.get("hpa"):
        out.append(warning("hpa"))
    if dco.get("hidden_sectors"):
        out.append(warning("dco"))
    if pw.get("user_password_set") and not pw.get("locked"):
        out.append(warning("password_set"))
    if health.get("health_passed") is False:
        out.append(warning("health_failed"))
    if health.get("pending"):
        out.append(warning("pending_sectors"))
    if health.get("remapped"):
        out.append(warning("remapped_sectors"))
    if tcg.get("locked"):
        out.append(warning("tcg_locked"))
    elif tcg.get("locking_enabled"):
        out.append(warning("tcg_password"))
    if tcg.get("tcg") in ("opalite", "pyrite", "ruby"):
        out.append(warning("tcg_crypto_not_supported"))
    if tcg.get("mbr_shadow"):
        out.append(warning("mbr_shadow"))
    if tcg.get("block_sid"):
        out.append(warning("block_sid"))
    areas, ns, wp = val("areas"), val("namespaces"), val("write_protect")
    if areas.get("unallocated_bytes"):
        out.append(warning("nvme_unallocated"))
    if areas.get("rpmb_units") or val("emmc").get("rpmb_bytes"):
        out.append(warning("nvme_rpmb"))
    if isinstance(ns.get("detached"), list) and ns["detached"]:
        out.append(warning("nvme_detached_ns"))
    if ns.get("attached_without_block_device"):
        out.append(warning("nvme_ns_no_block"))
    if "boot_partitions" in d:
        if d["boot_partitions"]["value"] is None:
            out.append(warning("nvme_boot_partitions_unknown"))
        elif d["boot_partitions"]["value"]["boot_partitions"]:
            out.append(warning("nvme_boot_partitions"))
    if wp.get("protected"):
        out.append(warning("nvme_write_protect"))
    if d["kind"] == "eMMC":
        out.append(warning("emmc"))
    if any(p.search(d.get("model") or "") for p in _hybrid_patterns()):
        out.append(warning("hybrid"))
    for k, label in _LABELS.items():
        if k in d and d[k]["value"] is None and k != "boot_partitions":
            out.append(warning("unknown_value", f"Could not read {label}: {d[k]['unknown']}."))
    seen, unique = set(), []
    for x in out:
        if (x["code"], x["text"]) not in seen:
            seen.add((x["code"], x["text"]))
            unique.append(x)
    return by_severity(unique)


def _kind(d: dict) -> str:
    if d.get("transport") == "mmc":
        return "eMMC"
    return {"nvme_ssd": "NVMe SSD", "sata_ssd": "SATA SSD", "sata_hdd": "SATA HDD"}.get(d.get("interface"), "Other")


def _int(s, *parts):
    raw = s.read(*parts)
    return int(raw) if raw and raw.strip().isdigit() else None


def _machine(s: discovery.Sys, system: dict) -> dict:
    m = dict(system)
    meminfo = s.read("/proc/meminfo") or ""
    mm = re.search(r"MemTotal:\s*(\d+)\s*kB", meminfo)
    m["memory_kb"] = int(mm.group(1)) if mm else None
    tpm = [t for t in s.listdir("/sys/class/tpm") if t.startswith("tpm")]
    m["tpm"] = v({"present": bool(tpm), **({"version": _int(s, "/sys/class/tpm", tpm[0], "tpm_version_major")} if tpm else {})}, "sysfs")
    m["battery"] = battery(s)
    m["bios_password"] = unknown("not readable in a standard way — check in BIOS setup")
    return m


def battery(s: discovery.Sys) -> dict:
    """Battery charge and charger state; re-read live by the screen, since a charger is plugged in or out any time."""
    supplies = s.listdir("/sys/class/power_supply")
    bats = [b for b in supplies if s.read("/sys/class/power_supply", b, "type") == "Battery"]
    mains = [b for b in supplies if s.read("/sys/class/power_supply", b, "type") == "Mains"]
    if bats:
        b = ("/sys/class/power_supply", bats[0])
        full = _int(s, *b, "charge_full") or _int(s, *b, "energy_full")
        design = _int(s, *b, "charge_full_design") or _int(s, *b, "energy_full_design")
        return v({"charge_pct": _int(s, *b, "capacity"), "status": s.read(*b, "status"),
                  "health_pct": round(100 * full / design) if full and design else None,
                  "on_mains": any(s.read("/sys/class/power_supply", x, "online") == "1" for x in mains)}, "sysfs")
    return v({"present": False}, "sysfs")


# toram unmounts the live medium; the stick's own NW-ERASER section (mounted read-only by
# var-lib-nweraser.mount) still identifies the boot stick.
EMMC_AREA = re.compile(r"^mmcblk\d+(boot\d+|rpmb)$")  # an eMMC's boot/RPMB areas, reported on the eMMC itself
BOOT_MOUNTS = ("/run/live/medium", "/lib/live/mount/medium", "/run/initramfs/live", "/var/lib/nweraser")


def detect_all(root: str = "/", run=allowlist.run) -> dict:
    run = _guarded(run)
    text_run = lambda argv: run(argv)[0]  # noqa: E731 - the frozen station code expects run() -> stdout
    s = discovery.Sys(root, text_run)
    system, sys_flags = discovery.discover_system(s)
    # Each mount point on its own: after toram /run/live/medium is a tmpfs (0:NN) listed first, which hides the stick.
    boot = next((b for mp in BOOT_MOUNTS if (b := discovery.find_boot_medium(s, (mp,)))["disk"]),
                {"disk": None, "ancestor": None, "method": "not_found"})
    names = [n for n in s.listdir("/sys/block") if not n.startswith(discovery.SKIP_PREFIXES)
             and not EMMC_AREA.match(n) and s.exists("/sys/block", n, "device")]
    drives, hidden = [], []
    for name in names:
        found, flags = discovery.discover_drives(_OneDisk(root, text_run, only=name), boot)
        if not found:
            continue
        d = {"name": name, **found[0]}
        if d.get("is_boot_medium"):
            continue
        if d.get("removable") or s.read("/sys/block", name, "device", "type") == "SD":  # the kernel never marks SD cards removable
            hidden.append({"name": name, "model": d.get("model"), "size_bytes": d.get("capacity_bytes")})
            continue
        d["kind"] = _kind(d)
        if d["transport"] == "sata":
            d.update(_safe(ata.sata_extras, s, name, run, keys=("hpa", "dco", "passwords", "firmware_support", "health")))
        if d["transport"] == "nvme":
            d.update(_safe(nvme_sed.nvme_extras, name, run, names, keys=("areas", "namespaces", "boot_partitions", "write_protect", "firmware_support")))
            d["health"] = _safe(ata.smart_extras, name, run)
        if d["transport"] in ("sata", "nvme"):
            d["tcg"] = _safe(nvme_sed.sed_extras, name, run)
        if d["kind"] == "eMMC":
            d["emmc"] = _safe(nvme_sed.emmc_extras, name, run)
        d["warnings"] = _drive_warnings(d, [f for f in flags if f["code"] not in _PER_RUN_FLAGS])
        drives.append(d)
    for i, d in enumerate(drives, 1):
        d["id"] = f"d{i}"

    machine = _machine(s, system)
    mw = [warning(f["code"]) for f in sys_flags if f["code"] in WARNINGS]
    mw += [warning(f["code"]) for f in discovery.raid_or_vmd(s)][:1]
    if machine["memory_kb"] is not None and machine["memory_kb"] < LOW_MEMORY_KB:
        mw.append(warning("low_memory"))
    if not drives:
        mw.append(warning("no_internal_drives"))
    if hidden:
        mw.append(warning("removable_hidden"))
    if not boot.get("disk"):
        mw.append(warning("boot_medium_not_identified"))
    serials = [d["serial"].upper() for d in drives if d.get("serial")]
    if len(serials) != len(set(serials)):
        mw.append(warning("duplicate_drive_serial"))
    source, _ = discovery.hardware_source(s, os.path.realpath(root) != "/")
    if source == "virtual":
        mw.append(warning("virtual_machine"))
    return {"version": VERSION, "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "machine": machine, "machine_warnings": by_severity(mw), "drives": drives, "hidden_removable": hidden}
