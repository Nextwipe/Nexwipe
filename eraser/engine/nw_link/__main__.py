"""python3 -m nw_link   Runs the network service and answers the erase engine on a local socket (one JSON line each way)."""
import json
import os
import socketserver
import sys
import threading

import nw_eraser

from .client import Link, load_servers
from .identity import usb_identity
from .network import Network

LIMIT = 8192


def answer(link: Link, raw: bytes) -> dict:
    try:
        q = json.loads(raw)
        cmd = q["cmd"]
    except (ValueError, KeyError, TypeError):
        return {"ok": False, "message": "bad request"}
    if cmd == "status":
        return link.status()
    if cmd == "wifi_list":
        return {"ok": True, "networks": link.net.scan()}
    if cmd == "wifi_join" and isinstance(q.get("ssid"), str) and isinstance(q.get("password", ""), str):
        return link.join(q["ssid"], q.get("password", ""))
    if cmd == "erasing" and isinstance(q.get("on"), bool) and isinstance(q.get("laptop"), (dict, type(None))):
        link.erasing(q["on"], q.get("laptop"))
        return {"ok": True}
    return {"ok": False, "message": "bad request"}


def serve(link: Link, path: str) -> socketserver.ThreadingUnixStreamServer:
    class Handler(socketserver.StreamRequestHandler):
        timeout = 5

        def handle(self):
            try:
                self.wfile.write(json.dumps(answer(link, self.rfile.readline(LIMIT))).encode() + b"\n")
            except OSError:
                pass

    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    if os.path.exists(path):
        os.remove(path)
    old = os.umask(0o177)   # only root may talk to the service
    try:
        srv = Server(path, Handler)
    finally:
        os.umask(old)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> int:
    env = os.environ.get
    run_dir = env("NW_LINK_RUN", "/run/nw-link")
    sysroot = env("NW_ROOT", "/")
    link = Link(env("NW_LINK_STATE", "/var/lib/nweraser/link"), env("NW_LINK_SETUP", "/run/nwstick"),
                load_servers(env("NW_LINK_SERVERS", "/etc/nw-eraser/servers.json")), Network(),
                lambda: usb_identity(sysroot), nw_eraser.VERSION, run_dir)
    serve(link, os.path.join(run_dir, "link.sock"))
    link.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
