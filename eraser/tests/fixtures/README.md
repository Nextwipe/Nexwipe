# Recorded tool outputs used by the tests

`recorded: no (from docs)` — written from each tool's documented output format and source code, not yet captured
from a real drive. Replace each with a real recording from a lab laptop when one is available (plan task 1.10 / part 2)
and note the drive model here.

| File | Tool | Recorded |
|---|---|---|
| real/dell-inspiron-3585/* | real Dell Inspiron 3585 readings — see its README | **yes** |
| hdparm-N-nohpa.txt, hdparm-N-hpa.txt, hdparm-N-ama.txt, hdparm-N-dcolimited.txt (DCO has lowered the native size) | `hdparm -N` (older "HPA is" and newer "accessible max address" wording) | no (from docs) |
| hdparm-dco.txt (real max 976773168) | `hdparm --dco-identify` | no (from docs) |
| smart-a-sata-ok.json, smart-a-sata-worn.json, smart-a-nvme.json | `smartctl -a -j` (smartmontools 7.4) | no (from docs) |
| nvme-id-ctrl-full.json, nvme-list-ns-{allocated,attached}.json, nvme-show-regs-bps.json | `nvme` (nvme-cli 2.x JSON) | no (from docs) |
| sedutil-query-{opal-locked,opal-mbr,enterprise,none}.txt | `sedutil-cli --query` (DTA 1.20). Opalite/Pyrite/Ruby/Block SID lines: confirm in lab | no (from docs) |
| mmc-extcsd.txt | `mmc extcsd read` (mmc-utils) | no (from docs) |
