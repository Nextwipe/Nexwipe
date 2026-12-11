"""Part 4: the drive's own erase commands (lab image only): NVMe and SATA.

Design: docs/superpowers/specs/2026-12-11-eraser-m1-part4-firmware-erase-design.md. Plan:
docs/plans/blancco-replica/09-erasure-standards/firmware-commands.md. Command options checked against the nvme-cli
2.13 source (Debian trixie, the stick's version): `format` without --force keeps nvme-cli's refusal of a namespace in
use (it only adds a 10 s wait); `sanitize` never asks; `sanitize-log --raw-binary` gives the log page itself.
hdparm options checked against the hdparm 9.65 source (Debian trixie): Secure Erase waits up to its own limit
(drive estimate x2 + 60 min, or 1 s per 30 MiB + 30 min), so ours is longer and never kills it mid-erase; sanitize
overwrite defaults to 16 passes, so one pass is asked for; sanitize status is printed as "SDn ..." state lines.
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
    re.compile(rf"nvme format {_NS} --lbaf=\d+ --ses=[12] --timeout=\d+"),
    re.compile(rf"nvme id-ns {_NS} -o json"),
    re.compile(rf"nvme sanitize {_CTRL} --sanact=[24]"),
    re.compile(rf"nvme sanitize {_CTRL} --sanact=3 --owpass=1 --ovrpat=0"),
    re.compile(rf"nvme sanitize-log {_CTRL} --raw-binary"),
    re.compile(rf"nvme list-ns {_CTRL}( -a)? -o json"),
]
_SD = r"/dev/sd[a-z]{1,2}"
PASSWORD = "NexWipe"   # temporary ATA password; named on screen whenever it might be left on a drive
SHAPES += [
    re.compile(rf"hdparm -I {_SD}"),
    re.compile(rf"hdparm --user-master u --security-(set-pass|erase|erase-enhanced|disable|unlock) {PASSWORD} {_SD}"),
    re.compile(rf"hdparm --yes-i-know-what-i-am-doing --sanitize-(block-erase|crypto-scramble) {_SD}"),
    re.compile(rf"hdparm --yes-i-know-what-i-am-doing --sanitize-overwrite-passes 1 --sanitize-overwrite hex:00000000 {_SD}"),
    re.compile(rf"hdparm --sanitize-status {_SD}"),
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
    # Sanitize and whole-drive Format also wipe sections the laptop cannot see (allocated, not attached). Some drives
    # (the Dell) refuse to list those; then only the attached list is known.
    out, why, _ = run(["nvme", "list-ns", f"/dev/{ctrl}", "-a", "-o", "json"], 30)
    allocated = None if why else _nsids(_json(out))
    if allocated and set(allocated) - set(ids):
        return "This drive has hidden sections its erase command would also wipe; not erasing."
    return None


def current_lbaf(ns: str, run) -> int:
    """The namespace's LBA format in use (FLBAS bits 3:0 + 6:5), so Format keeps the drive's sector size: nvme-cli
    otherwise switches to format 0 when the drive formats every namespace at once (FNA bit 0)."""
    out, why, _ = run(["nvme", "id-ns", f"/dev/{ns}", "-o", "json"], 30)
    js = None if why else _json(out)
    try:
        flbas = int(js["flbas"])
    except (TypeError, KeyError, ValueError):
        raise FirmwareFailed(f"Drive's NVMe format failed: could not read its sector format ({why or 'unrecognised answer'})")
    return (flbas & 0xF) | ((flbas >> 5) & 0x3) << 4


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
        argv = ["nvme", "format", f"/dev/{ns}", f"--lbaf={current_lbaf(ns, run)}", f"--ses={1 if key == 'nf_ude' else 2}",
                f"--timeout={FORMAT_TIMEOUT * 1000}"]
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


# ------------------------------------------------------------------ SATA (hdparm)
def ata_security_state(text: str) -> dict | None:
    """Security block of `hdparm -I`: each state is printed as "\tnot\t<name>" or "\t\t<name>" (identify.c)."""
    if "Security:" not in (text or ""):
        return None
    block = text.split("Security:", 1)[1]
    out = {}
    for name in ("enabled", "locked", "frozen"):
        m = re.search(rf"^\t(not)?\t{name}\s*$", block, re.M)
        if not m:
            return None
        out[name] = m.group(1) is None
    return out


def ata_erase_limit(minutes, size_bytes: int) -> int:
    """Seconds to wait for Secure Erase, always above hdparm's own limit (drive estimate + 60 min, or + 90 min for its
    "more than" values; else 1 s per 30 MiB + 30 min) plus 10 min, so hdparm gives up first and is never cut off.
    Unknown size: 12 h, as hdparm uses when it cannot read the drive."""
    estimate = size_bytes // (512 * 2048 * 30) + 1800 if size_bytes else 12 * 3600
    return max((minutes + 90) * 60 if minutes else 0, estimate) + 600


def _state(dev: str, run, why_prefix: str) -> dict:
    out, why, _ = run(["hdparm", "-I", f"/dev/{dev}"], 30)
    st = None if why else ata_security_state(out)
    if st is None:
        raise FirmwareFailed(f"{why_prefix}: could not read the drive's lock state ({why or 'unrecognised answer'})")
    return st


def _sec(dev: str, action: str) -> list:
    return ["hdparm", "--user-master", "u", f"--security-{action}", PASSWORD, f"/dev/{dev}"]


def _secure_erase(key, dev, run, log, size_bytes, minutes):
    name, fail = COMMANDS[key]["name"], COMMANDS[key]["failure"]
    e = {"step": f"{name}: set temporary password", "command": " ".join(_sec(dev, "set-pass")), "start": time.time()}
    _, why, rc = run(_sec(dev, "set-pass"), 30)
    log.append({**e, "end": time.time(), "exit": rc, "error": why})
    erase_why = None
    if why:  # the drive may have taken the password anyway (a late answer): check below and remove it
        erase_why = f"the temporary password could not be set ({why})"
    else:
        argv = _sec(dev, "erase-enhanced" if key == "ese" else "erase")
        _, erase_why = _logged(log, key, argv, run, ata_erase_limit(minutes, size_bytes))
    # The drive removes the password itself after a good erase; make sure, and remove it if it is still there.
    try:
        st = _state(dev, run, fail)
    except FirmwareFailed as e:
        raise FirmwareFailed(f"{e}. The drive may be locked with password {PASSWORD}.") from None
    if st["enabled"]:
        _, why = _logged(log, key, _sec(dev, "disable"), run, 30)
        log[-1]["step"] = f"{name}: remove temporary password"
        try:
            st = _state(dev, run, fail)
        except FirmwareFailed as e:
            raise FirmwareFailed(f"{e}. The drive may be locked with password {PASSWORD}.") from None
        if st["enabled"]:
            raise FirmwareFailed(f"{fail}: Drive is locked with password {PASSWORD} ({erase_why or why or 'still set'})")
    if erase_why:
        raise FirmwareFailed(f"{fail}: {erase_why}")


def _ata_sanitize(key, dev, run, log, size_bytes, clock, sleep, poll, progress):
    fail = COMMANDS[key]["failure"]
    opts = {"san_be": ["--sanitize-block-erase"], "san_ce": ["--sanitize-crypto-scramble"],
            "san_ow": ["--sanitize-overwrite-passes", "1", "--sanitize-overwrite", "hex:00000000"]}[key]
    _, why = _logged(log, key, ["hdparm", "--yes-i-know-what-i-am-doing", *opts, f"/dev/{dev}"], run, 60)
    if why:
        raise FirmwareFailed(f"{fail}: {why}")
    argv, start, polls = ["hdparm", "--sanitize-status", f"/dev/{dev}"], clock(), 0
    limit = size_bytes // (512 * 2048 * 30) + 1800 + 600   # ATA sanitize gives no estimate; hdparm's rule + 10 min

    def done(rc, why=None):
        log.append({"step": f"{COMMANDS[key]['name']}: progress", "command": " ".join(argv), "polls": polls,
                    "seconds": round(clock() - start), "exit": rc, "error": why})

    while True:
        out, why, _ = run(argv, 30)
        polls += 1
        if why:
            reason = ("the drive reported the erase as failed" if re.search(r"unsuccessful|SD3", why)
                      else f"progress could not be read ({why})")
            done(1, reason)
            raise FirmwareFailed(f"{fail}: {reason}")
        if "In Process" in out:
            m = re.search(r"Progress: 0x([0-9a-fA-F]+)", out)
            if progress and m:
                progress(int(m.group(1), 16) / 0xFFFF)
        elif "Completed Without Error" in out:
            return done(0)
        else:
            done(1, "drive stopped without reporting success")
            raise FirmwareFailed(f"{fail}: the drive stopped without reporting success")
        if clock() - start >= limit:
            done(1, "did not finish in time")
            raise FirmwareFailed(f"{fail}: did not finish in time ({round(limit / 60)} min)")
        sleep(poll)


def run_ata(key: str, dev: str, run, log: list, size_bytes: int, minutes=None, sleepwake=None,
            clock=time.monotonic, sleep=time.sleep, poll: int = POLL, progress=None) -> None:
    """Run one SATA erase command on dev (e.g. "sda") and wait for it. minutes = the drive's own Secure Erase estimate
    (support check). A frozen drive gets one sleep-wake (part 2) first. Raises FirmwareFailed."""
    if key not in ("se", "ese", "san_be", "san_ce", "san_ow"):
        raise Refused(f"{key} is not a SATA erase command")
    fail = COMMANDS[key]["failure"]
    st = _state(dev, run, fail)
    if st["frozen"] and sleepwake:
        sleepwake()
        st = _state(dev, run, fail)
    if st["frozen"]:
        raise FirmwareFailed(f"{fail}: the drive is frozen (locked against erase commands) and a short sleep did not free it")
    if key in ("se", "ese"):
        if st["locked"] or st["enabled"]:
            raise FirmwareFailed(f"{fail}: the drive already has a password; remove it before erasing")
        return _secure_erase(key, dev, run, log, size_bytes, minutes)
    return _ata_sanitize(key, dev, run, log, size_bytes, clock, sleep, poll, progress)


def recover(kind: str, dev: str, run, log: list, clock=time.monotonic, sleep=time.sleep) -> list:
    """Before a new job on a drive whose erase command was cut off (power loss): SATA - remove our temporary password
    if it is still set; NVMe - wait for the drive's own restarted sanitize to finish. Returns notes for the result."""
    if kind == "nvme":
        ctrl, start = _ctrl(dev), clock()
        while clock() - start < SANITIZE_DEFAULT:
            raw, why, _ = run(["nvme", "sanitize-log", f"/dev/{ctrl}", "--raw-binary"], 30, binary=True)
            s = None if why else parse_sanitize_log(raw)
            if s is None:
                return [f"Could not read the drive's erase status after the power cut ({why or 'unrecognised answer'})."]
            if s["status"] != 2:
                return {3: ["After the power cut the drive reported its own erase as failed."],
                        1: ["The drive finished the erase it was doing when the power was cut."],
                        4: ["The drive finished the erase it was doing when the power was cut."]}.get(
                    s["status"], ["The drive reports no erase in progress after the power cut."])
            sleep(POLL)
        return ["The drive was still erasing itself an hour after the power cut."]
    st = _state(dev, run, "Could not check the drive after the power cut")
    if not (st["enabled"] or st["locked"]):
        return []
    notes = []
    for action in (["unlock"] if st["locked"] else []) + ["disable"]:
        _, why, rc = run(_sec(dev, action), 30)
        log.append({"step": f"remove temporary password ({action})", "command": " ".join(_sec(dev, action)),
                    "exit": rc, "error": why})
    if _state(dev, run, "Could not check the drive after the power cut")["enabled"]:
        notes.append(f"Drive is still locked with password {PASSWORD}.")
    else:
        notes.append(f"Removed the temporary password {PASSWORD} left by the power cut.")
    return notes
