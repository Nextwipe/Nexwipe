# Real readings: Dell Inspiron 3585 (2026-11-30)

Recorded with `eraser/tools/nexwipe-readings.sh` under Ubuntu 24.04 live (kernel 7.0.0-31, nvme-cli + smartmontools 7.4
from Ubuntu), Secure Boot on. **recorded: yes.** Drive serial replaced with `TESTSN00001` (same length; also inside the
binary identify). `sda` is the HP USB stick the laptop was started from, not an internal drive.

| File | Exit code | What it shows |
|---|---|---|
| nvme0n1-smart-a.json | 0 | SSD 128GB (Silicon Motion SM2263), passed, spare 92 %, used 1 %, 33 °C |
| nvme0-id-ctrl.json / .bin | 0 | oacs 7 (Format yes, namespace management no), sanicap 0 (no Sanitize), fna 1, unvmcap 0, rpmbs 0, nwpc 0 |
| nvme0-list-ns.json | 0 | namespace 1 attached |
| nvme0-list-ns-all.json | 1 | drive rejects "all allocated" listing (JSON error on stdout) |
| nvme0-show-regs.json | 1 | `get-property: Operation not permitted` — registers blocked (Secure Boot lockdown) |
| nvme0n1-id-ns.json | 0 | 250069680 sectors |
| (write-protect get-feature) | 139 | nvme-cli crashed; no output |
| sda-hdparm-N.txt | **0** | nonsense `0/1, HPA is enabled` from a USB bridge — exit code 0 despite failure |
| sda-hdparm-dco.txt | **0** | nonsense `Real max sectors: 1` |
| sda-smart-a.json | 1 | `Unknown USB bridge` |
| (sedutil-cli) | 127 | not packaged in Ubuntu |
