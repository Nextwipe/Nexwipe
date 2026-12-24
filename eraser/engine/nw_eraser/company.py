"""Company stick: may it erase now, and what does the laptop screen say? (design: 2026-12-23-eraser-m2-part1)

The permit is read and checked here at every start of an erase. The network service (nw_link) only fetches it and is asked
for its state over a local socket; nothing it says can allow an erase."""
from __future__ import annotations

import datetime as dt
import json
import os
import socket
import time

from . import permit

SOCKET = "/run/nw-link/link.sock"
SOON_DAYS = 5
# state -> (tone, title, what to do next). {code} = stick code, {why} = reason given by the network service.
WORDS = {
    "starting": ("wait", "Starting…", "The network part is starting. This takes a few seconds."),
    "no_setup": ("bad", "No setup file on this stick", "In the NexWipe app, open Prepare stick, make a setup file and copy it onto the stick's NEXWIPE drive."),
    "bad_setup": ("bad", "The setup file does not work", "{why} Make a new one in the NexWipe app under Prepare stick."),
    "no_internet": ("warn", "No internet", "{why} The stick must be online once to be approved."),
    "waiting": ("wait", "Waiting for approval — stick {code}", "An owner or admin opens Sticks in the NexWipe app, checks this code and clicks Approve."),
    "approved": ("wait", "Approved, getting the permit…", "{why} Keep the laptop online for a minute."),
    "blocked": ("bad", "This stick is blocked", "It cannot erase any more. Ask your NexWipe owner or admin."),
    "not_enabled": ("bad", "Erasing is not switched on for your company", "Ask your NexWipe owner or admin to contact NexWipe."),
    "no_usb_serial": ("bad", "This USB stick cannot be used", "It has no serial number, so it cannot be approved. Use another USB stick."),
    "stick_problem": ("bad", "Problem with the USB stick", "{why}"),
    "expired": ("bad", "The permit has ended", "Connect to the internet once to get 30 more days."),
    "clock": ("bad", "The laptop's clock is wrong", "Connect to the internet or set the clock in BIOS."),
    "unplugged": ("bad", "The USB stick is not plugged in", "Plug it in and restart the laptop. A running erase continues."),
}


def asker(path: str = SOCKET):
    """ask(cmd, timeout, **fields) -> the network service's answer, or None when it does not answer."""
    def ask(cmd: str, timeout: float = 3, **fields):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect(path)
                s.sendall(json.dumps({"cmd": cmd, **fields}).encode() + b"\n")
                with s.makefile("rb") as f:
                    out = json.loads(f.readline(1 << 20))
            return out if isinstance(out, dict) else None
        except (OSError, ValueError):
            return None
    return ask


def load_keys(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Stick:
    def __init__(self, link_dir: str, keys: dict, usb, ask, now=time.time):
        self.dir, self.keys, self.usb, self.ask, self.now = link_dir, keys, usb, ask, now

    def _read(self, name: str) -> str | None:
        try:
            with open(os.path.join(self.dir, name), encoding="utf-8") as f:
                return f.read(65536)
        except (OSError, ValueError):
            return None

    def permit(self) -> dict:
        """The valid permit's content; raises PermitRefused. Everything is read again each time."""
        try:
            stick_id = json.loads(self._read("identity.json") or "")["stick_id"]
        except (ValueError, KeyError, TypeError):
            stick_id = None
        last = self._read("server_time") or ""
        return permit.check(self._read("permit"), self.keys, self.usb(), stick_id, self.now(),
                            int(last) if last.isascii() and last.isdigit() else None)

    def gate(self) -> str | None:
        """None = an erase may start now, else the reason it may not."""
        try:
            self.permit()
        except permit.PermitRefused as e:
            return str(e)
        except Exception as e:  # noqa: BLE001 - a check that breaks is a refusal, never a pass
            return f"The permit could not be checked ({e.__class__.__name__}). Restart the laptop."
        return None

    def status(self) -> dict:
        link = self.ask("status") or {}
        try:
            claims, code = self.permit(), None
        except permit.PermitRefused as e:
            claims, code = None, e.code
        except Exception:  # noqa: BLE001 - as in gate()
            claims, code = None, "damaged"
        out = {"code": link.get("code"), "network": link.get("network"), "can_erase": claims is not None,
               "org_name": claims["org_name"] if claims else link.get("org_name") or ""}
        if claims:
            end = dt.datetime.fromtimestamp(claims["expires_at"], dt.timezone.utc)
            until = f"{end.day} {end:%b %Y}"
            if claims["expires_at"] - self.now() <= SOON_DAYS * 86400:
                return {**out, "state": "ends_soon", "tone": "warn", "title": f"Ready to erase — permit ends soon: {until}",
                        "help": "Connect the stick to the internet once to get 30 more days."}
            return {**out, "state": "ready", "tone": "ok", "title": f"Ready to erase until {until}",
                    "help": "Works without internet. Each day online gives 30 new days."}
        state = link.get("state")
        if code == "unplugged" or (code in ("expired", "clock") and state not in ("blocked", "not_enabled")):
            state = code
        elif state not in WORDS:
            state = "starting"
        tone, title, text = WORDS[state]
        return {**out, "state": state, "tone": tone, "title": title.format(code=link.get("code") or "?"),
                "help": text.format(why=link.get("message") or "").strip()}

    def wifi(self) -> dict:
        return self.ask("wifi_list", timeout=40) or {"ok": False, "networks": [], "message": "Wi-Fi search did not answer. Try again."}

    def join(self, ssid: str, password: str) -> dict:
        return self.ask("wifi_join", timeout=90, ssid=ssid, password=password) \
            or {"ok": False, "message": "The network part did not answer. Try again."}

    def notices(self, busy, laptop):
        """A function to call every second: tells the network service when a wipe is running and when the last one ended.
        It starts with "none running" (after a crash), repeats until taken, and never touches the wipe itself."""
        told = [None]

        def tell():
            on = busy()
            if on == told[0]:
                return
            who = laptop() or {}
            r = self.ask("erasing", on=on, laptop={k: who.get(k) for k in ("manufacturer", "model", "serial")} if on else None)
            if r and r.get("ok"):
                told[0] = on
        return tell
