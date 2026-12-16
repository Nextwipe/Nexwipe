"""Part 4.5: erasure methods that use the drive's own erase command, their checks and the level they reach.

Design: docs/superpowers/specs/2026-12-11-eraser-m1-part4-firmware-erase-design.md. Chains (→ = "if not supported,
try the next") copied from plan 09 firmware-commands.md and README §9.4/§9.5. Marker check: plan 10 §10.5.
Result rules R1-R9: plan 11.
"""
import json
import math
import os
import random
import time

from . import wipe
from .firmware import COMMANDS, PASSWORD, FirmwareFailed
from .standards import BLOCK, Aperiodic, Fixed

# key -> (name, steps). HIDDEN = remove SATA hidden areas (mandatory here); FW = the method's chain (a supported
# command is required); FWOPT = chain if supported, else skipped; FW2 = second round, skipped if unsupported;
# W00 / WAP = overwrite pass; V = final check.
METHODS = {
    "nist_purge": ("NIST 800-88 Purge", "HIDDEN FW V"),
    "nist_800_88": ("NIST 800-88 (Purge + overwrite)", "HIDDEN FW W00 V"),
    "nist_clear": ("NIST 800-88 Clear", "HIDDEN FWOPT W00 V"),
    "nist_r2_purge": ("NIST 800-88 r2 Purge", "HIDDEN FW V"),
    "ieee_2883_purge": ("IEEE 2883-2022 Purge", "HIDDEN FW V"),
    "sanitize_crypto": ("Sanitize Cryptographic Erasure", "FW V"),
    "nexwipe_ssd": ("NexWipe SSD method", "HIDDEN FW WAP FW2 V"),
}

_PURGE_NVME = ["nf_ude", "san_be", "tcg_ce", "nf_ce", "san_ce", "san_ow"]
_PURGE_SSD = ["san_be", "tcg_ce", "san_ce"]
_PURGE_HDD = ["tcg_ce", "san_ce", "san_ow", "ese", "se"]
_R2_SATA = ["tcg_ce", "san_ce", "san_be", "san_ow", "ese"]
_SSD = ["san_be", "san_ce", "tcg_ce", "nf_ce", "nf_ude"]
CHAINS = {
    ("nist_purge", "nvme"): _PURGE_NVME,
    ("nist_purge", "sata_ssd"): _PURGE_SSD,
    ("nist_purge", "sata_hdd"): _PURGE_HDD,
    ("nist_800_88", "nvme"): _PURGE_NVME,     # same chains as Purge, then a full 0x00 overwrite
    ("nist_800_88", "sata_ssd"): _PURGE_SSD,
    ("nist_800_88", "sata_hdd"): _PURGE_HDD,
    ("nist_clear", "sata_ssd"): ["se"],
    ("nist_r2_purge", "nvme"): ["san_ce", "san_be", "san_ow", "tcg_ce"],
    ("nist_r2_purge", "sata_ssd"): _R2_SATA,
    ("nist_r2_purge", "sata_hdd"): _R2_SATA,
    ("ieee_2883_purge", "nvme"): ["san_ce", "san_be", "san_ow", "tcg_ce", "nf_ce"],
    ("ieee_2883_purge", "sata_ssd"): _R2_SATA,
    ("ieee_2883_purge", "sata_hdd"): _R2_SATA,
    ("sanitize_crypto", "nvme"): ["san_ce"],
    ("sanitize_crypto", "sata_ssd"): ["san_ce"],
    ("sanitize_crypto", "sata_hdd"): ["san_ce"],
    ("nexwipe_ssd", "nvme"): _SSD,
    ("nexwipe_ssd", "sata_ssd"): _SSD,
}

VENDOR_NOTE = ("Purge used NVMe Format, whose strength is set by the drive maker; confirm with the maker "
               "that it erases all data.")
AMA_NOTE = "Newer hidden areas (AMA) and disabled storage areas were not checked"
_STRONG = {"san_be", "san_ce", "san_ow", "nf_ce", "tcg_ce"}


def kind_of(drive: dict):
    return {"nvme_ssd": "nvme", "sata_ssd": "sata_ssd", "sata_hdd": "sata_hdd"}.get(drive.get("interface"))


def _support(drive: dict):
    return ((drive.get("firmware_support") or {}).get("value"))


def pick(chain: list, support: dict):
    """First command of the chain the drive supports. TCG crypto erase stays off until a lab drive proves it."""
    return next((k for k in chain if k != "tcg_ce" and (support or {}).get(k)), None)


def available(method: str, drive: dict):
    """None when the method can run on this drive, else the plain reason it cannot."""
    if method not in METHODS:
        return "Unknown erasure method."
    kind = kind_of(drive)
    if kind is None:
        return "Built-in erase methods work on internal SATA and NVMe drives only."
    if method == "nexwipe_ssd" and kind == "sata_hdd":
        return "The NexWipe SSD method is made for SSDs; this is a hard disk."
    if " FW " not in f" {METHODS[method][1]} ":
        return None
    support = _support(drive)
    if support is None:
        return "Could not read which built-in erase commands this drive has."
    if pick(CHAINS.get((method, kind), []), support) is None:
        return "This drive has none of the built-in commands this method needs."
    return None


