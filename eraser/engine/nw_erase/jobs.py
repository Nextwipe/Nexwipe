"""Erase jobs for the laptop screen (lab stick only): every safety check before a wipe, progress, pause/cancel,
progress files for resume and saved results. Design: docs/superpowers/specs/2026-12-01-eraser-m1-part3b-lab-erasing-design.md
"""
import json
import os
import re
import threading
import time

from . import wipe
from .standards import RESUMABLE, STANDARDS, step_names

DEFAULT_STANDARD = "hmg_is5_lower"  # until the Prepare stick page sets one (plan step 08)
DEFAULT_VERIFY_PCT = 1


class Refused(Exception):
    """A wipe request that fails a safety check; the message is shown on the screen."""


def read_lab_list(*paths: str) -> set:
    """Serials from every readable list; utf-8-sig and strip() accept files saved on Windows/Mac (BOM, CRLF)."""
    serials = set()
    for path in paths:
        try:
            with open(path, encoding="utf-8-sig") as f:
                serials |= {s.strip() for s in f if s.strip() and not s.lstrip().startswith("#")}
        except (OSError, UnicodeDecodeError):
            pass
    return serials


def writable(folder: str) -> str:
    """Start-up check for the diagnostic log: can this program (inside its systemd sandbox) save results there?"""
    test = os.path.join(folder, ".nw-write-test")
    try:
        with open(test, "w") as f:
            f.write("ok")
        os.remove(test)
        return "writable"
    except OSError as e:
        try:
            with open("/proc/self/mountinfo") as f:
                seen = [line.strip() for line in f if f" {folder} " in line]
        except OSError:
            seen = []
        return f"NOT writable ({e.strerror}); mount as this program sees it: {seen or 'not mounted'}"


def nvme_pause_at(name: str, identify=None):
    """Pause limit for an NVMe drive: just under its own warning temperature (WCTEMP, Identify Controller bytes
    266-267, kelvin), so long wipes don't stop for heat the drive itself considers normal. None = keep the default."""
    m = re.fullmatch(r"(nvme\d+)n\d+", name)
    if not m:
        return None
    try:
        if identify is None:
            from nw_eraser.vendored.capabilities import _identify_controller_ioctl as identify
        idc = identify(f"/dev/{m.group(1)}")
        warn = int.from_bytes(idc[266:268], "little") - 273
    except (OSError, ValueError, ImportError):
        return None
    return warn - 3 if 60 <= warn <= 90 else None  # 0 = not reported; outside 60-90 °C = implausible, keep default


