"""The eraser's read-only command allow-list. Run from eraser/: python3 -m unittest discover -s tests"""
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_eraser import allowlist  # noqa: E402
from nw_eraser.allowlist import Refused, check, run  # noqa: E402


def popen(done):
    """Fake subprocess.Popen that finishes like the given CompletedProcess."""
    m = mock.MagicMock()
    m.return_value.communicate.return_value = (done.stdout, done.stderr)
    m.return_value.returncode = done.returncode
    return m

ALLOWED = [
    "smartctl -i -j /dev/sda", "smartctl -a -j /dev/nvme0n1",
    "hdparm -I /dev/sda", "hdparm -N /dev/sdb", "hdparm --dco-identify /dev/sda",
    "nvme id-ctrl /dev/nvme0 -o json", "nvme list-ns /dev/nvme0 -o json", "nvme list-ns /dev/nvme1 -a -o json",
    "nvme id-ns /dev/nvme0n1 -o json", "nvme show-regs /dev/nvme0 -o json", "nvme get-feature /dev/nvme0n2 -f 0x84 -o json",
    "sedutil-cli --query /dev/sda", "sedutil-cli --query /dev/nvme0n1",
    "nvme get-log /dev/nvme0 --log-id=21 --log-len=16 --raw-binary",
    "nvme security-recv /dev/nvme0 --secp=1 --spsp=1 --size=2048 --al=2048 --raw-binary",
    "mmc extcsd read /dev/mmcblk0",
    "dmidecode -t 17",
]

# Every one of these can erase, change or unlock a drive (or escapes the list). All must be refused.
REFUSED = [
    "hdparm --security-erase x /dev/sda", "hdparm --security-erase-enhanced x /dev/sda",
    "hdparm --sanitize-crypto-scramble /dev/sda", "hdparm --sanitize-block-erase /dev/sda",
    "hdparm -N p1000 /dev/sda", "hdparm -N 1000 /dev/sda", "hdparm --dco-restore /dev/sda", "hdparm --dco-freeze /dev/sda",
    "hdparm --security-set-pass x /dev/sda", "hdparm --security-disable x /dev/sda", "hdparm --security-unlock x /dev/sda",
    "hdparm -I /dev/sda --yes-i-know-what-i-am-doing", "hdparm --trim-sector-ranges 0:10 /dev/sda", "hdparm -I /dev/sda1",
    "nvme format /dev/nvme0n1", "nvme sanitize /dev/nvme0", "nvme create-ns /dev/nvme0", "nvme delete-ns /dev/nvme0",
    "nvme attach-ns /dev/nvme0", "nvme detach-ns /dev/nvme0", "nvme set-feature /dev/nvme0 -f 0x84",
    "nvme get-feature /dev/nvme0n1 -f 0x84 -v 1 -o json", "nvme write-zeroes /dev/nvme0n1", "nvme admin-passthru /dev/nvme0",
    "nvme id-ctrl /dev/nvme0n1p1 -o json", "nvme security-send /dev/nvme0 --secp=1 --spsp=1",
    "nvme get-log /dev/nvme0 --log-id=21 --log-len=16 --raw-binary --lsp=1",
    "nvme security-recv /dev/nvme0 --secp=2 --spsp=1 --size=2048 --al=2048 --raw-binary",
    "sedutil-cli --revertTPer x /dev/sda", "sedutil-cli --PSIDrevert x /dev/sda", "sedutil-cli --initialSetup x /dev/sda",
    "smartctl -t long /dev/sda", "smartctl -s on /dev/sda", "smartctl -i -j /dev/sda --set=wcache,off",
    "mmc erase discard 0 10 /dev/mmcblk0", "mmc extcsd write 0 0 /dev/mmcblk0",
    "dd if=/dev/zero of=/dev/sda", "blkdiscard /dev/sda", "wipefs -a /dev/sda", "shred /dev/sda",
    "sh -c hdparm", "bash", "hdparm -I /dev/sda;rm", "hdparm -I /dev/../sda",
]


