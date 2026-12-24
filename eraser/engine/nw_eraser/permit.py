"""Checks a company stick's permit offline: signed by NexWipe, made for this very USB stick, not ended.
nwp1.<key id>.<base64url JSON>.<base64url Ed25519 signature over everything before the last dot>"""
from __future__ import annotations

import base64
import json
import re

SLACK = 24 * 3600   # Windows keeps the laptop's clock in local time, so a correct laptop can look hours slow
_FORM = re.compile(r"(nwp1\.([a-z0-9-]{1,32})\.([A-Za-z0-9_-]{1,4000}))\.([A-Za-z0-9_-]{86})")
_TEXT = ("permit_id", "station_id", "stick_id", "org_id", "org_name", "usb_serial")
_NUMBERS = ("usb_size_bytes", "issued_at", "expires_at")
MESSAGES = {
    "missing": "This stick has no permit to erase. An owner or admin must approve it in the NexWipe app.",
    "damaged": "The permit on this stick cannot be used. Connect to the internet to get a new one.",
    "other_stick": "This permit belongs to another USB stick. This stick must be approved in the NexWipe app.",
    "expired": "The permit has ended. Connect to the internet once to get 30 more days.",
    "clock": "The laptop's clock is wrong. Connect to the internet or set the clock in BIOS.",
    "unplugged": "The USB stick is not plugged in. Plug it in and restart the laptop.",
}


class PermitRefused(Exception):
    def __init__(self, code: str):
        super().__init__(MESSAGES[code])
        self.code = code


def _b64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def check(token: str | None, keys: dict, usb: dict, stick_id: str | None, now: float, last_server_time: float | None) -> dict:
    """The permit's content, or PermitRefused. usb: the stick this laptop really runs from (nw_link.identity)."""
    from cryptography.exceptions import InvalidSignature   # only company images carry this package
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if not usb.get("present"):
        raise PermitRefused("unplugged")
    if not token:
        raise PermitRefused("missing")
    m = _FORM.fullmatch(token)
    if not m or m[2] not in keys:
        raise PermitRefused("damaged")
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(keys[m[2]], validate=True))
        key.verify(_b64(m[4]), m[1].encode())
        c = json.loads(_b64(m[3]))
    except (InvalidSignature, ValueError, TypeError):
        raise PermitRefused("damaged") from None
    if not isinstance(c, dict) or any(type(c.get(k)) is not int for k in _NUMBERS):
        raise PermitRefused("damaged")
    if not c.get("usb_serial") or not usb.get("usb_serial"):   # sticks without a serial cannot be told apart
        raise PermitRefused("other_stick")
    if any(not isinstance(c.get(k), str) for k in _TEXT):
        raise PermitRefused("damaged")
    if (c["stick_id"], c["usb_serial"], c["usb_size_bytes"]) != (stick_id, usb["usb_serial"].strip(), usb["size_bytes"]):
        raise PermitRefused("other_stick")
    if now < max(c["issued_at"], last_server_time or 0) - SLACK:
        raise PermitRefused("clock")
    if now >= c["expires_at"]:
        raise PermitRefused("expired")
    return c
