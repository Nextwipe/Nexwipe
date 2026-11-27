"""The vendored station discovery code is a frozen copy. Run from eraser/: python3 -m unittest discover -s tests"""
import hashlib
import os
import sys
import tempfile
import unittest

ENGINE = os.path.join(os.path.dirname(__file__), "..", "engine")
sys.path.insert(0, ENGINE)
VENDORED = os.path.join(ENGINE, "nw_eraser", "vendored")


class VendoredTest(unittest.TestCase):
    def test_vendored_files_unchanged(self):
        with open(os.path.join(VENDORED, "VENDORED.sha256")) as f:
            lines = [l.split() for l in f if l.strip() and not l.startswith("#")]
        self.assertEqual({name for _, name in lines}, {"discovery.py", "capabilities.py", "safety.py"})
        for digest, name in lines:
            with open(os.path.join(VENDORED, name), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest, f"{name} was edited; vendored files are frozen")

    def test_vendored_discover_runs_on_empty_tree(self):
        from nw_eraser.vendored import discovery
        with tempfile.TemporaryDirectory() as root:
            p = discovery.discover(root, run=lambda argv: "")
        self.assertEqual(p["drives"], [])
        self.assertIn("no_internal_drives", [f["code"] for f in p["review_flags"]])

    def test_version(self):
        import nw_eraser
        self.assertEqual(nw_eraser.VERSION, "0.1.0-preview")


if __name__ == "__main__":
    unittest.main()