class AllowlistTest(unittest.TestCase):
    def test_raw_binary_output_survives(self):
        done = subprocess.CompletedProcess([], 0, bytes(range(256)), b"")
        with mock.patch.object(allowlist.shutil, "which", return_value="/usr/sbin/nvme"), \
             mock.patch.object(allowlist.subprocess, "Popen", popen(done)):
            out, why = run("nvme get-log /dev/nvme0 --log-id=21 --log-len=16 --raw-binary".split())
        self.assertIsNone(why)
        self.assertEqual(out.encode("latin-1"), bytes(range(256)))

    def test_each_allowed_shape_passes(self):
        for cmd in ALLOWED:
            with self.subTest(cmd=cmd):
                check(cmd.split(" "))

    def test_refuses_erase_forms(self):
        for cmd in REFUSED:
            with self.subTest(cmd=cmd):
                with self.assertRaises(Refused):
                    check(cmd.split(" "))

    def test_refuses_empty(self):
        with self.assertRaises(Refused):
            check([])

    def test_refused_command_is_never_started(self):
        with mock.patch.object(subprocess, "Popen") as r:
            with self.assertRaises(Refused):
                run(["nvme", "format", "/dev/nvme0n1"])
            r.assert_not_called()

    def test_missing_tool_reason(self):
        with mock.patch.object(allowlist.shutil, "which", return_value=None):
            self.assertEqual(run(["hdparm", "-I", "/dev/sda"]), ("", "tool not on this stick"))

    def test_timeout_is_unknown(self):
        with mock.patch.object(allowlist.shutil, "which", return_value="/usr/sbin/hdparm"), \
             mock.patch.object(subprocess, "Popen", **{"return_value.communicate.side_effect": subprocess.TimeoutExpired("hdparm", 20)}):
            self.assertEqual(run(["hdparm", "-I", "/dev/sda"]), ("", "timed out"))

    def test_stuck_tool_is_abandoned(self):
        # a tool stuck in the kernel on a dying drive ignores kill; the scan must not wait for it forever
        class Stuck:
            returncode = None
            def __init__(self, *a, **k): pass
            def communicate(self, timeout=None):
                raise subprocess.TimeoutExpired("hdparm", timeout)
            def kill(self): pass
            def wait(self, timeout=None):
                if timeout is None:
                    raise AssertionError("waited forever on a stuck tool")
                raise subprocess.TimeoutExpired("hdparm", timeout)
            def __enter__(self): return self
            def __exit__(self, *a): self.wait()
        with mock.patch.object(allowlist.shutil, "which", return_value="/usr/sbin/hdparm"), \
             mock.patch.object(subprocess, "Popen", Stuck):
            self.assertEqual(run(["hdparm", "-I", "/dev/sda"]), ("", "timed out"))

    def test_failure_reason(self):
        done = subprocess.CompletedProcess([], 2, stdout="", stderr="SG_IO: bad\nmore\n")
        with mock.patch.object(allowlist.shutil, "which", return_value="/usr/sbin/hdparm"), \
             mock.patch.object(subprocess, "Popen", popen(done)) as r:
            self.assertEqual(run(["hdparm", "-I", "/dev/sda"]), ("", "exit 2: SG_IO: bad"))
            self.assertNotIn("shell", r.call_args.kwargs)
            self.assertEqual(r.return_value.communicate.call_args.kwargs["timeout"], 20)

    def test_smartctl_health_bits_keep_data(self):
        # smartctl exit bits 0-1 = could not run/open; higher bits = drive problems, JSON still complete
        with mock.patch.object(allowlist.shutil, "which", return_value="/x"):
            with mock.patch.object(subprocess, "Popen", popen(subprocess.CompletedProcess([], 8, stdout="{}", stderr=""))):
                self.assertEqual(run(["smartctl", "-a", "-j", "/dev/sda"]), ("{}", None))
            with mock.patch.object(subprocess, "Popen", popen(subprocess.CompletedProcess([], 2, stdout="{}", stderr="open failed"))):
                self.assertEqual(run(["smartctl", "-a", "-j", "/dev/sda"]), ("", "exit 2: open failed"))

    def test_success_returns_stdout(self):
        done = subprocess.CompletedProcess([], 0, stdout="ok\n", stderr="")
        with mock.patch.object(allowlist.shutil, "which", return_value="/x"), mock.patch.object(subprocess, "Popen", popen(done)):
            self.assertEqual(run(["dmidecode", "-t", "17"]), ("ok\n", None))


if __name__ == "__main__":
    unittest.main()
