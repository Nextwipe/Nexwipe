"""Erase jobs for the laptop screen (lab and company sticks): every safety check before a wipe, progress, pause/cancel,
progress files for resume and saved results. Design: docs/superpowers/specs/2026-12-01-eraser-m1-part3b-lab-erasing-design.md
A lab stick erases only listed drives; a company stick (gate set) needs a valid permit and erases internal drives only.
"""
import json
import os
import re
import threading
import time

from . import firmware, methods, wipe
from .standards import RESUMABLE, STANDARDS, step_names
from .wipe import utc_iso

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


def on_mains(root: str = "/"):
    """True on mains power, False on battery only, None when the machine reports no power supplies (a desktop)."""
    base = os.path.join(root, "sys/class/power_supply")
    seen = False
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        try:
            with open(os.path.join(base, name, "type")) as f:
                kind = f.read().strip()
            if kind == "Mains":
                with open(os.path.join(base, name, "online")) as f:
                    if f.read().strip() == "1":
                        return True
            seen = seen or kind in ("Mains", "Battery")
        except OSError:
            continue
    return False if seen else None


def real_fw(drive: dict, sleepwake=None, progress=None):
    """The drive's own erase command for one job, on the real stick (tests pass a fake fw_for)."""
    name, kind = drive["name"], methods.kind_of(drive)
    sup = ((drive.get("firmware_support") or {}).get("value")) or {}

    def fw(key, log):
        if kind == "nvme":
            why = firmware.nvme_controller_ok(name, {name}, firmware.run)
            if why:
                raise firmware.FirmwareFailed(why)
            firmware.run_nvme(key, name, firmware.run, log, progress=progress)
        else:
            firmware.run_ata(key, name, firmware.run, log, drive.get("capacity_bytes") or 0,
                             minutes=sup.get("ese_minutes" if key == "ese" else "se_minutes"),
                             sleepwake=sleepwake, progress=progress)
    return fw


def real_recover(drive: dict, log: list) -> list:
    return firmware.recover(methods.kind_of(drive), drive["name"], firmware.run, log)


SECTIONS_UNKNOWN = ("This drive did not say whether it has hidden sections (NVMe namespaces). The part the laptop can see was treated; "
                    "a hidden section, which is rare, would not have been.")


def nvme_hidden(drive: dict):
    """Data outside the visible NVMe section: True = known to be possible, False = none, None = the drive did not say."""
    areas, ns = ((drive.get(k) or {}).get("value") for k in ("areas", "namespaces"))
    detached = (ns or {}).get("detached")
    if (areas or {}).get("unallocated_bytes") or (ns or {}).get("attached_without_block_device") or (detached and isinstance(detached, list)):
        return True
    return False if areas and isinstance(detached, list) else None


def company_rule(drive: dict, standard: str):
    """None when a company stick may use this method on this drive, else the plain reason. NVMe: refused when the drive is
    known to have hidden sections (not when it does not say: the tested Dell never does; the result then carries a note).
    SATA: overwriting only and no hidden areas, until a SATA laptop is tested (nothing here removes a hidden area, so data could be left behind)."""
    kind = methods.kind_of(drive)
    if drive.get("transport") not in ("nvme", "sata") or kind is None:
        return "This stick erases internal NVMe and SATA drives only."
    if not (drive.get("serial") or "").strip():
        return "This drive reports no serial number, so it cannot be erased safely."
    if kind == "nvme":
        return "This drive has hidden sections that this stick cannot erase, so data would be left behind." if nvme_hidden(drive) else None
    if standard in methods.METHODS:
        return "On SATA drives this stick can only overwrite; the drive's own erase commands are not released yet."
    hpa, dco = ((drive.get(k) or {}).get("value") for k in ("hpa", "dco"))
    if not hpa or not dco or "hidden_sectors" not in dco:
        return "This drive's hidden areas could not be read, so data could be left behind. This stick cannot erase it."
    if hpa.get("hpa") or dco["hidden_sectors"]:
        return "This drive has a hidden area that this stick cannot remove, so data would be left behind."
    return None


