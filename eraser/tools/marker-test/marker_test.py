#!/usr/bin/env python3
"""NexWipe marker test (part 5) — an independent check that an erase left nothing behind.

Runs from an Ubuntu "Try Ubuntu" stick, never from a NexWipe stick, and never uses NexWipe's erase code.
    sudo python3 marker_test.py fill    # DESTROYS the chosen drive: fills it with marker words and files
    sudo python3 marker_test.py check   # reads only: searches every byte for markers, then runs PhotoRec
Only internal drives are offered (no USB, no removable, nothing mounted — so never the Ubuntu stick), and the
operator must type the drive's serial number exactly. Use only on DISPOSABLE lab drives.
Design: docs/superpowers/specs/2026-12-16-eraser-m1-part5-report-and-marker-test-design.md
"""
import io
import os
import secrets
import struct
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib

MARK = b"NWMARK-"
BLOCK = 4096
FILE_MB = 64
RAW_POINTS = 1000
SKIP = ("ram", "sr", "zram", "dm-", "md", "fd", "nbd")
# Test switch: only the CI test sets it, and even then only loop devices (files posing as disks) are accepted.
ALLOW_LOOP = os.environ.get("NWMARK_ALLOW_LOOP") == "1"


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _held(base: str, name: str) -> bool:
    """In use without a mount line: LVM, LUKS or RAID holds the disk or one of its partitions."""
    dirs = [base] + [os.path.join(base, p) for p in os.listdir(base) if p.startswith(name)]
    return any(os.listdir(os.path.join(d, "holders")) for d in dirs if os.path.isdir(os.path.join(d, "holders")))


def internal_drives(sys_block="/sys/block", mounts=None, udev="/run/udev/data", allow_loop=False, swaps=None) -> list:
    """Whole disks that may be filled/checked: not USB, not removable, nothing on them mounted, held or swapped to."""
    if mounts is None:
        mounts = _read("/proc/mounts")
    if swaps is None:
        swaps = _read("/proc/swaps")
    mounts += "\n" + "\n".join(line for line in swaps.splitlines() if line.startswith("/dev/"))
    mounted = {line.split()[0] for line in mounts.splitlines() if line.startswith("/dev/")}
    out = []
    for name in sorted(os.listdir(sys_block)):
        if name.startswith(SKIP) or (name.startswith("loop") and not allow_loop):
            continue
        base = os.path.join(sys_block, name)
        if _read(os.path.join(base, "removable")) != "0" or "/usb" in os.path.realpath(base):
            continue
        if _held(base, name) or any(m == f"/dev/{name}" or m.startswith(f"/dev/{name}p") or (m.startswith(f"/dev/{name}") and
               m[len(name) + 5:].isdigit()) for m in mounted):
            continue
        serial = ""
        for line in _read(os.path.join(udev, "b" + _read(os.path.join(base, "dev")))).splitlines():
            if line.startswith("E:ID_SERIAL_SHORT="):
                serial = line.split("=", 1)[1]
        serial = serial or _read(os.path.join(base, "device", "serial")) or (name if name.startswith("loop") else "")
        size = int(_read(os.path.join(base, "size")) or 0) * 512
        out.append({"name": name, "dev": f"/dev/{name}", "model": _read(os.path.join(base, "device", "model")) or "?",
                    "serial": serial, "size": size})
    return out


def pick(drives: list, typed: str):
    typed = (typed or "").strip()
    return next((d for d in drives if typed and d["serial"] == typed), None)


def search(path: str, chunk: int = 4 << 20, progress=None) -> tuple:
    """Reads the whole device or file; returns (number of markers found, offsets of the first 20).
    Each piece read is dropped from Linux's memory cache at once: reading a whole drive through the cache froze
    live Ubuntu (7 GB RAM) on the Dell, 2026-12-21. progress(bytes_read) is called after every piece."""
    count, first, offset, tail = 0, [], 0, b""
    with open(path, "rb", buffering=0) as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            buf = tail + data
            start = offset - len(tail)
            i = buf.find(MARK)
            while i != -1:
                count += 1
                if len(first) < 20:
                    first.append(start + i)
                i = buf.find(MARK, i + 1)
            tail = buf[-(len(MARK) - 1):]  # a marker cut by the read boundary is found in the next round
            if hasattr(os, "posix_fadvise"):
                os.posix_fadvise(f.fileno(), offset, len(data), os.POSIX_FADV_DONTNEED)
            offset += len(data)
            if progress:
                progress(offset)
    return count, first


