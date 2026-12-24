"""CI only (never on the owner's Mac): starts the company-test image in virtual laptops, from an emulated USB stick, with a
fake NexWipe server, and proves that it erases only with a valid permit.
  python3 run.py keys <folder>                          makes the throwaway test key (public.json goes into the image)
  sudo python3 run.py test <image> <folder> <evidence>  runs the checks; screenshots and logs go to <evidence>"""
import base64
import datetime as dt
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PORT = 8100   # the image is built with http://10.0.2.2:8100, the virtual network's name for this computer
MB = 1 << 20
DATA = b"CUSTOMER DATA " * 5000
DATA = DATA[:len(DATA) // 512 * 512]
DAY = 86400


def b64u(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def make_keys(folder):
    os.makedirs(folder, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    with open(os.path.join(folder, "private"), "wb", opener=lambda p, f: os.open(p, f, 0o600)) as f:
        f.write(key.private_bytes_raw())
    with open(os.path.join(folder, "public.json"), "w") as f:
        json.dump({"test-ci": base64.b64encode(key.public_key().public_bytes_raw()).decode()}, f)


class NexWipe:
    """The three station answers the stick needs; status decides what an existing stick is told."""

    def __init__(self, key):
        self.key, self.status, self.sticks, self.checkins = key, "waiting", {}, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"null")
                status, out = outer.answer(self.path.rsplit("/v1/", 1)[-1], body, self.headers)
                raw = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _reply

        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def answer(self, path, body, headers):
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        if path == "health":
            return 200, {"ok": True, "server_time": now}
        if path == "eraser/enroll":
            credential = "nwest_" + os.urandom(32).hex()
            self.sticks[credential] = body
            return 201, {"station_id": "s", "credential": credential, "status": "waiting"}
        stick = self.sticks.get((headers.get("authorization") or "").removeprefix("Bearer "))
        if path != "eraser/checkin" or not stick:
            return 401, {"error": {"code": "unauthorized", "message": "Unknown station"}}
        self.checkins.append(body)
        out = {"status": self.status, "server_time": now, "signing_ready": True, "next_checkin_seconds": 5}
        if self.status == "approved" and not body.get("permit_id"):
            out["permit"] = self.permit(stick)
        return 200, out

    def permit(self, stick):
        t = int(time.time())
        claims = {"permit_id": str(uuid.uuid4()), "station_id": "s", "stick_id": stick["stick_id"], "usb_serial": stick["usb_serial"],
                  "usb_size_bytes": stick["usb_size_bytes"], "org_id": "o", "org_name": "CI Company", "issued_at": t, "expires_at": t + 30 * DAY}
        head = "nwp1.test-ci." + b64u(json.dumps(claims).encode())
        return head + "." + b64u(self.key.sign(head.encode()))


class Laptop:
    """One virtual laptop: UEFI, the stick on USB, an NVMe drive full of data and a small SATA drive."""

    def __init__(self, name, stick, evidence, serial="CISTICK0001", network=True, clock=None, disk_mb=1024):
        self.name, self.evidence, self.n = name, evidence, 0
        self.dir = os.path.join(os.path.dirname(stick), name)
        os.makedirs(self.dir)
        self.disk = self.fill("nvme.img", disk_mb)
        self.sata = self.fill("sata.img", 64)
        shutil.copy("/usr/share/OVMF/OVMF_VARS_4M.fd", self.path("vars.fd"))
        argv = ["qemu-system-x86_64", "-machine", "q35", "-enable-kvm", "-cpu", "host", "-smp", "2", "-m", "4096",
                "-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
                "-drive", f"if=pflash,format=raw,file={self.path('vars.fd')}",
                "-smbios", "type=1,manufacturer=CI Maker,product=CI Laptop,serial=CILAPTOP1",
                "-device", "qemu-xhci", "-drive", f"if=none,id=stick,format=raw,file={stick}",
                "-device", f"usb-storage,id=usbstick,drive=stick,serial={serial},removable=on,bootindex=1",
                "-drive", f"if=none,id=nv,format=raw,file={self.disk}", "-device", "nvme,drive=nv,serial=CINVME0001",
                "-drive", f"if=none,id=sa,format=raw,file={self.sata}", "-device", "ide-hd,drive=sa,serial=CISATA0001",
                "-vga", "std", "-display", "none", "-serial", f"file:{evidence}/{name}-console.log",
                "-serial", f"unix:{self.path('guest')},server=on,wait=off", "-qmp", f"unix:{self.path('qmp')},server=on,wait=off",
                "-nic", "user,model=e1000e" if network else "none"]
        if clock:
            argv += ["-rtc", "base=" + time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(clock))]
        self.started = time.time()
        self.proc = subprocess.Popen(argv)
        self.guest, self.qmp_sock = self.connect("guest"), self.connect("qmp")
        self.qmp_in = self.qmp_sock.makefile("rb")
        self.qmp("qmp_capabilities")

    def path(self, name):
        return os.path.join(self.dir, name)

    def fill(self, name, mb):
        with open(self.path(name), "wb") as f:
            while f.tell() < mb * MB:
                f.write(DATA[:mb * MB - f.tell()])
        return self.path(name)

    def connect(self, name):
        for _ in range(100):
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(self.path(name))
                return s
            except OSError:
                s.close()
                time.sleep(0.1)
        raise SystemExit(f"{self.name}: the virtual laptop did not start")

    def qmp(self, command, **arguments):
        self.qmp_sock.sendall(json.dumps({"execute": command, "arguments": arguments}).encode())
        while True:
            out = json.loads(self.qmp_in.readline())
            if "return" in out or "error" in out:
                return out

    def ask(self, timeout=90, **q):
        self.n += 1
        q["id"], buf, end = self.n, b"", time.time() + timeout
        self.guest.sendall(json.dumps(q).encode() + b"\n")
        self.guest.settimeout(1)
        while time.time() < end:
            try:
                buf += self.guest.recv(65536)
            except TimeoutError:
                continue
            *lines, buf = buf.split(b"\n")
            for line in lines:
                try:
                    out = json.loads(line)
                except ValueError:
                    continue
                if isinstance(out, dict) and out.get("id") == q["id"] and "status" in out:   # without it: the line's own echo
                    return out["status"], out["out"]
        return 0, "no answer"

    def get(self, path, **kw):
        return self.ask(path=path, **kw)[1]

    def wait(self, what, check, seconds=300):
        end, last = time.time() + seconds, None
        while time.time() < end:
            ok, last = check()
            if ok:
                print(f"[{self.name}] {what} ({time.time() - self.started:.0f} s after start)", flush=True)
                return last
            time.sleep(1)
        raise AssertionError(f"{self.name}: not reached: {what}; last answer: {last}")

    def state(self, *names):
        def check():
            s = self.get("/api/link", timeout=5)
            return isinstance(s, dict) and s.get("state") in names, s
        return self.wait("screen says " + " or ".join(names), check)

    def drives(self):
        def check():
            s = self.get("/api/drives", timeout=5)
            return isinstance(s, dict) and s.get("state") == "ready", s
        return {d["serial"]: d for d in self.wait("drives found", check)["report"]["drives"]}

    def start_erase(self, drive, standard="hmg_is5_lower", **kw):
        return self.ask(path="/api/erase", body={"drive": drive["id"], "serial": drive["serial"], "standard": standard, "verify_pct": 100, "confirm": "ERASE", **kw})

    def refuses(self, contains):
        for serial, words in (("CINVME0001", contains), ("CISATA0001", "hidden areas could not be read")):
            status, out = self.start_erase(self.drives()[serial])
            assert status == 400 and words in out["error"], (serial, status, out)
            print(f"[{self.name}] erase refused: {out['error']}", flush=True)
        self.picture()
        assert untouched(self.disk) and untouched(self.sata), "a refused erase changed a drive"

    def erase(self, standard="hmg_is5_lower"):
        status, job = self.start_erase(self.drives()["CINVME0001"], standard)
        assert status == 200, (status, job)

        def check():
            jobs = (self.get("/api/erase", timeout=10) or {}).get("jobs") or [{}]
            return jobs[-1].get("state") == "done", jobs[-1]
        done = self.wait(f"erase finished ({standard})", check)
        assert done["result"]["result"] == "Erased", done
        self.picture()
        assert clean(self.disk), "data left on the drive"
        assert untouched(self.sata), "the other drive was changed"
        print(f"[{self.name}] drive read back from outside: all zero", flush=True)

    def picture(self):
        time.sleep(3)
        self.qmp("screendump", filename=os.path.abspath(f"{self.evidence}/{self.name}-{self.n}.png"), format="png")

    def __enter__(self):
        return self

    def __exit__(self, kind, *a):
        if kind:
            self.picture()
            with open(f"{self.evidence}/{self.name}-journal.log", "w") as f:
                f.write(str(self.ask(log=True, timeout=60)[1]))
        self.proc.kill()
        self.proc.wait()


def chunks(path):
    with open(path, "rb") as f:
        while block := f.read(len(DATA)):
            yield block


def clean(path):
    return all(not any(b) for b in chunks(path))


def untouched(path):
    return all(b == DATA[:len(b)] for b in chunks(path))


def test(image, keys, evidence):
    os.makedirs(evidence, exist_ok=True)
    work = os.path.join(os.path.abspath(keys), "work")
    os.makedirs(work)
    with open(os.path.join(keys, "private"), "rb") as f:
        app = NexWipe(Ed25519PrivateKey.from_private_bytes(f.read()))

    def stick(name, source):
        subprocess.run(["cp", "--sparse=always", source, os.path.join(work, name)], check=True)
        return os.path.join(work, name)

    first = stick("first.img", image)
    with open(os.path.join(work, "setup.json"), "w") as f:
        json.dump({"type": "nexwipe-eraser-setup/1", "company": "CI Company", "stick_key": "nwesk_" + "a" * 64}, f)
    subprocess.run(["mcopy", "-i", f"{first}@@{MB}", f.name, "::/nexwipe-eraser-setup.json"], check=True)

    with Laptop("1-new-stick", first, evidence) as pc:
        s = pc.state("waiting")
        assert s["code"] and s["code"] in s["title"] and not s["can_erase"], s
        assert s["network"], s
        assert next(iter(app.sticks.values()))["usb_serial"] == "CISTICK0001", app.sticks
        pc.refuses("no permit")
        status, version = pc.ask(tls="deb.debian.org")
        assert status == 200, version
        app.status = "approved"
        pc.state("ready")
        pc.erase()
        pc.wait("app told about start and end", lambda: (
            [c["erasing"] for c in app.checkins if c["erasing"]] != [] and app.checkins[-1]["erasing"] is False, app.checkins[-3:]), 60)
        laptop = next(c["laptop"] for c in app.checkins if c["erasing"])
        assert laptop == {"manufacturer": "CI Maker", "model": "CI Laptop", "serial": "CILAPTOP1"}, laptop

    copies = {n: stick(n + ".img", first) for n in ("offline", "blocked", "copied", "ended", "clock")}

    def offline():
        with Laptop("2-offline", copies["offline"], evidence, network=False) as pc:
            assert pc.state("ready")["network"] is None
            drive = pc.drives()["CINVME0001"]["id"]   # first: the options are empty until the scan is done
            own = pc.get("/api/erase")["available"][drive]["nist_purge"] is None
            print(f"[2-offline] the virtual drive has its own erase command: {own}", flush=True)
            pc.erase("nist_purge" if own else "hmg_is5_lower")
            pc.qmp("device_del", id="usbstick")
            pc.state("unplugged")
            status, out = pc.start_erase(pc.drives()["CINVME0001"])
            assert status == 400 and "not plugged in" in out["error"], (status, out)

    def refused(name, copy, state, words, **kw):
        with Laptop(name, copies[copy], evidence, disk_mb=128, **kw) as pc:
            assert not pc.state(state)["can_erase"]
            pc.refuses(words)

    app.status = "blocked"
    now = time.time()
    with ThreadPoolExecutor(3) as pool:   # three 4 GB laptops fit the 16 GB test computer
        for r in [pool.submit(offline),
                  pool.submit(refused, "3-blocked", "blocked", "blocked", "no permit"),
                  pool.submit(refused, "4-copied-to-another-stick", "copied", "no_internet", "no permit", serial="CISTICK0002", network=False),
                  pool.submit(refused, "5-after-31-days", "ended", "expired", "permit has ended", network=False, clock=now + 31 * DAY),
                  pool.submit(refused, "6-wrong-clock", "clock", "clock", "clock is wrong", network=False, clock=now - 3 * DAY)]:
            r.result()
    for name in os.listdir(evidence):
        if name.endswith("-console.log"):
            with open(os.path.join(evidence, name), errors="replace") as f:
                assert "google_apis" not in f.read(), f"{name}: the screen's browser contacted Google"
    print("company stick: all checks passed", flush=True)


if __name__ == "__main__":
    make_keys(sys.argv[2]) if sys.argv[1] == "keys" else test(*sys.argv[2:5])
