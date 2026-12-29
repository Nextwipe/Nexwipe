"""Talks to NexWipe: registers the stick, checks in, stores the permit it gets, and reports a running wipe.

A bad answer (sign-in page, error page, no network) never changes what the stick holds. Only NexWipe's own clear answers do:
"blocked" and "waiting" delete the permit; an expired sign-in makes the stick register again as waiting."""
from __future__ import annotations

import datetime as dt
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request

from . import setup_file
from .identity import Store, permit_info

API = "/api/public/agent/v1"
STATUSES = ("waiting", "approved", "blocked", "not_enabled")
RETRY = 10           # seconds, no internet
KEY_RETRY = 900      # a refused setup key: 20 wrong tries in 10 minutes would lock out the whole site
UNREACHABLE = "NexWipe cannot be reached. This network may need a sign-in page or may block it."


class NoAnswer(Exception):
    """No usable answer from NexWipe; the text is for the laptop screen."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):   # a redirect is a sign-in page or a wrong address, never our API
        return None


def load_servers(path: str) -> list:
    """Server addresses fixed in the image. http:// only on an image marked as a test image."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    servers = raw.get("servers") or []
    schemes = ("https://", "http://") if raw.get("test") is True else ("https://",)
    if not servers or not all(isinstance(s, str) and s.startswith(schemes) for s in servers):
        raise ValueError(f"{path}: no usable server address")
    return servers