def _safe_name(serial: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", serial)


class Jobs:
    def __init__(self, state_dir: str, lab_serials: set, by_id_dir: str = "/dev/disk/by-id", dev_dir: str = "/dev",
                 temperature=None, runner=wipe.run, allow_block_device: bool = True, sys_block: str = "/sys/block",
                 unlocker=None, heat_limit=None, fw_for=real_fw, recover=real_recover, root: str = "/",
                 sleepwake=None, method_runner=methods.run_method, reporter=None, gate=None):
        # lab_serials: a set, or a function returning one (the stick re-reads its list, so a late stick is picked up)
        # gate (company stick): asked at every start, returns None or the reason there is no valid permit
        self.state_dir, self._lab, self.heat_limit, self.gate = state_dir, lab_serials, heat_limit, gate
        self.by_id_dir, self.dev_dir, self.sys_block, self.unlocker = by_id_dir, dev_dir, sys_block, unlocker
        self.temperature, self.runner, self.allow_block_device = temperature, runner, allow_block_device
        self.lock, self.jobs, self.controls = threading.Lock(), {}, {}
        self.fw_for, self.recover, self.root, self.sleepwake = fw_for, recover, root, sleepwake
        self.method_runner = method_runner
        self.reporter = reporter  # the erasure report (part 5): told when each drive starts and finishes

    def _report(self, what: str, *args):
        """Never lets the report stop an erase: a failure becomes a note on the drive's result."""
        if not self.reporter:
            return None
        try:
            getattr(self.reporter, what)(*args)
        except Exception as e:  # noqa: BLE001
            return f"Report could not be written: {e}"[:300]
        return None

    @property
    def lab(self) -> set:
        return set(self._lab()) if callable(self._lab) else self._lab

    @property
    def enabled(self) -> bool:
        return self.gate is not None or bool(self.lab)

    def busy(self) -> bool:
        with self.lock:
            return any(j["state"] != "done" for j in self.jobs.values())

    def _path(self, sub: str, name: str) -> str:
        return os.path.join(self.state_dir, sub, name)

    def options(self, drives: list = None) -> dict:
        """drives: the latest scan's drives, so the screen lists only methods each drive can run."""
        with self.lock:
            jobs = [dict(j) for j in self.jobs.values()]
        lab, company = self.lab, self.gate is not None
        rule = company_rule if company else lambda d, k: None
        return {"enabled": self.enabled, "lab_image": not company, "company": company, "lab_serials": sorted(lab),
                "blocked": {d.get("id"): rule(d, DEFAULT_STANDARD) for d in drives or []} if company else {}, "default_standard": DEFAULT_STANDARD, "default_verify_pct": DEFAULT_VERIFY_PCT,
                "standards": [{"key": k, "name": n, "steps": step_names(k), "resumable": k in RESUMABLE}
                              for k, (n, _) in STANDARDS.items()],
                "methods": [{"key": k, "name": n, "steps": methods.step_names(k), "firmware": True}
                            for k, (n, _) in methods.METHODS.items()],
                "available": {d.get("id"): {k: methods.available(k, d) or rule(d, k) for k in methods.METHODS} for d in drives or []},
                "steps_for": {d.get("id"): {k: methods.step_names(k, d) for k in methods.METHODS} for d in drives or []},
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
        folder = os.path.join(self.state_dir, "inflight")
        for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            try:
                with open(os.path.join(folder, f)) as fh:
                    out.append({"serial": f[:-5], "kind": "firmware", "command": json.load(fh)["name"]})
            except (OSError, ValueError, KeyError, TypeError):
                out.append({"serial": f[:-5], "kind": "firmware", "command": "its own erase command"})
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
        is_method = standard in methods.METHODS
        if standard not in STANDARDS and not is_method:
            raise Refused("Unknown erasure standard.")
        if not isinstance(verify_pct, (int, float)) or not 0 < verify_pct <= 100:
            raise Refused("Verification must be above 0% and at most 100%.")
        serial, name = (drive.get("serial") or "").strip(), drive.get("name") or ""
        if self.gate:
            why = company_rule(drive, standard) or (None if dry_run else self.gate())
            if why:
                raise Refused(why)
        elif not serial or serial not in self.lab:
            raise Refused("This drive is not on this lab stick's list of test drives.")
        if is_method:
            why = methods.available(standard, drive)
            if why:
                raise Refused(why)
            if on_mains(self.root) is False:
                raise Refused("Plug the laptop into mains power before a drive erases itself.")
        title = methods.METHODS[standard][0] if is_method else STANDARDS[standard][0]
        steps = methods.step_names(standard, drive) if is_method else step_names(standard)
        if dry_run:
            out = {"dry_run": True, "drive": drive.get("id"), "device": f"/dev/{name}", "serial": serial,
                   "standard": title, "steps": steps, "verify_pct": max(10, verify_pct) if is_method else verify_pct}
            if is_method:
                cmd = methods.pick(methods.CHAINS.get((standard, methods.kind_of(drive)), []),
                                   (drive.get("firmware_support") or {}).get("value"))
                out["command"] = firmware.COMMANDS[cmd]["name"] if cmd else None
            return out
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
                   "standard": title, "steps": steps, "step": 0, "done_bytes": 0,
                   "total_bytes": drive.get("capacity_bytes") or 0, "state": "running", "started": time.time(),
                   "result": None, "firmware_running": False}
            self.jobs[job_id] = job
            self.controls[job_id] = wipe.Control()
        threading.Thread(target=self._run, args=(job_id, standard, verify_pct, remove_hidden, drive.get("transport"),
                                                 dict(drive)), daemon=True).start()
        return dict(job)

    def _run(self, job_id: str, standard: str, verify_pct: float, remove_hidden: bool = True, transport: str = None,
             drive: dict = None):
        job, control = self.jobs[job_id], self.controls[job_id]
        drive, is_method = drive or {}, standard in methods.METHODS
        inflight = self._path("inflight", _safe_name(job["serial"]) + ".json")

        def progress(i, done, total):
            job.update(step=i, done_bytes=done, total_bytes=total or job["total_bytes"])

        unlock_notes, unlock_log = [], wipe.StepLog()
        if self.gate and methods.kind_of(drive) == "nvme" and nvme_hidden(drive) is None:
            unlock_notes.append(SECTIONS_UNKNOWN)
        note = self._report("drive_started", dict(job))
        if note:
            unlock_notes.append(note)
        try:
            os.makedirs(os.path.join(self.state_dir, "resume"), exist_ok=True)
        except OSError as e:  # wipe.run also notes that resume is off
            unlock_notes.append(f"Progress folder could not be made ({e.strerror}): {writable(self.state_dir)}"[:600])
        recover_log = wipe.StepLog()
        if os.path.exists(inflight):  # last time the power was cut while this drive erased itself
            job["state_text"] = "Checking the drive after the power cut…"
            try:
                unlock_notes += self.recover(drive, recover_log)
            except Exception as e:  # noqa: BLE001 - reported; the new job's own checks decide the result
                unlock_notes.append(f"Check after the power cut failed: {e}"[:300])
            try:
                os.remove(inflight)
            except OSError:
                pass
            job.pop("state_text", None)
        if is_method:
            return self._run_method(job, control, standard, verify_pct, drive, inflight, unlock_notes, recover_log)
        if remove_hidden and self.unlocker:
            job["state_text"] = "Checking for hidden areas. The screen may go black for a few seconds: do not touch."
            try:
                with self.lock:  # never put the laptop to sleep while another drive is being written
                    others = any(j["state"] in ("running", "paused") and j["id"] != job_id for j in self.jobs.values())
                unlock_notes += self.unlocker(job["name"], transport, unlock_log.append, may_sleep=not others)
            except Exception as e:  # noqa: BLE001 - optional step: report and carry on with the wipe
                unlock_notes += [f"Hidden-area check failed (optional step): {e}"[:300]]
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
        self._finish(job, result, unlock_notes, recover_log + unlock_log)

    def _run_method(self, job, control, standard, verify_pct, drive, inflight, notes, log):
        """A method with the drive's own erase command (part 4). Hidden-area removal is mandatory here."""
        def progress(i, done, total):
            job.update(step=i, done_bytes=done, total_bytes=total or job["total_bytes"])

        def hidden():
            if not self.unlocker:
                return []
            with self.lock:
                others = any(j["state"] in ("running", "paused") and j["id"] != job["id"] for j in self.jobs.values())
            got = self.unlocker(job["name"], drive.get("transport"), log.append, may_sleep=not others)
            # unlock.py words every failure "... data there may remain"; anything else is information.
            notes.extend(n for n in got if "may remain" not in n)
            return [n for n in got if "may remain" in n]

        def sleepwake():  # never put the laptop to sleep while another drive is being written or erasing itself
            with self.lock:
                others = any(j["state"] in ("running", "paused") and j["id"] != job["id"] for j in self.jobs.values())
            if others:
                raise firmware.FirmwareFailed("The drive is frozen (locked against erase commands) and the laptop cannot "
                                              "sleep to free it while another drive is being erased; erase this drive on its own.")
            return self.sleepwake() if self.sleepwake else []

        inner = self.fw_for(drive, sleepwake=sleepwake,
                            progress=lambda f: job.update(done_bytes=int(f * 1000), total_bytes=1000))

        def fw(key, fw_log):
            job.update(firmware_running=True, state_text="Do not switch off or unplug: the drive is erasing itself.")
            try:
                inner(key, fw_log)
            finally:
                job["firmware_running"] = False
                job.pop("state_text", None)

        limit = self.heat_limit(job["name"]) if self.heat_limit else None
        heat = None if not self.temperature else wipe.Heat(lambda: self.temperature(job["name"]), **(
            {"pause_at": limit, "resume_at": limit - 10} if limit else {}))

        def tick():
            control.check()
            if heat:
                heat.check()

        try:
            os.makedirs(os.path.dirname(inflight), exist_ok=True)
        except OSError as e:
            notes.append(f"Power-cut note folder could not be made ({e.strerror})")
            inflight = None
        try:
            result = self.method_runner(os.path.join(self.dev_dir, job["name"]), standard, drive, verify_pct, fw,
                                        hidden=hidden, still_same=lambda: self._same_device(job["name"], job["serial"]),
                                        progress=progress, inflight_path=inflight,
                                        allow_block_device=self.allow_block_device, tick=tick)
        except Exception as e:  # noqa: BLE001 - never Erased; the reason is shown
            result = {"result": "Not erased", "reason": f"Engine error: {e}"[:300], "notes": [], "level": "none"}
        job["firmware_running"] = False
        self._finish(job, result, notes, log)

    def _finish(self, job, result, unlock_notes, unlock_log):
        result = {"drive": {k: job[k] for k in ("serial", "model", "name")}, **result,
                  "started_at": utc_iso(job["started"]), "finished_at": utc_iso(time.time())}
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
        note = self._report("drive_finished", dict(job), result)
        if note:
            result.setdefault("notes", []).append(note)
        with self.lock:
            job.update(state="done", result={k: result.get(k) for k in ("result", "reason", "notes", "steps", "level", "level_note", "next_steps")})

    def act(self, job_id: str, action: str) -> dict:
        with self.lock:
            job, control = self.jobs.get(job_id), self.controls.get(job_id)
            if not job or job["state"] == "done":
                raise Refused("No such running job.")
            if job.get("firmware_running") and action in ("pause", "cancel"):
                raise Refused("The drive is erasing itself; it cannot be paused or stopped.")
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
