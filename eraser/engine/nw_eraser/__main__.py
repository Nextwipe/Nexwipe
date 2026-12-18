"""python3 -m nw_eraser serve | json | text   (NW_ROOT=<fake tree> reads a test tree instead of this machine)"""
import json
import os
import sys

from . import report


def _lab_jobs():
    """Erase jobs only on a lab stick: the nw_erase package is copied onto lab images only (build.sh)."""
    try:
        from nw_erase import jobs
    except ImportError:
        return None
    from . import allowlist, ata

    def temperature(name):
        return ((ata.smart_extras(name, allowlist.run) or {}).get("value") or {}).get("temperature_c")

    from nw_erase import unlock
    from .vendored import discovery
    sleep_wake = unlock.SleepWake()  # one sleep-wake per start-up, shared by all drives

    def unlocker(name, transport, log, may_sleep=True):
        s = discovery.Sys("/", lambda argv: allowlist.run(argv)[0])
        skip = lambda: ["Sleep-wake skipped because another drive is being erased; erase this drive on its own "  # noqa: E731
                        "to remove its freeze lock."]
        return unlock.unlock(name, transport, s, sleep_wake=sleep_wake if may_sleep else skip, log=log)

    # Built-in list, plus the file the owner edits on the stick's visible NEXWIPE section (serials never go to git).
    lists = (os.environ.get("NW_LAB_LIST", "/etc/nw-eraser/lab-serials.txt"),
             os.environ.get("NW_STICK_LAB_LIST", "/run/nwstick/nexwipe-lab-serials.txt"))
    lab = lambda: jobs.read_lab_list(*lists)  # noqa: E731 - re-read on every request
    print(f"nw-eraser lab stick: {len(lab())} test drive(s) may be erased", file=sys.stderr, flush=True)
    state = os.environ.get("NW_STATE", "/var/lib/nweraser")
    print(f"nw-eraser lab stick: results folder {state}: {jobs.writable(state)}", file=sys.stderr, flush=True)
    return jobs.Jobs(state, lab, temperature=temperature, unlocker=unlocker, heat_limit=jobs.nvme_pause_at,
                     sleepwake=sleep_wake)


def _session(srv):
    """The erasure report for this laptop (part 5): uses the screen's latest scan, never starts a new one."""
    from .erasure_report import Session
    try:
        with open("/etc/nw-eraser/image-release") as f:
            image = f.read().strip()
    except OSError:
        image = "unknown"
    return Session(os.environ.get("NW_STATE", "/var/lib/nweraser"), scan=lambda: srv.scan.state.get("report") or {},
                   lab=True, image_release=image, visible_dir=os.environ.get("NW_REPORTS", "/run/nwstick/reports"))


def main(argv: list) -> int:
    root = os.environ.get("NW_ROOT", "/")
    detect = lambda: report.detect_all(root)  # noqa: E731
    cmd = argv[0] if argv else ""
    if cmd == "json":
        rep = detect()
        summary = " ".join(f"{d['id']}={d.get('model') or '?'}" for d in rep["drives"])
        print(f"nw-eraser drives: {len(rep['drives'])} {summary}".rstrip(), file=sys.stderr)
        print(json.dumps(rep, indent=2))
        return 0
    if cmd == "serve":
        from .server import make_server
        screen = os.environ.get("NW_SCREEN", os.path.join(os.path.dirname(__file__), "..", "..", "screen"))
        jobs = _lab_jobs()
        srv = make_server(screen, detect=detect, port=int(os.environ.get("NW_PORT", "8088")), jobs=jobs)
        if jobs:
            jobs.reporter = srv.reporter = _session(srv)
        srv.serve_forever()
        return 0
    if cmd == "text":
        from .text_view import loop
        loop(f"http://127.0.0.1:{os.environ.get('NW_PORT', '8088')}/api/drives")
        return 0
    print("usage: python3 -m nw_eraser serve|json|text", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
