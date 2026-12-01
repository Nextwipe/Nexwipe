"""Overwrite patterns and pass lists. Run from eraser/: python3 -m unittest discover -s tests"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from nw_overwrite.standards import BLOCK, STANDARDS, Aperiodic, Fixed, plan  # noqa: E402

# Overwrite passes per standard, from the plan table (overwrite-engine.md "Passes" column).
PASSES = {"hmg_is5_lower": 1, "hmg_is5_higher": 3, "cesg_cpa_higher": 3, "dod_5220_22_m": 3, "dod_5220_22_m_ece": 7,
          "schneier": 7, "navsop_5239_26": 3, "ncsc_tg_025": 4, "afssi_5020": 4, "army_ar380_19": 3,
          "opnavinst_5239_1a": 3, "nsa_130_1": 3, "gutmann": 35, "aperiodic_random": 1, "rcmp_tssit_ops_ii": 7,
          "random_byte_3x": 3, "bsi_gsk": 1}


class Patterns(unittest.TestCase):
    def test_fixed_joins_across_any_split(self):
        for p in (b"\x00", b"\x92\x49\x24", b"\xff\xff\xff\xe4"):
            f = Fixed(p)
            whole = f.data(0, 1000)
            self.assertEqual(whole, (p * 1000)[:1000])
            for cut in (1, 2, 3, 7, 512):
                self.assertEqual(f.data(0, cut) + f.data(cut, 1000 - cut), whole)

    def test_aperiodic_regenerates_and_crosses_blocks(self):
        a = Aperiodic(42)
        two = a.data(0, 2 * BLOCK)
        self.assertEqual(a.data(BLOCK - 100, 200), two[BLOCK - 100:BLOCK + 100])
        self.assertNotEqual(two[:BLOCK], two[BLOCK:])
        self.assertNotEqual(Aperiodic(43).data(0, 4096), two[:4096])


class Plans(unittest.TestCase):
    def test_pass_counts_match_plan_table(self):
        self.assertEqual(set(PASSES), set(STANDARDS))
        for key, n in PASSES.items():
            steps = plan(key, random.Random(1))
            self.assertEqual(sum(k == "write" for k, _ in steps), n, key)
            self.assertEqual(steps[-1], ("verify", None), key)

    def test_cesg_verifies_after_each_pass_and_gutmann_order(self):
        self.assertEqual([k for k, _ in plan("cesg_cpa_higher")], ["write", "verify"] * 3)
        g = [p.label for _, p in plan("gutmann", random.Random(1))[:-1]]
        self.assertEqual(g[4:9], ["0x555555", "0xAAAAAA", "0x924924", "0x492492", "0x249249"])
        self.assertEqual(g[9:25], [f"0x{n:02X}" for n in range(0, 256, 0x11)])
        self.assertEqual(g[:4] + g[31:], ["aperiodic random"] * 8)

    def test_random_byte_is_one_value_per_pass(self):
        steps = plan("random_byte_3x", random.Random(7))
        self.assertTrue(all(len(p.pattern) == 1 for _, p in steps[:-1]))


if __name__ == "__main__":
    unittest.main()
