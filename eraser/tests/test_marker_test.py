"""Marker test tool (part 5, runs from Ubuntu, never on a NexWipe stick). Run from eraser/:
python3 -m unittest discover -s tests"""
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools", "marker-test"))
import marker_test as M  # noqa: E402

CHUNK = 64 * 1024


class Search(unittest.TestCase):
    def disk(self, data: bytes) -> str:
        fd, path = tempfile.mkstemp()
        os.write(fd, data)
        os.close(fd)
        self.addCleanup(os.unlink, path)
        return path

    def test_search_finds_marker_across_chunk_boundary(self):
        data = bytearray(CHUNK * 3)
        at = CHUNK - 3  # "NWM" in one read, "ARK-" in the next
        data[at:at + 12] = b"NWMARK-ab12-"
        self.assertEqual(M.search(self.disk(bytes(data)), chunk=CHUNK), (1, [at]))

    def test_search_finds_marker_in_last_bytes(self):
        data = bytearray(CHUNK * 2 + 100)
        data[-7:] = M.MARK
        self.assertEqual(M.search(self.disk(bytes(data)), chunk=CHUNK), (1, [len(data) - 7]))

    def test_search_clean_file_none(self):
        rnd = bytearray(random.Random(5).randbytes(CHUNK * 4))
        rnd = rnd.replace(M.MARK, b"xxxxxxx")
        self.assertEqual(M.search(self.disk(bytes(rnd)), chunk=CHUNK), (0, []))
        self.assertEqual(M.search(self.disk(bytes(CHUNK * 2)), chunk=CHUNK), (0, []))

    def test_search_drops_read_data_from_memory_cache(self):
        # Dell 2026-12-21: reading 128 GB through the page cache froze live Ubuntu (7 GB RAM) during the check.
        calls = []
        from unittest import mock
        with mock.patch.object(M.os, "posix_fadvise", lambda fd, off, n, adv: calls.append((off, n)), create=True), \
             mock.patch.object(M.os, "POSIX_FADV_DONTNEED", 4, create=True):
            M.search(self.disk(bytes(CHUNK * 3)), chunk=CHUNK)
        self.assertEqual(calls, [(0, CHUNK), (CHUNK, CHUNK), (2 * CHUNK, CHUNK)])

    def test_search_reports_progress(self):
        seen = []
        M.search(self.disk(bytes(CHUNK * 3)), chunk=CHUNK, progress=seen.append)
        self.assertEqual(seen[-1], CHUNK * 3)

    def test_search_counts_all_keeps_first_20(self):
        data = (b"NWMARK-x" + bytes(4088)) * 50
        count, first = M.search(self.disk(data), chunk=CHUNK)
        self.assertEqual((count, len(first), first[1]), (50, 20, 4096))


