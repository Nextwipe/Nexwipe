"""Runs inside the company-test image only (never in a real one: verify-image.sh). Passes the test computer's requests from the
second serial port to the laptop screen's own server, so the test works the stick exactly as the screen does, also offline."""
import json
import socket
import ssl
import subprocess
import termios
import tty
import urllib.error
import urllib.request

PORT = "/dev/ttyS1"
SCREEN = "http://127.0.0.1:8088"


def http(path, body=None):
    req = urllib.request.Request(SCREEN + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-NexWipe": "1"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, json.loads(raw) if raw.startswith(b"{") else None


def answer(q):
    if "tls" in q:   # names and certificates work with what is on the image
        with socket.create_connection((q["tls"], 443), timeout=20) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=q["tls"]) as t:
                return 200, t.version()
    if "log" in q:
        return 200, subprocess.run(["journalctl", "-b", "--no-pager", "-n", "400"], capture_output=True, text=True).stdout
    return http(q["path"], q.get("body"))


def main():
    with open(PORT, "r+b", buffering=0) as port:
        tty.setraw(port.fileno(), termios.TCSANOW)
        line = b""
        while True:
            c = port.read(1)
            if c != b"\n":
                line += c or b""
                continue
            try:
                q = json.loads(line)
                line = b""
            except ValueError:
                line = b""
                continue
            try:
                status, out = answer(q)
            except Exception as e:  # noqa: BLE001 - the test computer decides what it means
                status, out = 0, f"{e.__class__.__name__}: {e}"
            data = json.dumps({"id": q.get("id"), "status": status, "out": out}).encode() + b"\n"
            while data:
                data = data[port.write(data):]


if __name__ == "__main__":
    main()
