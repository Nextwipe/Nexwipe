"""Erasure report (part 5): one report per laptop session, kept on the stick, as a readable page and a data file.
Design: docs/superpowers/specs/2026-12-16-eraser-m1-part5-report-and-marker-test-design.md
Presentation only: never touches a drive. The session lives in <state_dir>/reports/session.json so a restart of the
engine (crash or power cut) keeps the same report; a drive still in progress then becomes "Interrupted — not erased".
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import uuid

SCHEMA = "nexwipe-erasure-report/1"
TIME_SOURCE = "laptop clock (UTC as Linux reads it; not checked against the internet)"
LAB_STAMP = "TEST REPORT — lab stick, not for customers"
COMPANY_STAMP = "Company record — not a certificate (unsigned)"
IN_PROGRESS, INTERRUPTED, NOT_THIS_SESSION = ("In progress — not erased yet", "Interrupted — not erased",
                                              "Not erased in this session")
LAPTOP_KEYS = ("manufacturer", "model", "serial", "bios_version", "cpu", "memory_kb")


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _known(value, why: str) -> dict:
    return {"value": value, "unknown": None if value not in (None, "") else why}


def _write(path: str, text: str) -> None:
    """Temp file, flushed to the stick, renamed over the old one, then the folder flushed: a power cut leaves either
    the old or the new file (plus at worst a stray .tmp), never half a report."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        fd = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass  # some file systems cannot flush a folder; the file itself is already flushed


def file_stem(created_at: str, laptop_serial) -> str:
    """<yyyymmdd>_<hhmmss>_<laptop serial>_report (Blancco's default pattern plus the serial)."""
    stamp = re.sub(r"[^0-9T]", "", created_at or "").replace("T", "_")[:15] or "unknown-time"
    serial = re.sub(r"[^A-Za-z0-9._-]", "_", str(laptop_serial).strip())[:64] if laptop_serial else "unknown-serial"
    return f"{stamp}_{serial}_report"


def save(data: dict, page: str, hidden_dir: str, visible_dir) -> dict:
    """Hidden NW-ERASER copy first (journaled, power-cut safe; failures there raise), then the visible NEXWIPE copy
    (never raises: the reason goes to the screen)."""
    stem = file_stem(data.get("created_at"), ((data.get("laptop") or {}).get("serial") or {}).get("value"))
    body = json.dumps(data, indent=1, ensure_ascii=False)
    os.makedirs(hidden_dir, exist_ok=True)
    _write(os.path.join(hidden_dir, stem + ".json"), body)
    _write(os.path.join(hidden_dir, stem + ".html"), page)
    if not visible_dir:
        return {"saved_to": None, "error": "Report could not be saved to the stick: no visible stick section on this stick"}
    try:
        if not os.path.isdir(visible_dir):
            raise OSError(f"folder {visible_dir} not found")
        _write(os.path.join(visible_dir, stem + ".json"), body)
        _write(os.path.join(visible_dir, stem + ".html"), page)
    except OSError as e:
        return {"saved_to": None, "error": f"Report could not be saved to the stick: {e.strerror or e}"[:300]}
    return {"saved_to": "reports/" + stem + ".html", "error": None}