class Api:
    laptop_time = staticmethod(time.time)   # wrong on many laptops: used only for the message below

    def __init__(self, servers: list, version: str):
        self.servers, self.version = list(servers), version
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open
        self._server_at = None   # (server time, monotonic time when it came)

    def now(self) -> float:
        at, mono = self._server_at
        return at + time.monotonic() - mono

    def _call(self, base: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple:
        req = urllib.request.Request(base + API + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/json", "user-agent": f"nexwipe-eraser/{self.version}", **(headers or {})})
        try:
            try:
                r = self.open(req, timeout=15)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                status, raw = r.status, r.read(65536)
        except (OSError, http.client.HTTPException) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, ssl.SSLCertVerificationError) and reason.verify_code in (9, 10):   # not yet valid / expired
                raise NoAnswer("The laptop's clock is wrong. Set the date and time in BIOS, then restart.") from None
            raise NoAnswer(UNREACHABLE) from None
        try:
            out = json.loads(raw)
        except ValueError:
            out = None
        if not isinstance(out, dict):
            raise NoAnswer(UNREACHABLE)
        return status, out

    def health(self) -> float:
        """Finds a working server and takes its time. Returns the server time."""
        problem = None
        for base in list(self.servers):
            try:
                status, out = self._call(base, "/health")
                if status != 200 or out.get("ok") is not True:
                    raise NoAnswer(UNREACHABLE)
                at = dt.datetime.fromisoformat(str(out.get("server_time")).replace("Z", "+00:00"))
                if at.tzinfo is None:
                    raise NoAnswer(UNREACHABLE)
            except (NoAnswer, ValueError) as e:
                problem = problem or (e if isinstance(e, NoAnswer) else NoAnswer(UNREACHABLE))
                continue
            self.servers.sort(key=lambda s: s != base)   # the one that works goes first
            self._server_at = (at.timestamp(), time.monotonic())
            return at.timestamp()
        raise problem

    def post(self, path: str, body: dict, credential: str | None = None) -> tuple:
        headers = {}
        if credential:
            stamp = dt.datetime.fromtimestamp(self.now(), dt.timezone.utc).isoformat()
            headers = {"authorization": f"Bearer {credential}", "x-nd-timestamp": stamp, "x-nd-nonce": secrets.token_hex(16)}
        return self._call(self.servers[0], path, body, headers)


class Link:
    """step() does one round and returns the seconds until the next; run() repeats it. Other threads only call status(),
    erasing() and join(), which never wait for the network service."""

    def __init__(self, state_dir: str, setup_dir: str, servers: list, net, usb, version: str, run_dir: str):
        self.store, self.setup_dir, self.net, self.usb, self.version = Store(state_dir), setup_dir, net, usb, version
        self.api = Api(servers, version)
        self.identity = self.credential = self.permit = None
        self.state, self.message, self.company, self.network = "no_internet", "Starting", "", None
        self._refused = (None, 0.0)      # setup key the server refused, and when it may be tried again
        self._wifi, self._next_wifi = None, 0.0
        self._lock, self._wake, self._stop = threading.Lock(), threading.Event(), False
        self._erasing_file = os.path.join(run_dir, "erasing.json")
        self._erasing = self._saved_erasing()   # what NexWipe should show now
        self._notices: list = []                # start/end notices not delivered yet

    # ---- called by the socket
    def status(self) -> dict:
        p = permit_info(self.permit)
        return {"state": self.state, "message": self.message, "code": self.identity["stick_id"][:6].upper() if self.identity else None,
                "org_name": (p or {}).get("org_name") or self.company, "network": self.network,
                "permit_expires_at": p["expires_at"] if p else None}

    def erasing(self, on: bool, laptop: dict | None) -> None:
        want = (on, laptop if on else None)
        with self._lock:
            if want == (self._notices[-1] if self._notices else self._erasing):
                return
            # a new start replaces older news; an end is kept after its start, so a two-second wipe is still seen
            self._notices = [want] if on else [n for n in self._notices if n[0]] + [want]
            self._save_erasing(want)
        self._wake.set()

    def join(self, ssid, password) -> dict:
        r = self.net.join(ssid, password)
        self._wake.set()
        return r

    # ---- the wipe notice survives a restart of this service (not of the laptop)
    def _saved_erasing(self) -> tuple:
        try:
            with open(self._erasing_file, encoding="utf-8") as f:
                on, laptop = json.load(f)
            return (on is True, laptop if on is True else None)
        except (OSError, ValueError, TypeError):
            return (False, None)

    def _save_erasing(self, want: tuple) -> None:
        try:
            os.makedirs(os.path.dirname(self._erasing_file), exist_ok=True)
            with open(self._erasing_file + ".tmp", "w", encoding="utf-8") as f:
                json.dump(want, f)
            os.replace(self._erasing_file + ".tmp", self._erasing_file)
        except OSError:
            pass

    # ---- one round
    def _say(self, state: str, message: str = "", wait: float = RETRY) -> float:
        self.state, self.message = state, message
        return wait

    def _keep(self, name: str, value: str | None, present: bool) -> None:
        """Remember a value, and on the stick too when it is plugged in."""
        setattr(self, name, value)
        if present:
            self.store.write(name, value) if value is not None else self.store.drop(name)

    def step(self) -> float:
        usb = self.usb()
        present = usb["present"]
        try:
            return self._step(usb, present)
        except NoAnswer as e:
            return self._offline(str(e))
        except OSError:
            return self._say("stick_problem", "The USB stick cannot be written. Restart the laptop, or use another stick.", 15)

    def _step(self, usb: dict, present: bool) -> float:
        if present:
            self.identity = self.store.identity(usb)
            self.credential, self.permit = self.store.read("credential"), self.store.read("permit")
        elif not self.credential:
            return self._say("stick_problem", "The USB stick is not plugged in. Plug it in and restart the laptop.")

        setup, problem = None, None
        try:
            setup = setup_file.load(self.setup_dir)
        except ValueError as e:
            problem = str(e)
        self._wifi = setup and setup["wifi"]
        key_id = hashlib.sha256(setup["stick_key"].encode()).hexdigest()[:16] if setup else None
        if setup:
            self.company = setup["company"]
        # Another setup file: register again. The old approval counts until NexWipe has accepted the new file.
        again = bool(present and self.credential and key_id and self.identity.get("key") != key_id
                     and not (self._refused[0] == key_id and time.monotonic() < self._refused[1]))
        if not self.credential:
            if not setup:
                return self._say("bad_setup", problem, 5) if problem else self._say("no_setup", "", 5)
            if self._refused[0] == key_id and time.monotonic() < self._refused[1]:
                return 5   # keeps the refusal on the screen; a new setup file is tried at once

        server_time = self.api.health()
        self.network = self.net.current()
        if present:
            old = self.store.read("server_time") or ""
            if not old.isdigit() or server_time >= int(old) + 3600:   # hourly is enough and spares the stick
                self.store.write("server_time", str(int(server_time)))
        if again or not self.credential:
            wait = self._enroll(usb, setup["stick_key"], key_id)
            if wait is not None:
                return wait
        return self._checkin(usb, present)

    def _enroll(self, usb: dict, key: str, key_id: str) -> float | None:
        status, out = self.api.post("/eraser/enroll", {
            "stick_key": key, "stick_id": self.identity["stick_id"], "usb_serial": usb["usb_serial"],
            "usb_size_bytes": usb["size_bytes"], "version": self.version})
        credential = out.get("credential")
        if status == 201 and re.fullmatch(r"nwest_[0-9a-f]{64}", str(credential)):
            self._keep("permit", None, True)   # registering again never keeps an earlier approval
            self.identity["key"] = key_id
            self.store.write("identity.json", json.dumps(self.identity))
            self._keep("credential", credential, True)
            return None
        code, message = self._error(out)
        if self.credential and code in ("blocked", "not_enabled", "unauthorized", "setup_cancelled", "rate_limited"):
            self._refused = (key_id, time.monotonic() + KEY_RETRY)
            return None   # the new file is refused: go on with the approval the stick has, which the check-in tests
        if code == "blocked":
            self._keep("permit", None, True)
            return self._say("blocked", message, 300)
        if code == "not_enabled":
            return self._say("not_enabled", message, 60)
        if code in ("unauthorized", "setup_cancelled", "rate_limited"):
            self._refused = (key_id, time.monotonic() + KEY_RETRY)
            return self._say("bad_setup", message, 60)
        raise NoAnswer(f"NexWipe answered with an error ({status}). Trying again.")

    def _checkin(self, usb: dict, present: bool) -> float:
        with self._lock:
            notice = self._notices[0] if self._notices else None
            erasing, laptop = notice or self._erasing
        status, out = self.api.post("/eraser/checkin", {
            "version": self.version, "permit_id": (permit_info(self.permit) or {}).get("permit_id"), "erasing": erasing, "laptop": laptop},
            self.credential)
        code, message = self._error(out)
        if status == 401 and code == "unauthorized" and not re.search("timestamp|nonce", message, re.I):
            self._keep("credential", None, present)
            return self._say("waiting", "Registering this stick again.", 5)
        state = out.get("status")
        if status != 200 or state not in STATUSES:
            raise NoAnswer(f"NexWipe answered with an error ({status}). Trying again.")

        with self._lock:
            if notice and self._notices and self._notices[0] is notice:
                self._notices.pop(0)
                self._erasing = notice
            more = bool(self._notices)
        if state in ("waiting", "blocked"):
            self._keep("permit", None, present)
        elif state == "approved" and present and permit_info(out.get("permit") if isinstance(out.get("permit"), str) else None):
            self._keep("permit", out["permit"], present)
        wait = out.get("next_checkin_seconds")
        wait = min(600, max(5, wait)) if type(wait) in (int, float) else 60
        if not present:
            self._say("stick_problem", "The USB stick is not plugged in. Plug it in and restart the laptop.")
        elif state == "waiting" and usb["usb_serial"] is None:
            self._say("no_usb_serial", "This USB stick has no serial number, so it cannot be approved. Use another USB stick.")
        elif state == "approved" and not self.permit:
            self._say(state, "Approved, but NexWipe could not make the permit yet. Ask your administrator." if out.get("signing_ready") is False else "")
        else:
            self._say(state)
        return 0 if more else wait

    @staticmethod
    def _error(out: dict) -> tuple:
        e = out.get("error") if isinstance(out.get("error"), dict) else {}
        return str(e.get("code") or ""), str(e.get("message") or "")[:200]

    def _offline(self, message: str) -> float:
        self.network = self.net.current()
        if self.network is None:
            message = "No network. Plug in a cable or choose a Wi-Fi."
            if self._wifi and time.monotonic() >= self._next_wifi:
                self._next_wifi = time.monotonic() + 60
                if self.net.join(**self._wifi)["ok"]:
                    self.network = self.net.current()
                    return self._say("no_internet", "Connecting", 0)
        return self._say("no_internet", message)

    def run(self) -> None:
        while not self._stop:
            self._wake.clear()
            before = self.state
            try:
                wait = self.step()
            except Exception as e:  # noqa: BLE001 - the service must live on; never log values, they may be secrets
                print(f"nw-link error: {e.__class__.__name__}", file=sys.stderr, flush=True)
                wait = 15
            if self.state != before:
                print(f"nw-link state: {self.state}", file=sys.stderr, flush=True)
            self._wake.wait(wait)

    def stop(self) -> None:
        self._stop = True
        self._wake.set()
