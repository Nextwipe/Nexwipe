"""Run an overwrite standard over a whole disk, verify, and decide Erased / Not erased.

Plan: overwrite-engine.md ("How one pass runs", "Bad sectors and errors"), 10-verification (10.1, 10.2, 10.4),
11-errors-and-result (§11.1, rules R1 R3 R5 R6 R7). Not on the stick yet: erasing is switched on in a later part.
"""
import concurrent.futures
import json
import math
import mmap
import os
import random
import stat
import threading
import time

from .standards import BLOCK, RESUMABLE, STANDARDS, plan

TRIES = 3  # attempts on the smallest block before it counts as one error (Blancco §11.1)


class Stop(Exception):
    """Error limit reached: the job stops at once and is Not erased (R6)."""


class Disk:
    """A disk opened for direct I/O. Tests use a regular file; a block device needs allow_block_device=True."""

    def __init__(self, path: str, allow_block_device: bool = False):
        mode = os.stat(path).st_mode
        is_blk = stat.S_ISBLK(mode)
        self.path = path
        if not (stat.S_ISREG(mode) or (is_blk and allow_block_device)):
            raise ValueError(f"refusing {path}: not a regular file" + ("" if is_blk else " or block device"))
        flags = os.O_RDWR | ((getattr(os, "O_DIRECT", 0) | os.O_EXCL) if is_blk else 0)  # O_EXCL: refused if mounted/held
        self.sector = _logical_sector(path) if is_blk else 512
        self.fd = os.open(path, flags)
        self.size = os.lseek(self.fd, 0, os.SEEK_END)
        if self.size == 0 or self.size % self.sector:
            os.close(self.fd)
            raise ValueError(f"refusing {path}: size {self.size} is not a whole number of {self.sector}-byte sectors")

    def pwrite(self, data: bytes, offset: int):
        buf = mmap.mmap(-1, len(data))  # page-aligned, as O_DIRECT requires
        buf.write(data)
        if os.pwrite(self.fd, buf, offset) != len(data):
            raise OSError("short write")

    def pread(self, length: int, offset: int) -> bytes:
        buf = mmap.mmap(-1, length)
        if os.preadv(self.fd, [buf], offset) != length:
            raise OSError("short read")
        return bytes(buf)

    def flush(self):
        os.fsync(self.fd)

    def close(self):
        os.close(self.fd)


def _logical_sector(path: str) -> int:
    name = os.path.basename(os.path.realpath(path))
    if os.path.exists(f"/sys/class/block/{name}/partition"):
        raise ValueError(f"refusing {path}: a partition; only whole disks are erased")
    with open(f"/sys/class/block/{name}/queue/logical_block_size") as f:
        return int(f.read())


def utc_iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class StepLog(list):
    """A step log that stamps each entry with the clock time it was added (the report shows when each step ended)."""
    def append(self, entry):
        if isinstance(entry, dict):
            entry.setdefault("ended_at", utc_iso(time.time()))
        super().append(entry)


class _Errors:
    def __init__(self, limit: int):
        self.limit, self.write, self.read = limit, [], []

    def add(self, kind: str, offset: int):
        bad = getattr(self, kind)
        bad.append(offset)
        if len(bad) >= self.limit:
            raise Stop(f"Stopped: {kind}-error limit ({self.limit}) reached")


