"""Prints the company image's server list: the app's production addresses from src/lib/app-origins.ts, nothing else."""
import json
import os
import re

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../src/lib/app-origins.ts"), encoding="utf-8") as f:
    found = re.search(r"PRODUCTION_ORIGINS\s*=\s*(\[[^\]]*\])", f.read())
servers = re.findall(r'"(https://[a-z0-9.-]+)"', found[1]) if found else []
if not servers:
    raise SystemExit("servers.py: no production address found in src/lib/app-origins.ts")
print(json.dumps({"servers": servers}))
