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

    def test_search_counts_all_keeps_first_20(self):
        data = (b"NWMARK-x" + bytes(4088)) * 50
        count, first = M.search(self.disk(data), chunk=CHUNK)
        self.assertEqual((count, len(first), first[1]), (50, 20, 4096))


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
