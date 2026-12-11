"""Part 4: the drive's own erase commands (lab image only). NVMe here; SATA follows in step 4.4.

Design: docs/superpowers/specs/2026-12-11-eraser-m1-part4-firmware-erase-design.md. Plan:
docs/plans/blancco-replica/09-erasure-standards/firmware-commands.md. Command options checked against the nvme-cli
2.13 source (Debian trixie, the stick's version): `format` without --force keeps nvme-cli's refusal of a namespace in
use (it only adds a 10 s wait); `sanitize` never asks; `sanitize-log --raw-binary` gives the log page itself.
Every command is shape-checked below, logged, and a failure raises FirmwareFailed with the plan's plain message.
"""
import re
import struct
import subprocess
import time

from nw_eraser.nvme_sed import _json, _nsids

FORMAT_TIMEOUT = 3600       # s; NVMe Format reports no estimate (lab knob)
SANITIZE_DEFAULT = 3600     # s; when the drive gives no estimate (lab knob)
POLL = 5                    # s between progress reads
NO_ESTIMATE = 0xFFFFFFFF

_NS = r"/dev/nvme\d+n\d+"
_CTRL = r"/dev/nvme\d+"
SHAPES = [
    re.compile(rf"nvme format {_NS} --ses=[12] --timeout=\d+"),
    re.compile(rf"nvme sanitize {_CTRL} --sanact=[24]"),
    re.compile(rf"nvme sanitize {_CTRL} --sanact=3 --owpass=1 --ovrpat=0"),
    re.compile(rf"nvme sanitize-log {_CTRL} --raw-binary"),
    re.compile(rf"nvme list-ns {_CTRL} -o json"),
]

# key -> plain name, failure message (plan "Failure messages"), interface
COMMANDS = {
    "nf_ude": {"name": "NVMe Format (user data)", "failure": "Drive's NVMe format failed", "interface": "nvme"},
    "nf_ce": {"name": "NVMe Format (crypto)", "failure": "Drive's NVMe format failed", "interface": "nvme"},
    "san_be": {"name": "Sanitize block erase", "failure": "Drive's sanitize block erase failed", "interface": "any"},
    "san_ce": {"name": "Sanitize crypto erase", "failure": "Drive's cryptographic erase failed", "interface": "any"},
    "san_ow": {"name": "Sanitize overwrite", "failure": "Drive's sanitize overwrite failed", "interface": "any"},
    "se": {"name": "Secure Erase", "failure": "Drive's secure erase failed", "interface": "sata"},
    "ese": {"name": "Enhanced Secure Erase", "failure": "Drive's enhanced secure erase failed", "interface": "sata"},
    "tcg_ce": {"name": "Self-encrypting key change", "failure": "Drive's cryptographic erase failed", "interface": "any"},
}
_SANACT = {"san_be": ["--sanact=2"], "san_ow": ["--sanact=3", "--owpass=1", "--ovrpat=0"], "san_ce": ["--sanact=4"]}
_ESTIMATE = {"san_ow": 1, "san_be": 2, "san_ce": 3}   # index of ETO, ETBE, ETCE among the log's 32-bit fields


class Refused(Exception):
    """A command shape this module may not send."""


class FirmwareFailed(Exception):
    """The drive's erase command failed or did not finish; the message is shown as the reason."""


def check(argv: list) -> None:
    if not any(s.fullmatch(" ".join(argv)) for s in SHAPES):
        raise Refused(f"command not allowed: {' '.join(argv)}")


