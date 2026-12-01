"""Part 2: unlock a SATA drive before a wipe (lab image only): freeze lock via sleep-wake, then DCO and HPA hidden areas.

Plan: docs/plans/blancco-replica/07-removing-locks/README.md (7.1 freeze lock, 7.2 HPA/DCO). Order matters:
hdparm's manual says --dco-restore fails while a -Np size limit is set, so HPA goes first, then DCO.
Removal is an optional step (plan 7.2 #7): if it fails the wipe still runs and the result says data may remain.
Every command is checked against the shapes below and bound to the one drive being wiped.
"""
import os
import re
import subprocess
import threading

from nw_eraser.ata import parse_dco, parse_hdparm_n
from nw_eraser.vendored import capabilities as caps

SLEEP_SECONDS = 5  # lab knob: how long the laptop sleeps (plan 7.1 #3, "confirm timing in lab")
_DEV = r"/dev/sd[a-z]{1,2}"
SHAPES = [
    re.compile(rf"hdparm -N {_DEV}"),
    re.compile(rf"hdparm --dco-identify {_DEV}"),
    re.compile(rf"hdparm -Np\d+ {_DEV}"),                                   # permanent HPA size = native size
    re.compile(rf"hdparm --yes-i-know-what-i-am-doing --dco-restore {_DEV}"),
    re.compile(r"rtcwake -m mem -s \d+"),
]


class Refused(Exception):
    pass


def run(argv: list, timeout: int = 60) -> tuple:
    """Run an allowed unlock command. Returns (stdout, None) or ("", reason)."""
    if not any(s.fullmatch(" ".join(argv)) for s in SHAPES):
        raise Refused(f"command not allowed: {' '.join(argv)}")
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "", f"{argv[0]} failed ({e.__class__.__name__})"
    return (p.stdout, None) if p.returncode == 0 else ("", f"{argv[0]} exit {p.returncode}: {(p.stderr or p.stdout).strip()[:120]}")


def mem_sleep(root: str = "/") -> str:
    """Active sleep mode from /sys/power/mem_sleep, e.g. "s2idle [deep]" -> "deep"; "" if unknown."""
    try:
        with open(os.path.join(root, "sys/power/mem_sleep")) as f:
            m = re.search(r"\[(\w+)\]", f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


class SleepWake:
    """One short suspend-to-RAM for all frozen drives, at most once per start-up (plan 7.1 #5, #6)."""

    def __init__(self, run=run, root: str = "/"):
        self.run, self.root, self.lock, self.result = run, root, threading.Lock(), None

    def __call__(self) -> list:
        with self.lock:
            if self.result is None:
                notes = []
                if mem_sleep(self.root) != "deep":
                    notes.append("This laptop only offers light sleep (s2idle); freeze lock removal may not work. "
                                 "Enabling S3 / 'Linux' sleep in BIOS setup can help.")
                _, why = self.run(["rtcwake", "-m", "mem", "-s", str(SLEEP_SECONDS)])
                if why:
                    notes.append(f"Sleep-wake failed ({why})")
                self.result = notes
            return list(self.result)


def _frozen(s, name: str):
    text, _ = caps.find_ata_identify(s, name)
    words = caps.parse_ata_identify_text(text) if text else None
    if not words:
        return None
    sec = caps.ata_capabilities(words)["ata_security"]
    return bool(sec.get("frozen")) if sec.get("supported") else False


def _sizes(name: str, run) -> tuple:
    dev = f"/dev/{name}"
    raw, why = run(["hdparm", "-N", dev])
    n = parse_hdparm_n(raw) if not why else None
    raw, why = run(["hdparm", "--dco-identify", dev])
    d = parse_dco(raw) if not why else None
    return n, d


def unlock(name: str, transport: str, s, run=run, sleep_wake=None, rescan=None, log=None) -> list:
    """Make hidden areas of a SATA drive reachable before it is overwritten. Returns notes for the result.

    s: the nw_eraser Sys reader (for the drive's identify data); log(step dict) records every command (rule 9)."""
    notes, log = [], log or (lambda step: None)
    if transport == "usb":  # plan 7.2 #10: removal through an adapter is not reliable
        return ["Connected through a USB adapter: hidden areas (HPA/DCO) are not checked or removed here. "
                "Connect the drive directly to be sure none remain."]
    if transport != "sata":
        return notes
    if not re.fullmatch(r"sd[a-z]{1,2}", name):
        raise Refused(f"not a SATA disk name: {name}")
    dev = f"/dev/{name}"

    def do(argv):
        out, why = run(argv)
        log({"step": "unlock", "command": " ".join(argv), "ok": not why, **({"error": why} if why else {})})
        return out, why

    n, d = _sizes(name, run)
    dco_hidden = bool(d and n and d["real_max"] > n["native"])
    hpa = bool(n and n["hpa"])
    if not (dco_hidden or hpa):
        return notes
    if _frozen(s, name):
        notes += (sleep_wake or SleepWake())()
        if _frozen(s, name) is not False:
            notes.append("Freeze lock could not be removed, so the hidden area stays: data there may remain "
                         "(optional step failed).")
            return notes
    if hpa:  # first: a set HPA makes the drive refuse DCO restore (hdparm manual)
        _, why = do(["hdparm", f"-Np{n['native']}", dev])
        n2, _ = _sizes(name, run)
        if why or not n2 or n2["current"] != n["native"]:
            notes.append("HPA hidden-area removal failed (optional step): data there may remain.")
            dco_hidden = False  # restore would be refused anyway
    if dco_hidden:
        _, why = do(["hdparm", "--yes-i-know-what-i-am-doing", "--dco-restore", dev])
        n3, _ = _sizes(name, run)
        if why or not n3 or n3["current"] < d["real_max"]:
            notes.append("DCO hidden-area removal failed (optional step): data there may remain. "
                         "Restart the laptop and erase again; a drive accepts one size change per power-on.")
    (rescan or _rescan)(name)  # the kernel only sees the new size after a rescan
    return notes


def _rescan(name: str):
    with open(f"/sys/class/block/{name}/device/rescan", "w") as f:
        f.write("1")
