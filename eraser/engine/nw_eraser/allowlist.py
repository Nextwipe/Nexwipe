"""
Command allow-list for the NexWipe Eraser engine (part 1: detection only).

The engine may only run the exact command shapes below. Every one of them only READS information
from a drive or the machine. Anything else raises Refused before a process is started.
Some of these tools can also erase when given other options; those options are simply not here.
"""
from __future__ import annotations

import re
import shutil
import subprocess

_DEV = r"/dev/(sd[a-z]{1,2}|nvme\d+n\d+|mmcblk\d+)"   # whole drives only, never partitions
_CTRL = r"/dev/nvme\d+"
_NS = r"/dev/nvme\d+n\d+"

ALLOWED = [
    ("smartctl", re.compile(rf"-i -j {_DEV}")),
    ("smartctl", re.compile(rf"-a -j {_DEV}")),
    ("hdparm", re.compile(rf"-I {_DEV}")),
    ("hdparm", re.compile(rf"-N {_DEV}")),                 # read form only; "-N p<n>" would change the size
    ("hdparm", re.compile(rf"--dco-identify {_DEV}")),
    ("nvme", re.compile(rf"id-ctrl {_CTRL} -o json")),
    ("nvme", re.compile(rf"list-ns {_CTRL}( -a)? -o json")),
    ("nvme", re.compile(rf"id-ns {_NS} -o json")),
    ("nvme", re.compile(rf"show-regs {_CTRL} -o json")),
    ("nvme", re.compile(rf"get-feature {_NS} -f 0x84 -o json")),   # namespace write protection state
    ("nvme", re.compile(rf"get-log {_CTRL} --log-id=21 --log-len=16 --raw-binary")),   # boot partition log (0x15)
    ("nvme", re.compile(rf"security-recv {_CTRL} --secp=1 --spsp=1 --size=2048 --al=2048 --raw-binary")),  # TCG discovery
    ("sedutil-cli", re.compile(rf"--query {_DEV}")),
    ("mmc", re.compile(r"extcsd read /dev/mmcblk\d+")),
    ("dmidecode", re.compile(r"-t 17")),
]


class Refused(RuntimeError):
    pass


def check(argv: list) -> None:
    if not argv:
        raise Refused("empty command")
    tool, rest = argv[0], " ".join(argv[1:])
    for t, pattern in ALLOWED:
        if t == tool and pattern.fullmatch(rest):
            return
    raise Refused(f"command not on the eraser's read-only allow-list: {argv}")


def _ok(tool: str, rc: int) -> bool:
    # smartctl's exit code is a bit mask: bits 0-1 mean it could not run or open the drive; higher bits
    # report drive problems while the output is still complete.
    return rc == 0 or (tool == "smartctl" and rc & 0b11 == 0)


def run(argv: list, timeout: int = 20) -> tuple:
    """Run an allow-listed command. Returns (stdout, None) or ("", reason). Raises Refused if not allowed.
    --raw-binary output comes back as latin-1 text, so every byte survives (parsers .encode("latin-1") it)."""
    check(argv)
    binary = "--raw-binary" in argv
    if shutil.which(argv[0]) is None:
        return "", "tool not on this stick"
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=not binary)
    except OSError as e:
        return "", f"could not start: {e.strerror or e.__class__.__name__}"
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass  # stuck in the kernel on a dying drive: leave it behind rather than freeze the scan
        return "", "timed out"
    if binary:
        out, err = out.decode("latin-1"), err.decode(errors="replace")
    if not _ok(argv[0], p.returncode):
        first = (err or "").strip().splitlines()
        return "", f"exit {p.returncode}: {first[0][:120] if first else 'no message'}"
    return out, None
