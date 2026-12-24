"""The permit a company stick needs before it may erase. Run from eraser/: python3 -m unittest tests.test_permit"""
import base64
import json
import os
import sys
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from nw_eraser import permit  # noqa: E402

with open(os.path.join(HERE, "fixtures", "permit-ok.json"), encoding="utf-8") as f:
    FIX = json.load(f)
C, DAY = FIX["claims"], 86400
USB = {"usb_serial": C["usb_serial"], "size_bytes": C["usb_size_bytes"], "present": True}


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class PermitTest(unittest.TestCase):
    def check(self, token=FIX["token"], keys=FIX["keys"], usb=USB, stick_id=C["stick_id"], now=C["issued_at"] + 60, last=None):
        return permit.check(token, keys, usb, stick_id, now, last)

    def refused(self, code, **kw):
        with self.assertRaises(permit.PermitRefused) as e:
            self.check(**kw)
        self.assertEqual(e.exception.code, code)
        self.assertGreater(len(str(e.exception)), 20)   # always a sentence for the technician

    def signed(self, kid="k9", **change):
        """A correctly signed permit with changed content (what a mistake on the server would produce)."""
        key = Ed25519PrivateKey.generate()
        body = {k: v for k, v in {**C, **change}.items() if v is not ...}
        head = f"nwp1.{kid}.{b64(json.dumps(body).encode())}"
        return {"token": f"{head}.{b64(key.sign(head.encode()))}",
                "keys": {kid: base64.b64encode(key.public_key().public_bytes_raw()).decode()}}

    def test_permit_made_by_the_app_is_accepted(self):
        self.assertEqual(self.check(), C)

    def test_no_permit(self):
        self.refused("missing", token=None)
        self.refused("missing", token="")

    def test_changed_or_unknown_key(self):
        t = FIX["token"]
        head, sig = t.rsplit(".", 1)
        longer = {**C, "expires_at": C["expires_at"] + 365 * DAY}
        for bad in (t[:-2], t + "A", "x" + t, t + "\n", head, head + "." + b64(b"\0" * 64), "nwp1..", "nwp1.a.b.c", "ü" * 50,
                    f"nwp1.test-fixture.{b64(json.dumps(longer).encode())}.{sig}", t.replace("nwp1.", "nwp2.", 1)):
            with self.subTest(bad=bad[:40]):
                self.refused("damaged", token=bad)
        self.refused("damaged", keys={})
        self.refused("damaged", keys={"other": FIX["keys"]["test-fixture"]})
        self.refused("damaged", keys={"test-fixture": "not a key"})
        self.refused("damaged", keys=self.signed(kid="test-fixture")["keys"])   # right name, wrong key

    def test_signed_but_incomplete_or_wrong_types(self):
        self.assertEqual(self.check(**self.signed())["permit_id"], C["permit_id"])
        for change in ({"expires_at": ...}, {"issued_at": "1798020000"}, {"expires_at": True}, {"stick_id": None}, {"usb_size_bytes": 1.5}):
            with self.subTest(change=change):
                self.refused("damaged", **self.signed(**change))

    def test_other_stick(self):
        self.refused("other_stick", stick_id="b" * 32)
        self.refused("other_stick", stick_id=None)
        self.refused("other_stick", usb={**USB, "usb_serial": "OTHER"})
        self.refused("other_stick", usb={**USB, "size_bytes": USB["size_bytes"] + 512})
        self.refused("other_stick", usb={**USB, "usb_serial": None})
        self.refused("other_stick", usb={**USB, "usb_serial": None}, **self.signed(usb_serial=None))

    def test_ends_at_its_expiry(self):
        self.check(now=C["expires_at"] - 1)
        self.refused("expired", now=C["expires_at"])
        self.refused("expired", now=C["expires_at"] + 1)

    def test_clock_may_be_a_day_slow_but_not_more(self):
        self.check(now=C["issued_at"] - 23 * 3600)
        self.refused("clock", now=C["issued_at"] - 25 * 3600)
        last = C["issued_at"] + 10 * DAY   # the stick already saw a later server time
        self.check(now=last - 23 * 3600, last=last)
        self.refused("clock", now=last - 25 * 3600, last=last)

    def test_unplugged_even_if_the_file_is_still_readable(self):
        self.refused("unplugged", usb={**USB, "present": False})


if __name__ == "__main__":
    unittest.main()