_RESTART = "Restart the laptop and erase again: a drive accepts one hidden-area change per start-up."
_SLEEP = ("In the laptop's BIOS settings turn on the deeper sleep mode (often called S3 or \"Linux\" sleep), "
          "then erase again: the stick uses a short sleep to unlock the drive.")
_ALONE = "If another drive in this laptop is being erased, wait for it to finish and erase this drive on its own."
_ELSEWHERE = "Still failing: fit the drive in another laptop or a desktop (not through a USB adapter) and erase it there."
_LAST = ("If nothing works, the drive stays Not erased. Set it aside for your company's decision "
         "(for example physical destruction).")


def next_steps(reason: str, kind: str) -> list:
    """What the technician can try after a SATA drive could not be erased, in plain words (shown under the result)."""
    if kind not in ("sata_ssd", "sata_hdd") or not reason:
        return []
    if PASSWORD in reason:
        return [f"Start the erase again: the stick first removes the temporary password {PASSWORD}.", _ELSEWHERE, _LAST]
    if "Hidden areas could not be removed" in reason:
        return [_RESTART, _SLEEP, _ALONE, _ELSEWHERE, _LAST]
    if "frozen" in reason:
        return [_ALONE, _SLEEP, "Restart the laptop and erase again.", _ELSEWHERE, _LAST]
    return []


def step_names(method: str, drive: dict = None) -> list:
    """Plain names of a method's steps for the screen and dry run; with a drive, names the command it would get."""
    cmd = pick(CHAINS.get((method, kind_of(drive or {})), []), _support(drive or {}))
    own = f"drive's own erase ({COMMANDS[cmd]['name']})" if cmd else "drive's own erase"
    names = {"HIDDEN": "remove hidden areas", "FW": own, "FWOPT": own + " if supported", "FW2": own + " again if supported",
             "W00": "0x00", "WAP": "aperiodic random", "V": "verification"}
    return [names[t] for t in METHODS[method][1].split()
            if not (t == "HIDDEN" and drive is not None and kind_of(drive) == "nvme")]


def level(method: str, used: list, kind: str, done: bool, support: dict = None) -> tuple:
    """Level reached (R9) from the commands that actually succeeded; never more than proven. Secure Erase counts as
    Purge only on a drive that reports a real spin speed (IDENTIFY word 217): an SSD that leaves it blank is listed as
    a hard disk by the kernel, and on an SSD Secure Erase is only Clear."""
    if not done:
        return "none", None
    spins = bool((support or {}).get("spins"))
    if _STRONG & set(used) or (kind == "sata_hdd" and spins and {"se", "ese"} & set(used)):
        return "Purge", None
    if "nf_ude" in used:
        return "Purge (vendor-dependent)", VENDOR_NOTE
    if {"se", "ese"} & set(used):
        return "Clear", "Drive supports only Secure Erase"
    return "Clear", ("Flash drive (SSD/NVMe) erased with a Clear-level method" if kind in ("nvme", "sata_ssd") else None)


def write_markers(disk, blocks: list, seed: int, step=None) -> None:
    """Known random data at pseudo-random blocks (plan 10 §10.5), written before the drive's own erase command."""
    data = Aperiodic(seed)
    for k, b in enumerate(blocks):
        if step:
            step(k)
        off = b * BLOCK
        n = min(BLOCK, disk.size - off)
        disk.pwrite(data.data(off, n), off)
    disk.flush()


def check_markers(disk, blocks: list, seed: int, errs, tick=None, step=None) -> tuple:
    """Every marker sector must be gone and readable. Returns (sectors still holding a marker, what the drive reads
    back as: "all 0x00", "all 0xFF" or "mixed")."""
    data, survived, seen = Aperiodic(seed), [0], set()
    for k, b in enumerate(blocks):
        if tick:
            tick()
        if step:
            step(k)
        off = b * BLOCK
        n = min(BLOCK, disk.size - off)

        def check(o, k):
            got, want = disk.pread(k, o), data.data(o, k)
            for s in range(0, k, disk.sector):
                sector = got[s:s + disk.sector]
                survived[0] += sector == want[s:s + disk.sector]
                seen.add(sector[0] if sector.count(sector[:1]) == len(sector) else None)

        wipe._attempt(check, disk, off, n, errs, "read")
    pattern = {frozenset({0}): "all 0x00", frozenset({0xFF}): "all 0xFF"}.get(frozenset(seen), "mixed")
    return survived[0], pattern


