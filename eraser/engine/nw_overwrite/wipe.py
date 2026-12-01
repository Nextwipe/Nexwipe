"""Run an overwrite standard over a whole disk, verify, and decide Erased / Not erased.

Plan: overwrite-engine.md ("How one pass runs", "Bad sectors and errors"), 10-verification (10.1, 10.2, 10.4),
11-errors-and-result (§11.1, rules R1 R3 R5 R6 R7). Not on the stick yet: erasing is switched on in a later part.
"""
import math
import mmap
import os
import random
import stat
import time

from .standards import BLOCK, STANDARDS, plan

TRIES = 3  # attempts on the smallest block before it counts as one error (Blancco §11.1)


class Stop(Exception):
    """Error limit reached: the job stops at once and is Not erased (R6)."""


class Disk:
    """A disk opened for direct I/O. Tests use a regular file; a block device needs allow_block_device=True."""

    def __init__(self, path: str, allow_block_device: bool = False):
        mode = os.stat(path).st_mode
        is_blk = stat.S_ISBLK(mode)
        if not (stat.S_ISREG(mode) or (is_blk and allow_block_device)):
            raise ValueError(f"refusing {path}: not a regular file" + ("" if is_blk else " or block device"))
        flags = os.O_RDWR | (getattr(os, "O_DIRECT", 0) if is_blk else 0)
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


def write_pass(disk: Disk, pattern, errs: _Errors, progress=None):
    for off in range(0, disk.size, BLOCK):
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


def verify(disk: Disk, pattern, pct: float, rng, errs: _Errors) -> int:
    """Read sampled blocks back; every mismatching or unreadable sector is one read error (R5). Returns blocks read."""
    blocks = sample_blocks(math.ceil(disk.size / BLOCK), pct, rng)
    for b in blocks:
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


def run(path: str, standard: str, verify_pct: float = 1, error_limit: int = 5, allow_block_device: bool = False,
        rng=None, progress=None) -> dict:
    """Erase path with a standard. Result is only "Erased" or "Not erased" (R1); any error → Not erased (R5)."""
    if standard not in STANDARDS:
        raise ValueError(f"unknown standard {standard}")
    if not 0 < verify_pct <= 100:
        raise ValueError("verification must be above 0% and at most 100%")
    rng = rng or random.SystemRandom()
    verify_seed = rng.getrandbits(64)
    vrng = random.Random(verify_seed)
    steps, errs, log = plan(standard, rng), _Errors(error_limit), []
    reason, last, done = None, None, False
    disk = Disk(path, allow_block_device)
    try:
        for i, (kind, pattern) in enumerate(steps):
            t = time.time()
            if kind == "write":
                write_pass(disk, pattern, errs, progress and (lambda d, s, i=i: progress(i, d, s)))
                last = pattern
                log.append({"step": "overwrite", "pattern": pattern.label, "seconds": round(time.time() - t, 1)})
            else:
                n = verify(disk, last, verify_pct, vrng, errs)
                log.append({"step": "verify", "pattern": last.label, "blocks_read": n,
                            "seconds": round(time.time() - t, 1)})
        done = True
    except Stop as e:
        reason = str(e)
    finally:
        disk.close()
    if done and (errs.write or errs.read):
        reason = f"{len(errs.write)} write error(s), {len(errs.read)} read error(s)"
    return {"result": "Erased" if done and not reason else "Not erased", "reason": reason,
            "standard": STANDARDS[standard][0], "size_bytes": disk.size, "sector_bytes": disk.sector,
            "verify_pct": verify_pct, "verify_seed": verify_seed, "steps": log,
            "write_error_offsets": errs.write, "read_error_offsets": errs.read}
