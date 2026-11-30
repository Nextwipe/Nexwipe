"""The command line: python3 -m nw_eraser json|serve. Run from eraser/: python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
ENGINE = os.path.abspath(os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from fake_laptop import build  # noqa: E402


def nw(*args, root):
    env = {"PYTHONPATH": ENGINE, "NW_ROOT": root, "PATH": "/nonexistent"}   # no tools: everything read from the tree
    return subprocess.run([sys.executable, "-m", "nw_eraser", *args], capture_output=True, text=True, env=env, timeout=30)


class MainTest(unittest.TestCase):
    def test_json_prints_report(self):
        with tempfile.TemporaryDirectory() as root:
            build(root)
            p = nw("json", root=root)
        self.assertEqual(p.returncode, 0, p.stderr)
        rep = json.loads(p.stdout)
        self.assertEqual([d["name"] for d in rep["drives"]], ["nvme0n1", "sda"])
        self.assertIn("nw-eraser drives: 2", p.stderr)

    def test_unknown_command(self):
        with tempfile.TemporaryDirectory() as root:
            p = nw("erase", root=root)
        self.assertEqual(p.returncode, 2)
        self.assertIn("usage", p.stderr)


if __name__ == "__main__":
    unittest.main()
