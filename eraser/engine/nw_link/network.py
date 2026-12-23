"""Cable and Wi-Fi through NetworkManager. A Wi-Fi name and password are never put on a command line: they go into a
NetworkManager file in memory (/run), so nothing is read as an option and nothing stays after switching off."""
from __future__ import annotations

import os
import re
import subprocess
import threading

from .setup_file import wifi_problem

FOLDER = "/run/NetworkManager/system-connections"
NAME = "nexwipe-wifi"


def _run(argv: list, timeout: int) -> tuple:
    p = subprocess.run(argv, capture_output=True, timeout=timeout, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"})
    return p.returncode, (p.stdout or p.stderr).decode(errors="replace")


def _fields(line: str) -> list:
    """nmcli -t separates with ':' and writes '\\:' and '\\\\' inside a value."""
    return [re.sub(r"\\(.)", r"\1", f) for f in re.findall(r"((?:\\.|[^:\\])*)(?::|$)", line)]


class Network:
    def __init__(self, folder: str = FOLDER, run=_run):
        self.folder, self._run_cmd, self.lock, self.ssid = folder, run, threading.Lock(), None

    def _nmcli(self, *args: str, timeout: int = 15) -> tuple:
        try:
            return self._run_cmd(["nmcli", *args], timeout)
        except (OSError, subprocess.SubprocessError):
            return 1, ""

    def current(self) -> dict | None:
        code, out = self._nmcli("-t", "-f", "TYPE,STATE,CONNECTION", "device")
        up = {}
        for f in map(_fields, out.splitlines() if code == 0 else []):
            if len(f) >= 3 and f[1].startswith("connected"):
                up[f[0]] = f[2]
        if "ethernet" in up:
            return {"kind": "ethernet", "name": "cable"}
        return {"kind": "wifi", "name": self.ssid or up["wifi"]} if "wifi" in up else None

    def scan(self) -> list:
        code, out = self._nmcli("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", timeout=30)
        best: dict = {}
        for f in map(_fields, out.splitlines() if code == 0 else []):
            if len(f) < 3 or not f[0]:
                continue
            signal = int(f[1]) if f[1].isdigit() else 0
            if f[0] not in best or signal > best[f[0]]["signal"]:
                best[f[0]] = {"ssid": f[0], "signal": signal, "secure": bool(f[2].strip("- ")), "enterprise": "802.1X" in f[2]}
        return sorted(best.values(), key=lambda n: -n["signal"])

    def join(self, ssid, password) -> dict:
        if problem := wifi_problem(ssid, password):
            return {"ok": False, "message": problem}
        text = (f"[connection]\nid={NAME}\nuuid=6e657877-6970-4577-8966-690000000001\ntype=wifi\n\n"
                f"[wifi]\nmode=infrastructure\nhidden=true\nssid={''.join(f'{b};' for b in ssid.encode())}\n")
        if password:   # wpa-psk covers WPA2 and WPA3 personal
            psk = password.replace("\\", "\\\\").replace(" ", "\\s")
            text += f"\n[wifi-security]\nkey-mgmt=wpa-psk\npsk={psk}\n"
        path = os.path.join(self.folder, NAME + ".nmconnection")
        with self.lock:
            try:
                with open(path, "w", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
                    f.write(text)
            except OSError:
                return {"ok": False, "message": "Wi-Fi is not available on this laptop. Use a network cable."}
            self._nmcli("connection", "load", path)
            code, _ = self._nmcli("--wait", "40", "connection", "up", NAME, timeout=50)
            if code == 0:
                self.ssid = ssid
                return {"ok": True, "message": ""}
            os.remove(path)
            self._nmcli("connection", "reload")
        return {"ok": False, "message": "Could not join this Wi-Fi. Check the name and password, or move closer."}
