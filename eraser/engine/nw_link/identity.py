"""Which USB stick this is, and what the stick remembers (identity, credential, permit, last server time)."""
from __future__ import annotations

import base64
import json
import os
import re
import secrets

from nw_eraser.vendored import discovery

MOUNT = "/var/lib/nweraser"
PERMIT = re.compile(r"nwp1\.[A-Za-z0-9_-]{1,40}\.([A-Za-z0-9_-]{1,4000})\.[A-Za-z0-9_-]{1,200}")


def usb_identity(sysroot: str = "/") -> dict:
    """Serial and size of the USB stick behind the NW-ERASER section, read from the kernel (never from the stick's files).
    present is False once the stick is unplugged, even while its files can still be read from memory."""
    none = {"usb_serial": None, "size_bytes": 0, "present": False}
    s = discovery.Sys(sysroot, lambda argv: "")
    disk = discovery.find_boot_medium(s, (MOUNT,))["disk"]
    sectors = s.read("/sys/block", disk, "size") if disk else None
    if not sectors or not sectors.strip().isdigit() or int(sectors) == 0:
        return none
    usb = discovery.physical_ancestor(s.realpath("/sys/block", disk))
    serial = ((s.read(usb, "serial") if usb else None) or "").strip()
    if not serial or len(serial) > 120 or not serial.isprintable():
        serial = None
    return {"usb_serial": serial, "size_bytes": int(sectors) * 512, "present": True}


def permit_info(token: str | None) -> dict | None:
    """permit_id, expires_at and org_name for display and check-in. NOT a check: the signature is checked by the engine."""
    m = PERMIT.fullmatch(token or "")
    if not m:
        return None
    try:
        c = json.loads(base64.urlsafe_b64decode(m[1] + "=" * (-len(m[1]) % 4)))
        return {"permit_id": str(c["permit_id"]), "expires_at": int(c["expires_at"]), "org_name": str(c.get("org_name") or "")}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class Store:
    """Small files in one private folder on the stick. Every change is complete or not there at all, also after pulling
    the stick: temporary file, fsync, rename."""

    def __init__(self, folder: str):
        self.folder = folder

    def read(self, name: str) -> str | None:
        try:
            with open(os.path.join(self.folder, name), encoding="utf-8") as f:
                return f.read(65536)
        except (FileNotFoundError, ValueError):
            return None   # missing or damaged; any other failure is raised, so one bad read never costs the approval

    def write(self, name: str, text: str) -> None:
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        path = os.path.join(self.folder, name)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path + ".tmp", path)
        self._sync()

    def drop(self, *names: str) -> None:
        for name in names:
            try:
                os.remove(os.path.join(self.folder, name))
            except FileNotFoundError:
                continue
            self._sync()

    def _sync(self) -> None:
        fd = os.open(self.folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def identity(self, usb: dict) -> dict:
        """This stick's identity. A stick that was copied (other USB serial or size) or damaged starts as a new one."""
        try:
            cur = json.loads(self.read("identity.json") or "")
            if (re.fullmatch(r"[0-9a-f]{32}", cur["stick_id"]) and cur["usb_serial"] == usb["usb_serial"]
                    and cur["usb_size_bytes"] == usb["size_bytes"]):
                return cur
        except (ValueError, KeyError, TypeError):
            pass
        self.drop("permit", "credential")   # first, so a pulled stick never keeps them beside a new identity
        new = {"stick_id": secrets.token_hex(16), "usb_serial": usb["usb_serial"], "usb_size_bytes": usb["size_bytes"], "key": None}
        self.write("identity.json", json.dumps(new))
        return new
