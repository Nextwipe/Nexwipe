"""Overwrite engine against real Linux block devices (CI only, needs root): loop devices with 512- and 4096-byte
sectors, and a device-mapper disk with unreadable/unwritable sectors (dm "error" target).
Run from eraser/: sudo python3 tests/kernel_check.py
"""
import os
import random
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_overwrite import wipe  # noqa: E402
from nw_overwrite.standards import plan  # noqa: E402

MB = 1 << 20


def sh(*argv, input=None):
    return subprocess.run(argv, check=True, capture_output=True, text=True, input=input).stdout.strip()


def last_pattern(standard, seed):
    run_seed = random.Random(seed).getrandbits(64)  # run() plans from Random(run_seed)
    return [p for k, p in plan(standard, random.Random(run_seed)) if k == "write"][-1]


def read_all(dev):
    sh("blockdev", "--flushbufs", dev)
    with open(dev, "rb") as f:
        return f.read()


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    return ok


def main():
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        backing = os.path.join(tmp, "disk.img")
        with open(backing, "wb") as f:
            f.write(b"SECRET DATA ".ljust(512, b".") * (64 * MB // 512))

        for sector in (512, 4096):
            loop = sh("losetup", "--find", "--show", "--sector-size", str(sector), backing)
            try:
                for standard in ("hmg_is5_lower", "aperiodic_random", "dod_5220_22_m"):
                    r = wipe.run(loop, standard, verify_pct=100, allow_block_device=True, rng=random.Random(9))
                    data = read_all(loop)
                    results.append(check(f"{standard} on {sector}-byte loop: {r['result']}",
                                         r["result"] == "Erased" and r["sector_bytes"] == sector
                                         and data == last_pattern(standard, 9).data(0, len(data))
                                         and b"SECRET" not in data))
            finally:
                sh("losetup", "-d", loop)

        loop = sh("losetup", "--find", "--show", backing)
        total = 64 * MB // 512
        bad = (20000, 90001)  # 512-byte sectors made to fail by the kernel
        table = (f"0 {bad[0]} linear {loop} 0\n{bad[0]} 1 error\n{bad[0] + 1} {bad[1] - bad[0] - 1} linear {loop} {bad[0] + 1}\n"
                 f"{bad[1]} 1 error\n{bad[1] + 1} {total - bad[1] - 1} linear {loop} {bad[1] + 1}\n")
        sh("udevadm", "settle")
        sh("dmsetup", "create", "nwbad", input=table)
        try:
            dev = "/dev/mapper/nwbad"
            r = wipe.run(dev, "hmg_is5_lower", verify_pct=100, allow_block_device=True, error_limit=100)
            want = [s * 512 for s in bad]
            results.append(check(f"2 bad sectors: {r['result']}, write {r['write_error_offsets']}, read {r['read_error_offsets']}",
                                 r["result"] == "Not erased" and r["write_error_offsets"] == want
                                 and r["read_error_offsets"] == want))
            data = read_all(loop)  # every reachable sector still overwritten
            results.append(check("reachable sectors erased around bad ones",
                                 data.count(b"\x00") == 64 * MB - 512 * len(bad)))
            clean_file = os.path.join(tmp, "clean.img")
            with open(clean_file, "wb") as f:
                f.write(b"SECRET DATA ".ljust(512, b".") * (64 * MB // 512))
            clean = sh("losetup", "--find", "--show", clean_file)
            try:
                rs = wipe.run_many([{"path": clean, "standard": "dod_5220_22_m", "allow_block_device": True},
                                    {"path": dev, "standard": "dod_5220_22_m", "allow_block_device": True}])
                results.append(check(f"two disks at once: {[x['result'] for x in rs]}",
                                     [x["result"] for x in rs] == ["Erased", "Not erased"]
                                     and b"SECRET" not in read_all(clean)))
            finally:
                sh("losetup", "-d", clean)
            r = wipe.run(dev, "hmg_is5_lower", allow_block_device=True, error_limit=2)
            results.append(check(f"error limit 2: {r['reason']}", r["result"] == "Not erased"
                                 and r["reason"] == "Stopped: write-error limit (2) reached"))
        finally:
            sh("udevadm", "settle")
            sh("dmsetup", "remove", "--retry", "nwbad")
            sh("losetup", "-d", loop)
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