def run(argv: list, timeout: int, binary: bool = False) -> tuple:
    """Run an allowed command. Returns (stdout, reason or None, exit code); stdout is bytes when binary."""
    check(argv)
    try:
        p = subprocess.run(argv, capture_output=True, text=not binary, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return b"" if binary else "", f"{argv[0]} did not answer within {timeout} s", -1
    except OSError as e:
        return b"" if binary else "", f"{argv[0]} could not start ({e.strerror})", -1
    if p.returncode == 0:
        return p.stdout, None, 0
    err = p.stderr if not binary else p.stderr.decode(errors="replace")
    return p.stdout, f"{argv[0]} exit {p.returncode}: {(err or '').strip()[:160]}", p.returncode


def _logged(log: list, key: str, argv: list, run, timeout: int) -> tuple:
    entry = {"step": COMMANDS[key]["name"], "command": " ".join(argv), "start": time.time()}
    out, why, rc = run(argv, timeout)
    entry.update(end=time.time(), exit=rc, error=why)
    log.append(entry)
    return out, why


def _ctrl(ns: str) -> str:
    return re.sub(r"n\d+$", "", ns)


def nvme_controller_ok(ns: str, allowed: set, run) -> str | None:
    """NVMe Sanitize always, and Format often (FNA bit 0), act on the whole controller: every namespace it has must be
    one this job may erase. Returns None when fine, else the plain refusal."""
    ctrl = _ctrl(ns)
    out, why, _ = run(["nvme", "list-ns", f"/dev/{ctrl}", "-o", "json"], 30)
    ids = None if why else _nsids(_json(out))
    if not ids:
        return f"Could not list the drive's sections ({why or 'unrecognised answer'}); not erasing."
    others = [f"{ctrl}n{i}" for i in ids if f"{ctrl}n{i}" not in allowed]
    if others:
        return f"This drive has other sections ({', '.join(others)}) its erase command would also wipe; not erasing."
    return None


def parse_sanitize_log(raw: bytes) -> dict | None:
    """SPROG (progress /65536), SSTAT bits 2:0 (1 done, 2 running, 3 failed, 4 done without deallocation), SCDW10,
    then estimates ETO, ETBE, ETCE in seconds (0xFFFFFFFF = none)."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 20:
        return None
    sprog, sstat, scdw10, eto, etbe, etce = struct.unpack_from("<HHIIII", raw)
    return {"progress": sprog / 65536, "status": sstat & 0x7, "sanact": scdw10 & 0x7, "estimates": (eto, etbe, etce)}


def run_nvme(key: str, ns: str, run, log: list, clock=time.monotonic, sleep=time.sleep, poll: int = POLL,
             progress=None) -> None:
    """Run one NVMe erase command on namespace ns (e.g. "nvme0n1") and wait for it. Raises FirmwareFailed."""
    if key in ("nf_ude", "nf_ce"):
        argv = ["nvme", "format", f"/dev/{ns}", f"--ses={1 if key == 'nf_ude' else 2}", f"--timeout={FORMAT_TIMEOUT * 1000}"]
        _, why = _logged(log, key, argv, run, FORMAT_TIMEOUT + 60)
        if why:
            raise FirmwareFailed(f"{COMMANDS[key]['failure']}: {why}")
        return
    if key not in _SANACT:
        raise Refused(f"{key} is not an NVMe erase command")
    ctrl, fail = _ctrl(ns), COMMANDS[key]["failure"]
    _, why = _logged(log, key, ["nvme", "sanitize", f"/dev/{ctrl}", *_SANACT[key]], run, 60)
    if why:
        raise FirmwareFailed(f"{fail}: {why}")
    # ponytail: a quick sanitize can finish before the first read; "done" is then taken from status + SCDW10, which an
    # earlier sanitize of the same kind would also show. Verification (markers gone) catches a drive that did nothing.
    start, limit, polls, argv = clock(), None, 0, ["nvme", "sanitize-log", f"/dev/{ctrl}", "--raw-binary"]

    def done(rc, why=None):  # one log line for all progress reads, not hundreds
        log.append({"step": f"{COMMANDS[key]['name']}: progress", "command": " ".join(argv), "polls": polls,
                    "seconds": round(clock() - start), "exit": rc, "error": why})

    while True:
        raw, why, _ = run(argv, 30, binary=True)
        polls += 1
        s = None if why else parse_sanitize_log(raw)
        if s is None:
            why = f"progress could not be read ({why or 'unrecognised answer'})"
            done(1, why)
            raise FirmwareFailed(f"{fail}: {why}")
        if limit is None:
            est = s["estimates"][_ESTIMATE[key] - 1]
            limit = est * 2 + 600 if est not in (0, NO_ESTIMATE) else SANITIZE_DEFAULT
        if s["status"] in (1, 4) and s["sanact"] == int(_SANACT[key][0][-1]):
            return done(0)
        if s["status"] == 3:
            done(1, "the drive reported the erase as failed")
            raise FirmwareFailed(f"{fail}: the drive reported the erase as failed")
        if progress:
            progress(s["progress"])
        if clock() - start >= limit:
            why = f"did not finish in time ({round(limit / 60)} min)"
            done(1, why)
            raise FirmwareFailed(f"{fail}: {why}")
        sleep(poll)
