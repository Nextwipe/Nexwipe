"""
SATA drive extras (read-only): hidden areas (HPA, DCO), ATA passwords and SMART health.

Every value is v(value, source) or unknown(reason) — nothing is guessed.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from .vendored import capabilities as caps


def v(value, source: str) -> dict:
    return {"value": value, "source": source}


def unknown(reason: str) -> dict:
    return {"value": None, "unknown": reason}


# ------------------------------------------------------------------ parsers
# No real drive is smaller than 1 MiB. Seen on a real laptop: through a USB bridge hdparm exits 0 yet prints
# "0/1" sectors; such sizes are unreadable, never a hidden area.
MIN_SECTORS = 2048


def parse_hdparm_n(text: str) -> Optional[dict]:
    """' max sectors   = <current>/<native>, ...' — current below native means a hidden area (HPA)."""
    m = re.search(r"max sectors\s*=\s*(\d+)/(\d+)", text or "")
    if not m:
        return None
    current, native = int(m.group(1)), int(m.group(2))
    if current < MIN_SECTORS or native < MIN_SECTORS:
        return None
    return {"current": current, "native": native, "hpa": current < native}


def parse_dco(text: str) -> Optional[dict]:
    m = re.search(r"Real max sectors:\s*(\d+)", text or "")
    return {"real_max": int(m.group(1))} if m and int(m.group(1)) >= MIN_SECTORS else None


def ata_passwords(words: list) -> Optional[dict]:
    """IDENTIFY word 128: bit 1 password set, bit 2 locked, bit 8 master password level. None if security unsupported."""
    w82, w128 = words[82], words[128]
    if w82 in (0, 0xFFFF) or not w82 & 0x0002:
        return None
    return {"user_password_set": bool(w128 & 0x0002), "locked": bool(w128 & 0x0004),
            "master_level": "maximum" if w128 & 0x0100 else "high"}


def parse_smart(js: dict) -> dict:
    out: dict = {}
    if isinstance(js.get("smart_status"), dict) and "passed" in js["smart_status"]:
        out["health_passed"] = bool(js["smart_status"]["passed"])
    attrs = {a.get("id"): (a.get("raw") or {}).get("value") for a in (js.get("ata_smart_attributes") or {}).get("table", [])}
    if attrs.get(5) is not None:
        out["remapped"] = int(attrs[5])
    if attrs.get(197) is not None:
        out["pending"] = int(attrs[197])
    temp = (js.get("temperature") or {}).get("current")
    if temp is not None:
        out["temperature_c"] = int(temp)
    nv = js.get("nvme_smart_health_information_log") or {}
    if "available_spare" in nv:
        out["available_spare_pct"] = int(nv["available_spare"])
    if "percentage_used" in nv:
        out["percent_used"] = int(nv["percentage_used"])
    return out


# ------------------------------------------------------------------ extras per drive
def smart_extras(disk: str, run) -> dict:
    raw, why = run(["smartctl", "-a", "-j", f"/dev/{disk}"])
    if why:
        return unknown(why)
    try:
        parsed = parse_smart(json.loads(raw))
    except (ValueError, TypeError, AttributeError):
        return unknown("unrecognised smartctl output")
    return v(parsed, "smartctl -a") if parsed else unknown("smartctl reported no health data")


def sata_extras(s, disk: str, run) -> dict:
    dev = f"/dev/{disk}"
    out: dict = {}

    raw, why = run(["hdparm", "-N", dev])
    n = parse_hdparm_n(raw) if not why else None
    out["hpa"] = unknown(why) if why else (v(n, "hdparm -N") if n else unknown("unrecognised hdparm output"))

    raw, why = run(["hdparm", "--dco-identify", dev])
    d = parse_dco(raw) if not why else None
    if why:
        out["dco"] = unknown(why)
    elif not d:
        out["dco"] = unknown("unrecognised hdparm output")
    else:
        if n:
            d["hidden_sectors"] = max(0, d["real_max"] - n["native"])
        out["dco"] = v(d, "hdparm --dco-identify")

    text, why = caps.find_ata_identify(s, disk)
    words = caps.parse_ata_identify_text(text) if text else None
    if words is None:
        out["passwords"] = unknown(why or "identify data malformed")
    else:
        p = ata_passwords(words)
        out["passwords"] = v(p if p else {"supported": False}, "ATA IDENTIFY (sysfs)")

    out["health"] = smart_extras(disk, run)
    return out