def _attempt(op, disk, offset, length, errs, kind):
    """Run op on a range; on error halve down to one sector; the smallest block gets TRIES attempts, then 1 error."""
    try:
        return op(offset, length)
    except OSError:
        if length > disk.sector:
            half = max(disk.sector, length // 2 // disk.sector * disk.sector)
            _attempt(op, disk, offset, half, errs, kind)
            _attempt(op, disk, offset + half, length - half, errs, kind)
            return None
    for _ in range(TRIES - 1):
        try:
            return op(offset, length)
        except OSError:
            pass
    errs.add(kind, offset)
    return None


class Heat:
    """Pause writing while the drive is too hot, continue once it cools (plan: "Temperature watch", our choice).

    temperature() returns °C or None; on the stick it is the smartctl reading the detection code already makes.
    Limits are lab-tuning knobs: 65 °C is below most NVMe drives' own warning level."""

    def __init__(self, temperature=None, pause_at=65, resume_at=55, check_every=60, give_up_after=30 * 60,
                 clock=time.monotonic, sleep=time.sleep):
        self.temperature, self.pause_at, self.resume_at = temperature, pause_at, resume_at
        self.check_every, self.give_up_after, self.clock, self.sleep = check_every, give_up_after, clock, sleep
        self.next_check, self.paused_seconds, self.unknown = 0, 0, False

    def _read(self):
        try:
            c = self.temperature()
        except Exception:  # a broken sensor read must never stop a wipe; it is reported instead
            c = None
        self.unknown |= c is None
        return c

    def check(self):
        if not self.temperature or self.clock() < self.next_check:
            return
        self.next_check = self.clock() + self.check_every
        c = self._read()
        if c is None or c < self.pause_at:
            return
        start = self.clock()
        while c is None or c > self.resume_at:
            if self.clock() - start >= self.give_up_after:
                self.paused_seconds += self.clock() - start
                raise Stop(f"Stopped: drive stayed above {self.resume_at} °C for {self.give_up_after // 60} minutes")
            self.sleep(self.check_every)
            c = self._read()
        self.paused_seconds += self.clock() - start


class Control:
    """Pause / cancel from the screen, checked before every block (plan: pause/resume/cancel during overwrite only)."""

    def __init__(self):
        self.running = threading.Event()
        self.running.set()
        self.cancelled = False

    def pause(self):
        self.running.clear()

    def resume(self):
        self.running.set()

    def cancel(self):
        self.cancelled = True
        self.running.set()

    def check(self):
        self.running.wait()
        if self.cancelled:
            raise Stop("Cancelled by technician")


def write_pass(disk: Disk, pattern, errs: _Errors, progress=None, tick=None):
    for off in range(0, disk.size, BLOCK):
        if tick:
            tick()
        n = min(BLOCK, disk.size - off)
        _attempt(lambda o, k: disk.pwrite(pattern.data(o, k), o), disk, off, n, errs, "write")
        if progress:
            progress(off + n, disk.size)
    try:
        disk.flush()
    except OSError:
        errs.add("write", disk.size)  # the drive did not confirm the pass reached the media


def sample_blocks(nblocks: int, pct: float, rng) -> list:
    """NIST sampling (10.4): equal sections, two pseudo-random blocks in each, adding up to pct of the disk."""
    want = math.ceil(nblocks * pct / 100)
    if want >= nblocks:
        return list(range(nblocks))
    sections = math.ceil(want / 2)
    picks = []
    for i in range(sections):
        lo, hi = i * nblocks // sections, (i + 1) * nblocks // sections
        picks += sorted(rng.sample(range(lo, hi), min(2, hi - lo)))
    return picks


def verify(disk: Disk, pattern, pct: float, rng, errs: _Errors, tick=None) -> int:
    """Read sampled blocks back; every mismatching or unreadable sector is one read error (R5). Returns blocks read."""
    blocks = sample_blocks(math.ceil(disk.size / BLOCK), pct, rng)
    for b in blocks:
        if tick:
            tick()
        off = b * BLOCK
        n = min(BLOCK, disk.size - off)

        def check(o, k):
            got = disk.pread(k, o)
            want = pattern.data(o, k)
            for s in range(0, k, disk.sector):
                if got[s:s + disk.sector] != want[s:s + disk.sector]:
                    errs.add("read", o + s)

        _attempt(check, disk, off, n, errs, "read")
    return len(blocks)


def _save(state_path, state):
    """Write the progress file atomically, so a power cut leaves either the old or the new one."""
    tmp = state_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, state_path)


