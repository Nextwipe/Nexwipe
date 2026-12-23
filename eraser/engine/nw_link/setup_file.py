"""The company's setup file on the stick's visible NEXWIPE section (made on the app's Prepare stick page).
It gives no right to erase. Server addresses in it are ignored: they are fixed in the image."""
from __future__ import annotations

import glob
import json
import os
import re

NAME = "nexwipe-eraser-setup.json"
TYPE = "nexwipe-eraser-setup/1"
_KEY = re.compile(r"nwesk_[0-9a-f]{64}")


def wifi_problem(ssid, password) -> str | None:
    """Same limits as the app page. Nothing is trimmed: the name is used exactly as typed."""
    if not isinstance(ssid, str) or not isinstance(password, str):
        return "The Wi-Fi name or password is not valid."
    try:
        name, pw = ssid.encode(), password.encode()
    except UnicodeEncodeError:
        return "The Wi-Fi name or password has characters that cannot be used."
    if not 1 <= len(name) <= 32:
        return "The Wi-Fi name must have 1 to 32 characters."
    if password and (len(password) < 8 or len(pw) > 63 or min(pw) < 32 or 127 in pw):
        return "A Wi-Fi password has 8 to 63 characters."
    return None


def load(folder: str) -> dict | None:
    """The checked setup file, None if there is none. Raises ValueError with a message for the laptop screen."""
    path = os.path.join(folder, NAME)
    if not os.path.isfile(path):   # browsers save a second download as "nexwipe-eraser-setup (1).json"
        found = glob.glob(os.path.join(glob.escape(folder), "nexwipe-eraser-setup*.json"))
        if len(found) > 1:
            raise ValueError("The stick has more than one setup file. Keep only the newest one.")
        if not found:
            return None
        path = found[0]
    try:
        with open(path, encoding="utf-8-sig") as f:
            raw = json.loads(f.read(65536))
    except (OSError, ValueError):
        raise ValueError("The setup file is damaged. Copy it onto the stick again.") from None
    key = raw.get("stick_key") if isinstance(raw, dict) else None
    if not isinstance(key, str) or raw.get("type") != TYPE or not _KEY.fullmatch(key):
        raise ValueError("This is not a NexWipe Eraser setup file. Make a new one on the Prepare stick page.")
    wifi = raw.get("wifi")
    if wifi is not None:
        wifi = {"ssid": wifi.get("ssid"), "password": wifi.get("password", "")} if isinstance(wifi, dict) else {"ssid": None, "password": ""}
        if problem := wifi_problem(**wifi):
            raise ValueError(f"The setup file has a wrong Wi-Fi. {problem}")
    return {"stick_key": key, "company": str(raw.get("company") or "")[:120], "wifi": wifi}
