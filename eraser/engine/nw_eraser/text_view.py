"""Plain-text fallback screen for tty1, used when the graphical screen cannot start on a laptop's graphics."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import textwrap
import time
import urllib.request

CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")  # drive firmware strings must not steer the console


TAG = {"block": "BLOCK", "warn": "WARN ", "info": "info "}


def gb(n) -> str:
    return f"{round(n / 1e9)} GB" if n else "size unknown"


def _wrap(prefix: str, text: str, width: int) -> list:
    return textwrap.wrap(text, width, initial_indent=prefix, subsequent_indent=" " * len(prefix))


def _health(d: dict) -> str:
    h = d.get("health") or {}
    if h.get("value") is None:
        return f"Health: unknown ({h['unknown']})" if h.get("unknown") else "Health: not read"
    val = h["value"]
    out = "Health: " + {True: "passed", False: "FAILED"}.get(val.get("health_passed"), "no verdict")
    if val.get("percent_used") is not None:
        out += f", {val['percent_used']}% worn"
    if val.get("temperature_c") is not None:
        out += f", {val['temperature_c']} C"
    return out


# Plain names of the drive's built-in erase commands; same table in screen/app.js (OWN_ERASE).
OWN_ERASE = {"nf_ude": "NVMe Format (user data)", "nf_ce": "NVMe Format (crypto)", "san_be": "Sanitize block erase",
             "san_ce": "Sanitize crypto erase", "san_ow": "Sanitize overwrite", "se": "Secure Erase",
             "ese": "Enhanced Secure Erase", "tcg_ce": "Self-encrypting key change"}


def own_erase(d: dict):
    f = d.get("firmware_support")
    if not f:
        return None
    if f.get("value") is None:
        return f"Own erase commands: unknown ({f.get('unknown', 'not read')})"
    have = [name for k, name in OWN_ERASE.items() if f["value"].get(k)]
    frozen = " (blocked until a short sleep)" if have and f["value"].get("frozen") else ""
    return "Own erase commands: " + (", ".join(have) + frozen if have else "none found")


def _lab() -> bool:
    """A lab image carries the erase engine (build.sh copies nw_erase only into lab images)."""
    return importlib.util.find_spec("nw_erase") is not None


def render(rep: dict, width: int = 80, lab: bool = None, company: dict = None) -> str:
    m = rep.get("machine") or {}
    lab = _lab() if lab is None else lab
    lines = [f"NexWipe Eraser {rep.get('version', '')} - {'LAB BUILD' if lab else 'preview, no erasing'}".strip(),
             "LAB stick: erases only its listed test drives, from the graphical screen only." if lab
             else "This stick cannot erase. It only shows what it finds.",
             " ".join(x for x in (m.get("manufacturer"), m.get("model")) if x) or "Laptop model not reported", ""]
    if company is None and os.environ.get("NW_MODE") == "company":   # its state could not be asked: never call it a lab stick
        company = {"title": "Starting", "help": "The state of this stick is not known yet."}
    if company:   # a company stick: its state instead of the lab or preview lines
        lines[:2] = [f"NexWipe Eraser {rep.get('version', '')}".strip(), *_wrap("", company.get("title", ""), width),
                     *_wrap("", company.get("help", ""), width), "Erasing is started from the graphical screen only."]
    for x in rep.get("machine_warnings", []):
        lines += _wrap(f"[{TAG[x['level']]}] ", x["text"], width)
    drives = rep.get("drives", [])
    lines += ["", f"Drives: {len(drives)}" if drives else "No internal drives found.", ""]
    for d in drives:
        lines.append(f"{d['id']}  {d.get('kind', '')}  {d.get('model') or 'model unknown'}  {gb(d.get('capacity_bytes'))}"[:width])
        lines.append(f"    Serial: {d.get('serial') or 'not reported'}   {_health(d)}"[:width])
        if own_erase(d):
            lines += _wrap("    ", own_erase(d), width)
        for x in d.get("warnings", []):
            lines += _wrap(f"    [{TAG[x['level']]}] ", x["text"], width)
        lines.append("")
    for h in rep.get("hidden_removable", []):
        lines.append(f"Hidden: {h.get('model') or h.get('name')} {gb(h.get('size_bytes'))} (removable, will not be erased)"[:width])
    return CONTROL.sub("", "\n".join(lines))


def render_state(state: dict, width: int = 80, company: dict = None) -> str:
    if state.get("state") == "ready":
        return render(state["report"], width, company=company)
    if state.get("state") == "error":
        return "NexWipe Eraser - preview, no erasing\n\nThe drive scan stopped with an error:\n" + "\n".join(
            textwrap.wrap(CONTROL.sub("", state.get("reason", "unknown")), width))
    return "NexWipe Eraser - preview, no erasing\n\nScanning drives..."


def _company(url: str):
    """The company stick's state for the first lines; None on every other stick (404)."""
    try:
        with urllib.request.urlopen(url.replace("/api/drives", "/api/link"), timeout=5) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def loop(url: str = "http://127.0.0.1:8088/api/drives", every: int = 10) -> None:
    """Show the engine's current state on the console, refreshed every few seconds."""
    while True:
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                state = json.loads(r.read())
            text = render_state(state, company=_company(url))
        except OSError as e:
            text = f"NexWipe Eraser - preview, no erasing\n\nWaiting for the drive scanner to start ({e.__class__.__name__})..."
        print("\033[H\033[2J" + text, flush=True)
        time.sleep(every)