def _load(state_path, standard, size):
    """Progress of an interrupted run of the same standard on a disk of the same size, else None (start afresh)."""
    try:
        with open(state_path) as f:
            s = json.load(f)
        return s if s["standard"] == standard and s["size_bytes"] == size else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def run(path: str, standard: str, verify_pct: float = 1, error_limit: int = 5, allow_block_device: bool = False,
        rng=None, progress=None, state_path: str = None, heat: Heat = None, control: Control = None) -> dict:
    """Erase path with a standard. Result is only "Erased" or "Not erased" (R1); any error → Not erased (R5).

    state_path (one file per drive, e.g. resume/<serial>.json on the stick): progress saved before each step, so a run
    cut off by a power loss restarts the interrupted step (plan 9.8). Errors of earlier attempts are carried over, so a
    resumed run can never hide them (R7). Only magnetic standards resume."""
    if standard not in STANDARDS:
        raise ValueError(f"unknown standard {standard}")
    if not 0 < verify_pct <= 100:
        raise ValueError("verification must be above 0% and at most 100%")
    disk = Disk(path, allow_block_device)
    if standard not in RESUMABLE:
        state_path = None
    errs, log, notes = _Errors(error_limit), StepLog(), []
    state = state_path and _load(state_path, standard, disk.size)
    if state:
        seed, first, attempt = state["seed"], state["step"], state["attempt"] + 1
        errs.write, errs.read = state["write_errors"], state["read_errors"]
        notes.append(f"Resumed at step {first + 1} after an interruption (attempt {attempt})")
    else:
        seed, first, attempt = (rng or random.SystemRandom()).getrandbits(64), 0, 1
    steps, vrng = plan(standard, random.Random(seed)), random.Random(seed + 1)
    writes = [p for k, p in steps[:first] if k == "write"]
    reason, last, done = None, writes[-1] if writes else None, False

    def tick():
        if control:
            control.check()
        if heat:
            heat.check()

    try:
        for i, (kind, pattern) in enumerate(steps):
            if i < first:
                continue
            if state_path:
                try:
                    _save(state_path, {"standard": standard, "size_bytes": disk.size, "seed": seed, "step": i,
                                       "attempt": attempt, "write_errors": errs.write, "read_errors": errs.read})
                except OSError as e:
                    notes.append(f"Resume after interruption is off: progress could not be saved ({e.strerror})")
                    state_path = None
            t = time.time()
            if kind == "write":
                write_pass(disk, pattern, errs, progress and (lambda d, s, i=i: progress(i, d, s)), tick)
                last = pattern
                log.append({"step": "overwrite", "pattern": pattern.label, "seconds": round(time.time() - t, 1)})
            else:
                if progress:
                    progress(i, 0, 0)
                n = verify(disk, last, verify_pct, vrng, errs, control and control.check)
                log.append({"step": "verify", "pattern": last.label, "blocks_read": n,
                            "seconds": round(time.time() - t, 1)})
        done = True
    except Stop as e:
        reason = str(e)
    finally:
        disk.close()
    if state_path:  # the job ended (Erased or Not erased); a crash never gets here, so its progress file stays
        try:
            os.remove(state_path)
        except OSError:
            pass
    if heat and heat.paused_seconds:
        notes.append(f"Paused {round(heat.paused_seconds / 60, 1)} min to let the drive cool down")
    if heat and heat.unknown:
        notes.append("Drive temperature could not always be read; the wipe was not paused for heat then")
    if done and (errs.write or errs.read):
        reason = f"{len(errs.write)} write error(s), {len(errs.read)} read error(s)"
    return {"result": "Erased" if done and not reason else "Not erased", "reason": reason,
            "standard": STANDARDS[standard][0], "size_bytes": disk.size, "sector_bytes": disk.sector,
            "verify_pct": verify_pct, "seed": seed, "attempt": attempt, "resumed_from_step": first if state else None,
            "notes": notes, "steps": log, "write_error_offsets": errs.write, "read_error_offsets": errs.read}


def run_many(jobs: list, max_parallel: int = 4) -> list:
    """Wipe several disks at once, one worker each (plan: "Many drives at once"). jobs = run() keyword arguments.

    Each disk gets its own result; an error on one never changes another's. A disk listed twice is refused.
    A crash of the whole engine leaves no result at all, which is never Erased (R7); progress files allow resume."""
    # ponytail: threads, so random-data generation shares one CPU core across drives; move to one process per drive
    # if the lab speed test shows aperiodic passes held back with several fast drives.
    seen = {}
    for j in jobs:
        st = os.stat(j["path"])
        key = st.st_rdev if stat.S_ISBLK(st.st_mode) else (st.st_dev, st.st_ino)
        if key in seen:
            raise ValueError(f"refusing: {j['path']} and {seen[key]} are the same disk")
        seen[key] = j["path"]

    def one(job):
        try:
            return {"path": job["path"], **run(**job)}
        except Exception as e:  # noqa: BLE001 - this drive fails, the others carry on
            return {"path": job["path"], "result": "Not erased", "reason": f"Engine error: {e}"}

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_parallel) as pool:
        return list(pool.map(one, jobs))