class Session:
    def __init__(self, state_dir: str, scan, lab: bool, image_release: str, now=time.time,
                 new_id=lambda: str(uuid.uuid4()), visible_dir=None):
        self.dir = os.path.join(state_dir, "reports")
        self.path = os.path.join(self.dir, "session.json")
        self.scan, self.lab, self.image, self.now, self.new_id = scan, lab, image_release, now, new_id
        self.visible_dir = visible_dir
        self.lock = threading.Lock()
        self._status = {"saved_to": None, "error": None}
        self._changed = False
        self.s = self._load()
        self._fresh = True  # no drive started yet in this engine run
        if self._changed:  # a drive was cut off: the copies on the stick must say so now, not "In progress"
            try:
                self._save()
            except OSError:
                pass

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            return None
        for e in s.get("entries", []):  # this engine just started: nothing can still be running
            if e.get("result") == IN_PROGRESS:
                self._changed = True
                e["result"], e["reason"] = INTERRUPTED, "The erase was cut off (restart or power cut) before it finished."
        return s

    def _laptop(self) -> tuple:
        try:
            sc = self.scan() or {}
            why = "not reported by the laptop"
        except Exception as e:  # noqa: BLE001 - the report is still written; the reason is shown
            sc, why = {}, f"laptop scan failed: {e}"[:300]
        m = sc.get("machine") or {}
        laptop = {k: _known(m.get(k), why) for k in LAPTOP_KEYS}
        return laptop, [w.get("text") for w in sc.get("machine_warnings") or []], sc.get("drives") or []

    def _ensure(self):
        """Called at drive start: the scan decides whether this is still the same laptop."""
        laptop, warnings, drives = self._laptop()
        serial = laptop["serial"]["value"]
        if self.s is not None and not laptop["model"]["value"] and not serial:
            return  # no laptop data right now (a rescan is running): keep this session and what it knows
        # A laptop without a readable serial cannot be told apart from the next one: such a laptop gets a new report
        # at its first drive of each start-up, so two white-box laptops never share one.
        if self.s is None or self.s.get("laptop_serial") != serial or (serial is None and self._fresh):
            t = self.now()
            self.s = {"report_id": self.new_id(), "created_at": _iso(t), "laptop_serial": serial, "entries": []}
        self.s.update(laptop=laptop, laptop_warnings=warnings, updated_at=_iso(self.now()),
                      scanned=[{"serial": d.get("serial"), "model": d.get("model"), "kind": d.get("kind"),
                                "size_bytes": d.get("capacity_bytes"), "name": d.get("name"),
                                "warnings": [w.get("text") for w in d.get("warnings") or []],
                                "health": (d.get("health") or {}).get("value")} for d in drives])

    def _entry(self, job: dict) -> dict:
        for e in self.s["entries"]:
            if e["serial"] == job.get("serial"):
                return e
        e = {"serial": job.get("serial")}
        self.s["entries"].append(e)
        return e

    def drive_started(self, job: dict) -> None:
        with self.lock:
            self._ensure()
            self._fresh = False
            e = self._entry(job)
            e.clear()
            e.update(serial=job.get("serial"), model=job.get("model"), name=job.get("name"),
                     size_bytes=job.get("total_bytes"), method=job.get("standard"), result=IN_PROGRESS,
                     started_at=_iso(self.now()))
            self._save()

    def drive_finished(self, job: dict, result: dict) -> None:
        with self.lock:
            if self.s is None:
                self._ensure()
            e = self._entry(job)
            e.update(serial=job.get("serial"), model=job.get("model"), name=job.get("name"),
                     method=result.get("standard") or job.get("standard"), result=result.get("result"),
                     reason=result.get("reason"), level=result.get("level"), level_note=result.get("level_note"),
                     started_at=result.get("started_at") or e.get("started_at"), finished_at=result.get("finished_at"),
                     verify_pct=result.get("verify_pct"), steps=result.get("steps") or [],
                     notes=result.get("notes") or [], next_steps=result.get("next_steps") or [],
                     write_errors=len(result.get("write_error_offsets") or []),
                     read_errors=len(result.get("read_error_offsets") or []))
            self.s["updated_at"] = _iso(self.now())
            self._save()

    def _save(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        _write(self.path, json.dumps(self.s, indent=1, ensure_ascii=False))
        data = self._data()
        self._status = save(data, render_html(data), self.dir, self.visible_dir)

    def status(self) -> dict:
        with self.lock:
            return dict(self._status)

    def data(self) -> dict:
        with self.lock:
            return self._data()

    def _data(self) -> dict:
        s = json.loads(json.dumps(self.s or {}))
        by_serial = {d.get("serial"): d for d in s.get("scanned", [])}
        drives = []
        for e in s.get("entries", []):
            d = by_serial.get(e["serial"], {})
            drives.append({"kind": d.get("kind"), "warnings": d.get("warnings", []), "health": d.get("health"),
                           "size_bytes": e.get("size_bytes") or d.get("size_bytes"), **e})
        done = {e["serial"] for e in s.get("entries", [])}
        drives += [{**d, "result": NOT_THIS_SESSION} for d in s.get("scanned", []) if d.get("serial") not in done]
        return {"schema": SCHEMA, "report_id": s.get("report_id"), "lab": self.lab, "created_at": s.get("created_at"),
                "updated_at": s.get("updated_at"), "time_source": TIME_SOURCE,
                "eraser": {"version": _version(), "image": self.image},
                "laptop": s.get("laptop") or {k: _known(None, "no drive erased yet") for k in LAPTOP_KEYS},
                "laptop_warnings": s.get("laptop_warnings", []), "drives": drives,
                "signature": "planned (milestone 2)", "uploaded": "planned (milestone 2)"}

    def html(self) -> str:
        return render_html(self.data())


def _version() -> str:
    from . import VERSION
    return VERSION


# ------------------------------------------------------------------------------------------------ page
CSS = """body{font:14px/1.45 system-ui,Segoe UI,Arial,sans-serif;color:#111;max-width:860px;margin:24px auto;padding:0 16px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:22px 0 6px;border-bottom:1px solid #ccc;padding-bottom:3px}
.stamp{border:3px solid #b00;color:#b00;font-weight:700;padding:8px;text-align:center;margin:10px 0}
table{border-collapse:collapse;width:100%}td,th{text-align:left;vertical-align:top;padding:3px 8px 3px 0}
th{width:34%;color:#444;font-weight:600}.ok{color:#060;font-weight:700}.bad{color:#b00;font-weight:700}
.drive{border:1px solid #ccc;border-radius:6px;padding:10px 12px;margin:12px 0;break-inside:avoid}
.small{color:#555;font-size:12px}ul{margin:4px 0 4px 18px;padding:0}"""


def _e(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def _val(k: dict) -> str:
    if isinstance(k, dict) and "unknown" in k:
        return _e(k["value"]) if k.get("unknown") is None else f'<span class="small">not known ({_e(k["unknown"])})</span>'
    return _e(k)


def _gb(n) -> str:
    return f"{n / 1e9:.0f} GB" if isinstance(n, (int, float)) and n else "size not reported"


def _rows(pairs) -> str:
    return "<table>" + "".join(f"<tr><th>{_e(a)}</th><td>{b}</td></tr>" for a, b in pairs) + "</table>"


def _list(items) -> str:
    return "<ul>" + "".join(f"<li>{_e(i)}</li>" for i in items) + "</ul>" if items else "none"


def _drive(d: dict) -> str:
    res = d.get("result") or ""
    cls = "ok" if res == "Erased" else "bad"
    level = d.get("level") if res == "Erased" else "none"
    pairs = [("What was erased", _e(f'{d.get("model") or "Model not reported"} · serial {d.get("serial") or "not reported"}'
                                    f' · {_gb(d.get("size_bytes"))}' + (f' · {d["kind"]}' if d.get("kind") else ""))),
             ("Method", _e(d.get("method") or "—")),
             ("Result", f'<span class="{cls}">{_e(res)}</span>' + (f" — {_e(d['reason'])}" if d.get("reason") else "")),
             ("Level reached", f"{_e(level or 'none')} — checked by NexWipe Eraser"
              + (f'<div class="small">{_e(d["level_note"])}</div>' if d.get("level_note") and res == "Erased" else ""))]
    if d.get("started_at"):
        pairs.append(("Started / finished", _e(f'{d.get("started_at")} / {d.get("finished_at") or "—"}')))
    if d.get("verify_pct") is not None:
        pairs.append(("Checked after erasing", _e(f'{d["verify_pct"]}% of the drive read back')))
    if d.get("steps"):
        pairs.append(("Steps", "<ul>" + "".join(
            f'<li>{_e(s.get("step"))}{" — " + _e(s.get("pattern")) if s.get("pattern") else ""}'
            f'{" · " + _e(s["seconds"]) + " s" if s.get("seconds") is not None else ""}'
            f'{" · ended " + _e(s["ended_at"]) if s.get("ended_at") else ""}</li>' for s in d["steps"]) + "</ul>"))
    if "write_errors" in d:
        pairs.append(("Errors", _e(f'{d["write_errors"]} write, {d["read_errors"]} read')))
    if d.get("health"):
        pairs.append(("Health at scan", _e(", ".join(f"{k} {v}" for k, v in d["health"].items()))))
    pairs += [("Notes", _list(d.get("notes"))), ("Warnings at scan", _list(d.get("warnings")))]
    if d.get("next_steps"):
        pairs.append(("What to try next", _list(d["next_steps"])))
    return f'<div class="drive">{_rows(pairs)}</div>'


def render_html(data: dict) -> str:
    lap = data.get("laptop") or {}
    head = [("Report ID", _e(data.get("report_id"))), ("Created / last updated",
            _e(f'{data.get("created_at")} / {data.get("updated_at")}')), ("Time source", _e(data.get("time_source"))),
            ("NexWipe Eraser", _e(f'{data["eraser"]["version"]} (image {data["eraser"]["image"]})'))]
    laptop = [("Maker", _val(lap.get("manufacturer"))), ("Model", _val(lap.get("model"))),
              ("Serial number", _val(lap.get("serial"))), ("BIOS version", _val(lap.get("bios_version"))),
              ("Processor", _val(lap.get("cpu"))), ("Memory (kB)", _val(lap.get("memory_kb"))),
              ("Laptop notes", _list(data.get("laptop_warnings")))]
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>NexWipe Eraser — Erasure report {_e(data.get('report_id'))}</title><style>{CSS}</style></head><body>"
            "<h1>NexWipe Eraser — Erasure report</h1>"
            + f'<div class="stamp">{_e(LAB_STAMP if data.get("lab") else COMPANY_STAMP)}</div>'
            + _rows(head) + "<h2>Laptop</h2>" + _rows(laptop)
            + "<h2>Drives</h2>" + ("".join(_drive(d) for d in data.get("drives", [])) or "<p>No drives.</p>")
            + f'<p class="small">Signature: {_e(data.get("signature"))}. Uploaded to NexWipe: {_e(data.get("uploaded"))}.'
            "</p></body></html>")