def _safe_name(serial: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", serial)


class Jobs:
    def __init__(self, state_dir: str, lab_serials: set, by_id_dir: str = "/dev/disk/by-id", dev_dir: str = "/dev",
                 temperature=None, runner=wipe.run, allow_block_device: bool = True, sys_block: str = "/sys/block",
                 unlocker=None, heat_limit=None):
        # lab_serials: a set, or a function returning one (the stick re-reads its list, so a late stick is picked up)
        self.state_dir, self._lab, self.heat_limit = state_dir, lab_serials, heat_limit
        self.by_id_dir, self.dev_dir, self.sys_block, self.unlocker = by_id_dir, dev_dir, sys_block, unlocker
        self.temperature, self.runner, self.allow_block_device = temperature, runner, allow_block_device
        self.lock, self.jobs, self.controls = threading.Lock(), {}, {}

    @property
    def lab(self) -> set:
        return set(self._lab()) if callable(self._lab) else self._lab

    @property
    def enabled(self) -> bool:
        return bool(self.lab)

    def _path(self, sub: str, name: str) -> str:
        return os.path.join(self.state_dir, sub, name)

    def options(self) -> dict:
        with self.lock:
            jobs = [dict(j) for j in self.jobs.values()]
        lab = self.lab
        return {"enabled": bool(lab), "lab_image": True, "lab_serials": sorted(lab), "default_standard": DEFAULT_STANDARD, "default_verify_pct": DEFAULT_VERIFY_PCT,
                "standards": [{"key": k, "name": n, "steps": step_names(k), "resumable": k in RESUMABLE}
                              for k, (n, _) in STANDARDS.items()],
                "jobs": jobs, "interrupted": self.interrupted()}

    def interrupted(self) -> list:
        """Runs cut off by a power loss: restarting the same standard on the same drive continues them."""
        out, folder = [], os.path.join(self.state_dir, "resume")
        for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            try:
                with open(os.path.join(folder, f)) as fh:
                    s = json.load(fh)
                out.append({"serial": f[:-5], "standard": s["standard"], "step": s["step"] + 1})
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return out

    def _same_device(self, name: str, serial: str) -> bool:
        """Re-checked just before opening, because /dev names can be reused after a drive is swapped:
        an internal-drive /dev/disk/by-id link ending in exactly "_<serial>" must point to this device, and the device
        must still be a fixed, non-USB drive (the scan's boot-stick and removable exclusion only ran at scan time)."""
        want = os.path.realpath(os.path.join(self.dev_dir, name))
        tag = "_" + serial.replace(" ", "_")
        try:
            links = os.listdir(self.by_id_dir)
            with open(os.path.join(self.sys_block, name, "removable")) as f:
                removable = f.read().strip() != "0"
            path = os.path.realpath(os.path.join(self.sys_block, name))
        except OSError:
            return False
        if removable or "/usb" in path or "/mmc" in path:
            return False
        return any(link.startswith(("ata-", "nvme-")) and link.endswith(tag)
                   and os.path.realpath(os.path.join(self.by_id_dir, link)) == want for link in links)

    def start(self, drive: dict, standard: str, verify_pct: float, confirm: str, dry_run: bool = False,
              serial_seen: str = None, remove_hidden: bool = True) -> dict:
        if not self.enabled:
            raise Refused("This stick cannot erase.")
        if standard not in STANDARDS:
            raise Refused("Unknown erasure standard.")
        if not isinstance(verify_pct, (int, float)) or not 0 < verify_pct <= 100:
            raise Refused("Verification must be above 0% and at most 100%.")
        serial, name = (drive.get("serial") or "").strip(), drive.get("name") or ""
        if not serial or serial not in self.lab:
            raise Refused("This drive is not on this lab stick's list of test drives.")
        if dry_run:
            return {"dry_run": True, "drive": drive.get("id"), "device": f"/dev/{name}", "serial": serial,
                    "standard": STANDARDS[standard][0], "steps": step_names(standard), "verify_pct": verify_pct}
        if confirm != "ERASE":
            raise Refused("Type ERASE to confirm.")
        if serial_seen != serial:  # the drive behind this id is not the one shown in the confirmation window
            raise Refused("The drive changed since the scan. Scan again.")
        if not self._same_device(name, serial):
            raise Refused("The drive changed since the scan. Scan again.")
        with self.lock:
            if any(j["state"] in ("running", "paused") and (j["name"] == name or j["serial"] == serial)
                   for j in self.jobs.values()):
                raise Refused("This drive is already being erased.")
            job_id = f"j{len(self.jobs) + 1}"
            job = {"id": job_id, "drive": drive.get("id"), "name": name, "serial": serial, "model": drive.get("model"),
                   "standard": STANDARDS[standard][0], "steps": step_names(standard), "step": 0, "done_bytes": 0,
                   "total_bytes": drive.get("capacity_bytes") or 0, "state": "running", "started": time.time(),
                   "result": None}
            self.jobs[job_id] = job
            self.controls[job_id] = wipe.Control()
        threading.Thread(target=self._run, args=(job_id, standard, verify_pct, remove_hidden, drive.get("transport")),
                         daemon=True).start()
        return dict(job)

    def _run(self, job_id: str, standard: str, verify_pct: float, remove_hidden: bool = True, transport: str = None):
        job, control = self.jobs[job_id], self.controls[job_id]

        def progress(i, done, total):
            job.update(step=i, done_bytes=done, total_bytes=total or job["total_bytes"])

        unlock_notes, unlock_log = [], []
        try:
            os.makedirs(os.path.join(self.state_dir, "resume"), exist_ok=True)
        except OSError as e:  # wipe.run also notes that resume is off
            unlock_notes.append(f"Progress folder could not be made ({e.strerror}): {writable(self.state_dir)}"[:600])
        if remove_hidden and self.unlocker:
            job["state_text"] = "Checking for hidden areas. The screen may go black for a few seconds: do not touch."
            try:
                with self.lock:  # never put the laptop to sleep while another drive is being written
                    others = any(j["state"] in ("running", "paused") and j["id"] != job_id for j in self.jobs.values())
                unlock_notes = self.unlocker(job["name"], transport, unlock_log.append, may_sleep=not others)
            except Exception as e:  # noqa: BLE001 - optional step: report and carry on with the wipe
                unlock_notes = [f"Hidden-area check failed (optional step): {e}"[:300]]
            job.pop("state_text", None)
        limit = self.heat_limit(job["name"]) if self.heat_limit else None
        heat = None if not self.temperature else wipe.Heat(lambda: self.temperature(job["name"]), **(
            {"pause_at": limit, "resume_at": limit - 10} if limit else {}))
        try:
            result = self.runner(os.path.join(self.dev_dir, job["name"]), standard, verify_pct=verify_pct,
                                 allow_block_device=self.allow_block_device, progress=progress, heat=heat,
                                 control=control, state_path=self._path("resume", _safe_name(job["serial"]) + ".json"))
        except Exception as e:  # noqa: BLE001 - never Erased; the reason is shown
            result = {"result": "Not erased", "reason": f"Engine error: {e}"[:300], "notes": []}
        result = {"drive": {k: job[k] for k in ("serial", "model", "name")}, **result}
        result["notes"] = unlock_notes + (result.get("notes") or [])
        result["steps"] = unlock_log + (result.get("steps") or [])
        try:
            os.makedirs(os.path.join(self.state_dir, "results"), exist_ok=True)
            with open(self._path("results", f"{_safe_name(job['serial'])}-{time.strftime('%Y%m%d-%H%M%S')}.json"), "w") as f:
                json.dump(result, f, indent=1)
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            result.setdefault("notes", []).append(
                f"Result could not be saved to the stick ({e.strerror}): {writable(self.state_dir)}"[:600])
        with self.lock:
            job.update(state="done", result={k: result.get(k) for k in ("result", "reason", "notes", "steps")})

    def act(self, job_id: str, action: str) -> dict:
        with self.lock:
            job, control = self.jobs.get(job_id), self.controls.get(job_id)
            if not job or job["state"] == "done":
                raise Refused("No such running job.")
            if action == "pause":
                control.pause()
                job["state"] = "paused"
            elif action == "resume":
                control.resume()
                job["state"] = "running"
            elif action == "cancel":
                control.cancel()
            else:
                raise Refused("Unknown action.")
            return dict(job)
