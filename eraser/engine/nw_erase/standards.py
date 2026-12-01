"""Overwrite patterns and the pass lists of the overwrite-only standards.

Plan: docs/plans/blancco-replica/09-erasure-standards/overwrite-engine.md ("Patterns", "Pass list per standard").
Step tokens: hex = fixed pattern repeated, RB = one random byte for the whole pass, AP = aperiodic random, V = verify.
"""
import random

BLOCK = 1 << 20  # 1 MiB write/verify unit; tuning knob for the lab speed test

_GUTMANN = ("AP " * 4 + "555555 AAAAAA 924924 492492 249249 "
            + " ".join(f"{n:02X}" for n in range(0, 256, 0x11))
            + " 924924 492492 249249 6DB6DB B6DB6D DB6DB6" + " AP" * 4)

STANDARDS = {
    "hmg_is5_lower": ("HMG IS5 Lower", "00"),
    "hmg_is5_higher": ("HMG IS5 Higher", "AA 55 RB"),
    "cesg_cpa_higher": ("CESG CPA Higher Level", "AA V 55 V RB V"),
    "dod_5220_22_m": ("DoD 5220.22-M", "55 AA RB"),
    "dod_5220_22_m_ece": ("DoD 5220.22-M ECE", "55 AA RB AP 55 AA RB"),
    "schneier": ("Bruce Schneier", "FF 00 AP AP AP AP AP"),
    "navsop_5239_26": ("NAVSOP-5239-26", "FFFFFFFF FFFFFFE4 AP"),
    "ncsc_tg_025": ("NCSC-TG-025", "35 CA 97 AP"),
    "afssi_5020": ("AFSSI 5020", "00 FF 00 AA"),
    "army_ar380_19": ("U.S. Army AR380-19", "RB AA 55"),
    "opnavinst_5239_1a": ("OPNAVINST 5239.1A", "FF 00 RB"),
    "nsa_130_1": ("NSA 130-1", "AP AP 00"),
    "gutmann": ("Peter Gutmann", _GUTMANN),
    "aperiodic_random": ("Aperiodic random overwrite", "AP"),
    "rcmp_tssit_ops_ii": ("RCMP TSSIT OPS-II", "00 FF 00 FF 00 FF RB"),
    "random_byte_3x": ("Random byte overwrite (3x)", "RB RB RB"),
    "bsi_gsk": ("BSI-GSK", "AP"),
}

RESUMABLE = set(STANDARDS) - {"bsi_gsk"}  # plan 9.8: only the magnetic (9.3) standards resume; BSI-GSK is in 9.4


class Fixed:
    """A 1-, 3- or 4-byte pattern repeated; phase follows the absolute disk offset so blocks join seamlessly."""

    def __init__(self, pattern: bytes):
        self.pattern = pattern
        self.label = "0x" + pattern.hex().upper()

    def data(self, offset: int, length: int) -> bytes:
        p, k = self.pattern, len(self.pattern)
        i = offset % k
        return ((p[i:] + p[:i]) * (length // k + 1))[:length]


class Aperiodic:
    """Non-repeating data: each 1 MiB block comes from its own generator seeded by (run seed, block number), so any
    block can be regenerated for verification without storing it."""
    # ponytail: Mersenne Twister, not a cipher stream — standards ask for non-repeating data, not secrecy.

    def __init__(self, seed: int):
        self.seed = seed
        self.label = "aperiodic random"

    def data(self, offset: int, length: int) -> bytes:
        out = bytearray()
        while len(out) < length:
            block, skip = divmod(offset + len(out), BLOCK)
            out += random.Random((self.seed << 32) | block).randbytes(BLOCK)[skip:skip + length - len(out)]
        return bytes(out)


def plan(key: str, rng=None) -> list:
    """Concrete steps for one run: ("write", pattern) or ("verify", None). A final verification is always last."""
    rng = rng or random.SystemRandom()
    steps = []
    for t in STANDARDS[key][1].split():
        if t == "V":
            steps.append(("verify", None))
        elif t == "RB":
            steps.append(("write", Fixed(bytes([rng.randrange(256)]))))
        elif t == "AP":
            steps.append(("write", Aperiodic(rng.getrandbits(64))))
        else:
            steps.append(("write", Fixed(bytes.fromhex(t))))
    if steps[-1][0] != "verify":
        steps.append(("verify", None))
    return steps


def step_names(key: str) -> list:
    """Plain names of a standard's steps, in the order plan() runs them (for the screen and dry run)."""
    names = {"V": "verification", "RB": "random byte", "AP": "aperiodic random"}
    tokens = STANDARDS[key][1].split()
    if tokens[-1] != "V":
        tokens.append("V")
    return [names.get(t, f"0x{t}") for t in tokens]