class RealFiles(unittest.TestCase):
    def test_real_files_are_valid_and_hold_markers(self):
        import io, struct, zipfile, zlib
        text = b"NWMARK-ab12-f0-b0".ljust(8192, b".")
        z = zipfile.ZipFile(io.BytesIO(M.real_file("zip", text)))
        self.assertEqual(z.read("word/document.xml"), text)
        pdf = M.real_file("pdf", text)
        self.assertTrue(pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF") and text in pdf)
        x = int(pdf.split(b"startxref\n")[1].split(b"\n")[0])
        self.assertTrue(pdf[x:].startswith(b"xref"))
        png, i, kinds = M.real_file("png", text), 8, []
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        while i < len(png):
            n = struct.unpack(">I", png[i:i + 4])[0]
            t, d = png[i + 4:i + 8], png[i + 8:i + 8 + n]
            self.assertEqual(struct.unpack(">I", png[i + 8 + n:i + 12 + n])[0], zlib.crc32(t + d))
            kinds.append(t)
            i += 12 + n
        self.assertEqual(kinds, [b"IHDR", b"tEXt", b"IDAT", b"IEND"])
        self.assertIn(text, png)


class Verdict(unittest.TestCase):
    def test_pass_only_when_photorec_finished_clean(self):
        self.assertTrue(M.passed(0, 0))
        self.assertFalse(M.passed(0, None))   # PhotoRec crashed or did not finish
        self.assertFalse(M.passed(1, 0))
        self.assertFalse(M.passed(0, 2))

    def test_photorec_only_when_drive_looks_clean(self):
        # Dell 2026-12-18: PhotoRec on a filled drive recovered ~1,500 files into RAM-backed /tmp and froze Ubuntu.
        self.assertTrue(M.photorec_needed(0))
        self.assertFalse(M.photorec_needed(189175))


class Drives(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sys = os.path.join(self.tmp.name, "sys")
        self.udev = os.path.join(self.tmp.name, "udev")
        os.makedirs(self.udev)

    def disk(self, name, path, removable="0", model="Disk", serial="SN1", dev="259:0"):
        real = os.path.join(self.tmp.name, "devices", path.strip("/"), name)
        os.makedirs(os.path.join(real, "device"))
        for f, v in (("removable", removable), ("size", "250069680"), ("dev", dev), ("device/model", model)):
            with open(os.path.join(real, f), "w") as fh:
                fh.write(v + "\n")
        with open(os.path.join(self.udev, "b" + dev), "w") as fh:
            fh.write(f"E:ID_SERIAL_SHORT={serial}\n")
        os.makedirs(self.sys, exist_ok=True)
        os.symlink(real, os.path.join(self.sys, name))

    def names(self, mounts="", allow_loop=False):
        return [d["name"] for d in M.internal_drives(self.sys, mounts, self.udev, allow_loop=allow_loop)]

    def test_internal_drives_excludes_usb_removable_mounted(self):
        self.disk("nvme0n1", "pci0000:00/0000:00:01.1/nvme/nvme0", serial="TESTSN00002", dev="259:0")
        self.disk("sda", "pci0000:00/usb1/1-1/host0", dev="8:0")                         # USB stick
        self.disk("sdb", "pci0000:00/ata1/host1", removable="1", dev="8:16")              # removable
        self.disk("sdc", "pci0000:00/ata2/host2", dev="8:32")                             # Ubuntu runs from it
        self.disk("sr0", "pci0000:00/ata3/host3", dev="11:0")                             # DVD drive
        self.assertEqual(self.names("/dev/sdc1 /cdrom iso9660 ro 0 0\n"), ["nvme0n1"])
        d = M.internal_drives(self.sys, "", self.udev)[0]
        self.assertEqual((d["serial"], d["model"], d["size"]), ("TESTSN00002", "Disk", 250069680 * 512))

    def test_drives_in_use_without_a_mount_line_excluded(self):
        self.disk("nvme0n1", "pci0000:00/nvme/nvme0", dev="259:0")
        self.disk("sda", "pci0000:00/ata1/host1", dev="8:0")      # LVM / LUKS holds its partition
        self.disk("sdb", "pci0000:00/ata2/host2", dev="8:16")     # swap on a partition
        os.makedirs(os.path.join(self.sys, "sda", "sda2", "holders", "dm-0"))
        self.assertEqual([d["name"] for d in M.internal_drives(self.sys, "", self.udev,
                          swaps="Filename Type Size Used Priority\n/dev/sdb3 partition 1 0 -2\n")], ["nvme0n1"])

    def test_loop_only_with_switch(self):
        self.disk("loop0", "virtual/block", dev="7:0")
        self.assertEqual(self.names(), [])
        self.assertEqual(self.names(allow_loop=True), ["loop0"])
        self.disk("nvme0n1", "pci0000:00/nvme/nvme0", dev="259:0")
        self.assertEqual(self.names(allow_loop=True), ["loop0", "nvme0n1"])

    def test_pick_needs_exact_serial(self):
        self.disk("nvme0n1", "pci0000:00/nvme/nvme0", serial="TESTSN00002", dev="259:0")
        drives = M.internal_drives(self.sys, "", self.udev)
        self.assertEqual(M.pick(drives, "TESTSN00002")["name"], "nvme0n1")
        for typed in ("testsn00002", "TESTSN0000", "", "nvme0n1"):
            self.assertIsNone(M.pick(drives, typed), typed)


if __name__ == "__main__":
    unittest.main()