def passed(markers: int, recovered) -> bool:
    """PASS only when no marker is on the drive AND PhotoRec finished and brought back no marked file."""
    return markers == 0 and recovered == 0


def photorec_needed(markers: int) -> bool:
    """Markers on the drive already mean FAIL. PhotoRec would then recover thousands of files into Ubuntu's
    RAM-backed /tmp and freeze the laptop (Dell, 2026-12-18), so it runs only when the drive looks clean."""
    return markers == 0


def _block(tag: str) -> bytes:
    return (MARK + tag.encode()).ljust(BLOCK, b".")


def real_file(kind: str, text: bytes) -> bytes:
    """A small but complete PDF, PNG or ZIP (Word documents are ZIPs) holding the marker text, so recovery tools
    (PhotoRec checks a file's structure, not only its first bytes) treat it as a real file."""
    if kind == "pdf":
        body = b"%PDF-1.4\n1 0 obj <</Type/Catalog/Pages 2 0 R>> endobj\n2 0 obj <</Type/Pages/Kids[]/Count 0>> endobj\n"
        body += b"3 0 obj <</Length %d>> stream\n" % len(text) + text + b"\nendstream endobj\n"
        xref = len(body)
        return body + b"xref\n0 1\n0000000000 65535 f \ntrailer <</Size 4/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % xref
    if kind == "png":
        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
                + chunk(b"tEXt", b"Comment\0" + text) + chunk(b"IDAT", zlib.compress(b"\0\0")) + chunk(b"IEND", b""))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("word/document.xml", text)
    return buf.getvalue()


def _run(*argv):
    print("  $ " + " ".join(argv), flush=True)
    subprocess.run(argv, check=True)


def _choose(verb: str) -> dict:
    drives = internal_drives(allow_loop=ALLOW_LOOP)
    if not drives:
        sys.exit("No internal drive found that is safe to use (USB, removable and mounted drives are never offered).")
    print("Internal drives:")
    for d in drives:
        print(f"  {d['dev']:14} {d['model']:28} serial {d['serial'] or '(none)':22} {d['size'] / 1e9:.0f} GB")
    typed = os.environ.get("NWMARK_SERIAL") if ALLOW_LOOP else None
    if typed is None:
        typed = input(f"\nType the serial number of the drive to {verb} (exactly as shown): ")
    d = pick(drives, typed)
    if not d:
        sys.exit("That serial number does not match any drive listed. Nothing was done.")
    return d