def run_method(path: str, method: str, drive: dict, verify_pct: float, fw, hidden=None, still_same=lambda: True,
               rng=None, progress=None, inflight_path: str = None, allow_block_device: bool = False,
               error_limit: int = 5, tick=None) -> dict:
    """Run a method on path. fw(key, log) runs one built-in erase command (raises FirmwareFailed); hidden() removes
    SATA hidden areas and returns failure notes; still_same() re-identifies the drive (R8). Erased only if every step
    succeeded and every check passed (R1, R3, R5, R7)."""
    kind, support = kind_of(drive), _support(drive)
    pct = max(10, verify_pct)  # Purge family: at least 10% checked (plan 10 §10.4)
    seed = (rng or random.SystemRandom()).getrandbits(64)
    errs, log, notes, used = wipe._Errors(error_limit), wipe.StepLog(), [], []
    reason, done, size, sector = available(method, drive), False, None, None
    try:
        disk = wipe.Disk(path, allow_block_device)
        size, sector = disk.size, disk.sector
        disk.close()
        nblocks = math.ceil(size / BLOCK)
        last = None
        tokens = [t for t in ([] if reason else METHODS[method][1].split())
                  if not (t == "HIDDEN" and kind == "nvme")]   # same list as step_names(), so step numbers match
        for i, token in enumerate(tokens):
            if progress:
                progress(i, 0, 0)
            t = time.time()
            if token == "HIDDEN":
                if kind in ("sata_ssd", "sata_hdd") and hidden:
                    failed = hidden()
                    if failed:
                        raise wipe.Stop("Hidden areas could not be removed: " + "; ".join(failed))
                    disk = wipe.Disk(path, allow_block_device)   # a removed hidden area makes the drive larger
                    size, sector = disk.size, disk.sector
                    disk.close()
                    nblocks = math.ceil(size / BLOCK)
            elif token in ("FW", "FWOPT", "FW2"):
                key = pick(CHAINS.get((method, kind), []), support)
                if key is None:
                    if token == "FW":
                        raise wipe.Stop("This drive has none of the built-in commands this method needs.")
                    continue
                mseed = seed + 10 + i
                blocks = wipe.sample_blocks(nblocks, pct, random.Random(mseed))
                disk = wipe.Disk(path, allow_block_device)
                try:
                    write_markers(disk, blocks, mseed,
                                  progress and (lambda k, i=i, n=len(blocks): progress(i, k, 2 * n)))
                finally:
                    disk.close()  # the drive's own command runs with the disk closed; reopened afterwards
                if inflight_path:
                    with open(inflight_path, "w") as f:
                        json.dump({"command": key, "name": COMMANDS[key]["name"], "started": time.time()}, f)
                keep = False
                try:
                    fw(key, log)
                except FirmwareFailed as e:
                    keep = PASSWORD in str(e)   # the next job must first take our password off this drive
                    raise
                finally:
                    if inflight_path and os.path.exists(inflight_path) and not keep:
                        os.remove(inflight_path)
                used.append(key)
                if not still_same():
                    raise wipe.Stop("The drive answered differently after its erase command (serial or size changed).")
                disk = wipe.Disk(path, allow_block_device)
                try:
                    if disk.size != size:
                        raise wipe.Stop("The drive answered differently after its erase command (serial or size changed).")
                    survived, pattern = check_markers(disk, blocks, mseed, errs, tick,
                                                      progress and (lambda k, i=i, n=len(blocks): progress(i, n + k, 2 * n)))
                finally:
                    disk.close()
                if survived:
                    raise wipe.Stop(f"{survived} test marks were still on the drive after its erase command.")
                notes.append(f"After {COMMANDS[key]['name']} the drive reads back as {pattern}")
                log.append({"step": "check test marks", "blocks_read": len(blocks), "seconds": round(time.time() - t, 1)})
                last = None
            elif token in ("W00", "WAP"):
                last = Fixed(b"\0") if token == "W00" else Aperiodic(seed + 1)
                disk = wipe.Disk(path, allow_block_device)
                try:
                    wipe.write_pass(disk, last, errs, progress and (lambda d, s, i=i: progress(i, d, s)), tick)
                finally:
                    disk.close()
                log.append({"step": "overwrite", "pattern": last.label, "seconds": round(time.time() - t, 1)})
            elif token == "V" and last is not None:  # after a firmware step the test marks were the check
                disk = wipe.Disk(path, allow_block_device)
                try:
                    n = wipe.verify(disk, last, pct, random.Random(seed + 2), errs, tick)
                finally:
                    disk.close()
                log.append({"step": "verify", "pattern": last.label, "blocks_read": n, "seconds": round(time.time() - t, 1)})
        if not reason:
            if not still_same():
                raise wipe.Stop("The drive answered differently after the erase (serial or size changed).")
            done = True
    except (wipe.Stop, FirmwareFailed) as e:
        reason = str(e)
    except (OSError, ValueError) as e:
        reason = f"Drive could not be used: {e}"
    if done and (errs.write or errs.read):
        done, reason = False, f"{len(errs.write)} write error(s), {len(errs.read)} read error(s)"
    if kind in ("sata_ssd", "sata_hdd"):
        notes.append(AMA_NOTE)
    lvl, note = level(method, used, kind, done, support)
    return {"result": "Erased" if done else "Not erased", "reason": None if done else reason,
            "standard": METHODS.get(method, (method,))[0], "level": lvl, "level_note": note,
            "next_steps": [] if done else next_steps(reason, kind),
            "firmware_commands": used, "size_bytes": size, "sector_bytes": sector, "verify_pct": pct, "seed": seed,
            "notes": notes, "steps": log, "write_error_offsets": errs.write, "read_error_offsets": errs.read}