def fill() -> int:
    d = _choose("FILL (everything on it will be destroyed)")
    run = secrets.token_hex(4)
    print(f"\nRun {run}: writing marker blocks directly onto {d['dev']} (start, end and {RAW_POINTS} points across)…")
    with open(d["dev"], "r+b", buffering=0) as f:
        size = d["size"] or f.seek(0, 2)
        spots = [0, size - (1 << 20)] + [(size * i // RAW_POINTS) // BLOCK * BLOCK for i in range(1, RAW_POINTS)]
        for n, at in enumerate(spots):
            count = 256 if n < 2 else 1  # the first and last MiB in full
            f.seek(at)
            f.write(b"".join(_block(f"{run}-raw-{n}-{k}") for k in range(count)))
        os.fsync(f.fileno())
    _run("parted", "-s", d["dev"], "mklabel", "gpt", "mkpart", "nwmark", "ext4", "1MiB", "100%")
    _run("udevadm", "settle")
    if d["name"].startswith("loop"):
        _run("partx", "-u", d["dev"])
    part = subprocess.run(["lsblk", "-lnpo", "NAME", d["dev"]], capture_output=True, text=True,
                          check=True).stdout.split()[1]
    _run("mkfs.ext4", "-F", "-q", "-L", "NWMARK", part)
    mnt = tempfile.mkdtemp(prefix="nwmark-")
    _run("mount", part, mnt)
    written, n = 0, 0
    try:
        st = os.statvfs(mnt)
        target = int(st.f_blocks * st.f_frsize * 0.8)
        step = (FILE_MB + 3) << 20  # one 64 MiB file + three 1 MiB real-format files
        while written + step <= target:
            blocks = b"".join(_block(f"{run}-f{n}-b{k}") for k in range(FILE_MB * 256))
            with open(os.path.join(mnt, f"nwmark-{n:06d}.bin"), "wb") as f:
                f.write(blocks)
            for kind, ext in (("pdf", ".pdf"), ("png", ".png"), ("zip", ".docx")):  # 1 MiB of markers in each
                with open(os.path.join(mnt, f"nwmark-{n:06d}{ext}"), "wb") as f:
                    f.write(real_file(kind, blocks[:1 << 20]))
            written += step
            n += 1
            if n % 50 == 0:
                print(f"  {written / 1e9:.1f} GB written", flush=True)
        os.sync()
    finally:
        _run("umount", mnt)
        os.rmdir(mnt)
    print(f"\nFILL DONE. Run {run} · {d['model']} · serial …{d['serial'][-4:]} · {n} files, {written / 1e9:.1f} GB "
          f"+ {len(spots)} raw marker spots.\nPhotograph this screen.")
    return 0


def check() -> int:
    d = _choose("CHECK (read only)")
    t = time.time()
    print(f"\nReading every byte of {d['dev']} ({d['size'] / 1e9:.0f} GB)… this takes a while.", flush=True)
    step = [0]

    def shown(done):
        if done - step[0] >= 5e9:
            step[0] = done
            print(f"  {done / 1e9:.0f} of {d['size'] / 1e9:.0f} GB read ({time.time() - t:.0f} s)", flush=True)

    count, first = search(d["dev"], progress=shown)
    print(f"  markers found: {count}  ({time.time() - t:.0f} s)")
    recovered = None
    if os.environ.get("NWMARK_NO_PHOTOREC") == "1" and ALLOW_LOOP:
        print("  PhotoRec skipped (test run)")
    elif not photorec_needed(count) and not (ALLOW_LOOP and os.environ.get("NWMARK_FORCE_PHOTOREC") == "1"):
        print("  PhotoRec not run: markers are already on the drive, so the result is FAIL")
    elif not shutil.which("photorec"):
        print("  PhotoRec is not installed: run  sudo apt install testdisk  and check again.")
        return 2
    else:
        out = tempfile.mkdtemp(prefix="nw-photorec-")
        rc = subprocess.run(["photorec", "/log", "/d", os.path.join(out, "rec"), "/cmd", d["dev"],
                             "partition_none,fileopt,everything,enable,search"], check=False,
                            stdin=subprocess.DEVNULL).returncode
        recovered = 0
        for root, _, files in os.walk(out):
            for name in files:
                p = os.path.join(root, name)
                if name != "photorec.log" and search(p)[0]:
                    recovered += 1
        shutil.rmtree(out, ignore_errors=True)
        print(f"  files PhotoRec brought back that hold markers: {recovered}")
        if rc != 0:
            print(f"  PhotoRec did not finish (exit {rc}): the check is not complete")
            recovered = None
    skipped = os.environ.get("NWMARK_NO_PHOTOREC") == "1" and ALLOW_LOOP
    ok = passed(count, 0 if skipped else recovered)
    lines = [f"NexWipe marker test {time.strftime('%Y-%m-%d %H:%M:%S')}", f"drive {d['model']} serial …{d['serial'][-4:]}",
             f"markers found on the drive: {count}", f"first offsets: {first}",
             f"recovered files holding markers: {recovered if recovered is not None else 'PhotoRec did not finish'}",
             "RESULT: PASS (no marker found)" if ok else
             "RESULT: FAIL (markers found — data remains)" if count or recovered else
             "RESULT: NOT COMPLETE (PhotoRec did not finish — run the check again)"]
    report = os.path.expanduser(f"~{os.environ.get('SUDO_USER', '')}/nwmark-check-{time.strftime('%Y%m%d-%H%M%S')}.txt")
    try:
        with open(report, "w") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        report = "(could not save)"
    print("\n" + "\n".join(lines) + f"\nSaved: {report}\nPhotograph this screen.")
    return 0 if ok else 1


def main(argv) -> int:
    if len(argv) != 1 or argv[0] not in ("fill", "check"):
        print(__doc__)
        return 2
    if os.geteuid() != 0:
        sys.exit("Run with sudo:  sudo python3 marker_test.py " + argv[0])
    return fill() if argv[0] == "fill" else check()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
