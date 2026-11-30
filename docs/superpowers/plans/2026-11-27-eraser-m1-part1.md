# NexWipe Eraser — M1 part 1 (boot + detect, no erasing) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
>
> **Owner rule:** one sub-step at a time. Before each task, explain to the owner in plain words *what* and *why* and wait for a yes; after it, report what was checked. Tasks are numbered 1.2, 1.3 … to match.

**Goal:** A bootable "NexWipe Eraser (preview, no erasing)" USB image whose laptop screen lists every internal drive with Blancco-style warnings, built by GitHub Actions and proven on a virtual laptop.

**Architecture:** New top-level `eraser/`. A Python package `nw_eraser` (engine) reuses a frozen, unmodified copy of the read-only station's discovery code, adds extra read-only detection through its own command allow-list, and serves a static page plus `GET /api/drives` on 127.0.0.1. Chromium in kiosk mode under the `cage` compositor shows the page full-screen; a plain-text tty1 view is the fallback. The image recipe is a copy of `agent-handoff/usb-image/` with its own packages, boot menu, marker file and safety check.

**Tech Stack:** Python 3.13 stdlib only (unittest, http.server, json, subprocess) · plain HTML/CSS/JS (no build step) · Debian 13 snapshot 20260913T000000Z, live-boot, shim/GRUB signed chain · hdparm, nvme-cli, smartmontools, mmc-utils, sedutil-cli · chromium + cage · GitHub Actions ubuntu-24.04 · QEMU + OVMF for the VM test.

**Spec:** `docs/superpowers/specs/2026-11-27-eraser-m1-part1-boot-and-detect-design.md` (rows from `docs/plans/blancco-replica/03-booting/` and `05-drive-and-hardware-detection/`, V1).

## Global Constraints

- **No erase code at all.** The engine may run only command shapes on its allow-list; every allow-listed shape is read-only. `verify-image.sh` fails the build if erase strings appear anywhere under the engine.
- The read-only station (`agent-handoff/`), the web app, the database and existing workflows are **not modified**. **No migration.**
- Every detected value records its `source`; anything unreadable is `{"value": null, "unknown": "<reason>"}` — never guessed.
- Screen wording follows `src/lib/hardware-origin.ts` spirit: never say "verified"; never present a missing feature as working ("Planned (part N)").
- Engine version `0.1.0-preview`; image name `nexwipe-eraser-preview-<version>-<variant>.img`; boot marker `/.disk/nexwipe-eraser`; FAT label `NEXWIPE`; ESP 2000 MB; sticks ≥ 4 GB.
- Engine listens on `127.0.0.1:8088` only; only `GET` is served.
- Boot menu: timeout 5 s, hidden (`timeout_style=hidden`); entries: "Start NexWipe Eraser" (default, toram) · "Start NexWipe Eraser — safe graphics" (`nomodeset`) · "Start NexWipe Eraser — show startup messages". Freeze-lock entries come in part 2.
- Low-memory warning when `MemTotal` < 3 500 000 kB (a 4 GB laptop reports ~3.8 GB after firmware reservations).
- Each command times out after 20 s; a timeout is an `unknown` with reason "timed out", never a crash.
- Fixtures are written from tool documentation/source; each is marked `# recorded: no (from docs)` until replaced by a real recording from a lab laptop.

## Review Focus

1. A tool missing, failing, timing out or printing garbage for one drive → that drive's card shows "unknown + reason"; other drives still show. (Task 1.4/1.5 tests `test_*_garbage`, `test_timeout_is_unknown`.)
2. Laptop with no internal drive, or only the boot stick → screen says "No internal drives found"; the boot stick is never listed as a drive to erase. (Task 1.6 `test_only_boot_stick`.)
3. Chromium/cage cannot start (odd graphics) → text view on tty1 still lists drives. (Task 1.8 `test_text_view`; Dell check in 1.10 with "safe graphics".)
4. Scan still running when the page loads, or a slow dying drive → page shows "Scanning…" and polls; server never blocks. (Task 1.7 `test_scanning_state`.)
5. Removable USB sticks/SD cards plugged in at start → hidden from the drive list, shown in a "Removable media hidden" notice. (Task 1.6 `test_removable_hidden`.)

## File map

```
eraser/
  AGENTS.md                         safety rules (1.2)
  engine/nw_eraser/__init__.py      VERSION (1.2)
  engine/nw_eraser/vendored/        unmodified copies: discovery.py capabilities.py safety.py __init__.py + VENDORED.sha256 (1.2)
  engine/nw_eraser/allowlist.py     read-only command allow-list + run() (1.3)
  engine/nw_eraser/ata.py           HPA, DCO, passwords, SMART health (1.4)
  engine/nw_eraser/nvme_sed.py      NVMe namespaces/RPMB/boot parts/write-protect, TCG (sedutil), eMMC (1.5)
  engine/nw_eraser/report.py        detect_all(): vendored discover + extras + machine checks + warning texts (1.6)
  engine/nw_eraser/server.py        127.0.0.1:8088 static + /api/drives (1.7)
  engine/nw_eraser/text_view.py     tty1 fallback (1.8)
  engine/nw_eraser/__main__.py      `serve` | `text` | `json` (1.7/1.8)
  screen/index.html style.css app.js  laptop page (1.8)
  tests/test_*.py, tests/fixtures/  (each task)
  image/build.sh packages.txt grub.cfg remove-destructive.txt verify-image.sh check-layout.sh rootfs/  (1.9)
  tests/vm/run-vm.sh                QEMU test (1.10)
.github/workflows/eraser-image.yml  (1.9)
```

Tests run from `eraser/`: `python3 -m unittest discover -s tests` — test files do `sys.path.insert(0, <eraser/engine>)`.

---

### Task 1.2: Folder, safety rules, frozen copy of discovery

**Files:**
- Create: `eraser/AGENTS.md`, `eraser/engine/nw_eraser/__init__.py`, `eraser/engine/nw_eraser/vendored/{__init__,discovery,capabilities,safety}.py`, `eraser/engine/nw_eraser/vendored/VENDORED.sha256`
- Test: `eraser/tests/test_vendored.py`

**Interfaces:**
- Produces: `nw_eraser.VERSION = "0.1.0-preview"`; `nw_eraser.vendored.discovery.discover(root, run) -> dict` (unchanged station API: `system`, `drives[]`, `review_flags[]`, `_boot_detection`).

- [ ] **Step 1:** Copy the three station files byte-for-byte (`cp agent-handoff/station/nd_station/{discovery,capabilities,safety}.py eraser/engine/nw_eraser/vendored/`), empty `__init__.py`, and `sha256sum` them into `VENDORED.sha256` with a header line naming the source commit (`git rev-parse HEAD`).
- [ ] **Step 2:** `eraser/AGENTS.md`: the nine rules from `docs/plans/blancco-replica/before-we-start/safety-rules.md`, plus: "part 1 contains no erase code; `vendored/` is frozen — never edit it; re-copy and update VENDORED.sha256 deliberately."
- [ ] **Step 3: Write tests** `test_vendored_files_unchanged` (each file's sha256 equals its VENDORED.sha256 line) and `test_vendored_discover_runs_on_empty_tree` (`discover(tmpdir, run=lambda a: "")` returns dict with `drives == []` and a `no_internal_drives` flag).
- [ ] **Step 4:** Run → PASS. **Step 5:** Commit `eraser: folder, safety rules, frozen copy of station discovery`.

### Task 1.3: Read-only command allow-list

**Files:** Create `eraser/engine/nw_eraser/allowlist.py`; Test `eraser/tests/test_allowlist.py`

**Interfaces:**
- Produces: `class Refused(RuntimeError)`; `check(argv: list[str]) -> None` (raises Refused); `run(argv: list[str], timeout: int = 20) -> tuple[str, str | None]` returning `(stdout, None)` or `("", reason)` with reason ∈ `"tool not on this stick"`, `"timed out"`, `"exit <n>: <first stderr line>"`.

Allowed shapes (full-match on the joined argv; `DEV = /dev/(sd[a-z]{1,2}|nvme\d+n\d+|mmcblk\d+)`, `CTRL = /dev/nvme\d+`):

| tool | args |
|---|---|
| smartctl | `-i -j DEV` · `-a -j DEV` |
| hdparm | `-I DEV` · `-N DEV` · `--dco-identify DEV` |
| nvme | `id-ctrl CTRL -o json` · `list-ns CTRL -o json` · `list-ns CTRL -a -o json` · `id-ns DEV -o json` · `show-regs CTRL -o json` · `get-feature DEV -f 0x84 -o json` |
| sedutil-cli | `--query DEV` |
| mmc | `extcsd read /dev/mmcblk\d+` |
| dmidecode | `-t 17` |

- [ ] **Step 1: Write tests:** `test_each_allowed_shape_passes` (one sample per row); `test_refuses_erase_forms` — every one of these raises Refused: `hdparm --security-erase x /dev/sda`, `hdparm --security-erase-enhanced x /dev/sda`, `hdparm --sanitize-crypto-scramble /dev/sda`, `hdparm -N p1000 /dev/sda`, `hdparm --dco-restore /dev/sda`, `hdparm --dco-freeze /dev/sda`, `hdparm --security-set-pass x /dev/sda`, `hdparm -I /dev/sda --yes-i-know-what-i-am-doing`, `nvme format /dev/nvme0n1`, `nvme sanitize /dev/nvme0`, `nvme create-ns /dev/nvme0`, `nvme delete-ns /dev/nvme0`, `nvme attach-ns /dev/nvme0`, `nvme set-feature /dev/nvme0 -f 0x84`, `sedutil-cli --revertTPer x /dev/sda`, `sedutil-cli --PSIDrevert x /dev/sda`, `smartctl -t long /dev/sda`, `smartctl -s on /dev/sda`, `dd if=/dev/zero of=/dev/sda`, `sh -c "hdparm -I /dev/sda"`, `hdparm -I /dev/sda; rm`, `[]`; `test_missing_tool_reason` (monkeypatch `shutil.which` → None); `test_timeout_is_unknown` (monkeypatch `subprocess.run` raising TimeoutExpired → `("", "timed out")`).
- [ ] **Step 2:** Run → FAIL (no module). **Step 3:** Implement as a table of `(tool, re.compile(...))` like `nd_station/safety.py`; `subprocess.run(argv, capture_output=True, text=True, timeout=timeout)`, never `shell=True`. **Step 4:** PASS. **Step 5:** Commit `eraser: read-only command allow-list`.

### Task 1.4: SATA extras — hidden areas, passwords, health

**Files:** Create `eraser/engine/nw_eraser/ata.py`; fixtures `eraser/tests/fixtures/hdparm-N-{nohpa,hpa}.txt`, `hdparm-dco-{same,hidden}.txt`, `smart-a-{sata-ok,sata-worn,nvme}.json`; Test `eraser/tests/test_ata.py`

**Interfaces:**
- Consumes: `allowlist.run`; vendored `capabilities.find_ata_identify`, `parse_ata_identify_text`.
- Produces (each value is `{"value": X, "source": "<cmd>"}` or `{"value": None, "unknown": reason}` — helper `v(value, source)` / `unknown(reason)` defined here and imported by later tasks):
  - `parse_hdparm_n(text) -> {"current": int, "native": int, "hpa": bool} | None`
  - `parse_dco(text) -> {"real_max": int} | None`
  - `parse_smart(js: dict) -> {"health_passed", "remapped", "pending", "temperature_c", "available_spare_pct", "percent_used"}` (missing keys → absent)
  - `ata_passwords(words: list[int]) -> {"user_password_set": bool, "master_level": "high"|"maximum"}` (word 128 bit 1; bit 8 → maximum)
  - `sata_extras(s, disk: str, run) -> dict` with keys `hpa`, `dco`, `passwords`, `health`.
  - `smart_extras(disk, run) -> dict` (used for SATA and NVMe).

- [ ] **Step 1: Write tests:** `test_hpa_detected` (`max sectors   = 976771055/976773168, HPA is enabled` → current 976771055, native 976773168, hpa True); `test_no_hpa`; `test_dco_hides_space` (DCO real max 976773168 > native 976771055 → `dco.value.hidden_sectors == 2113`); `test_password_locked` (words with 128 = 0x0007 → user_password_set True); `test_master_maximum` (bit 8); `test_smart_worn` (attr 5 raw 12, 197 raw 3, temp 41, `smart_status.passed` false); `test_nvme_smart` (spare 100, percent_used 7, no remapped key); `test_hdparm_garbage` (`"bad output"` → `unknown("unrecognised hdparm output")`); `test_tool_missing` (run returns `("", "tool not on this stick")` → every key unknown with that reason).
- [ ] **Step 2:** FAIL. **Step 3:** Implement with regexes; SMART attrs from `ata_smart_attributes.table[].id/raw.value`, NVMe from `nvme_smart_health_information_log`. **Step 4:** PASS. **Step 5:** Commit `eraser: SATA hidden areas, passwords, health`.

### Task 1.5: NVMe, self-encrypting drives, eMMC

**Files:** Create `eraser/engine/nw_eraser/nvme_sed.py`; fixtures `nvme-id-ctrl-{basic,full}.json`, `nvme-list-ns-{attached,allocated}.json`, `nvme-show-regs.json`, `nvme-wp.json`, `sedutil-query-{none,opal-locked,opal-mbr,enterprise}.txt`, `mmc-extcsd.txt`; Test `eraser/tests/test_nvme_sed.py`

**Interfaces:**
- Consumes: `allowlist.run`, `ata.v/unknown`.
- Produces:
  - `parse_id_ctrl(js) -> {"unallocated_bytes": int, "rpmb_units": int, "namespace_count": int, "write_protect_supported": bool}` (`unvmcap`, `rpmbs & 0x7`, `nn`, `nwpc & 1`)
  - `parse_regs(js) -> {"boot_partitions": bool}` (CAP bit 45, BPS) — on failure the drive gets `unknown("boot partition presence unknown — may hold system data")`
  - `namespaces(ctrl, block_devs: list[str], run) -> {"attached": [int], "allocated": [int], "detached": [int], "attached_without_block_device": [int]}`
  - `parse_sedutil(text) -> {"tcg": "none"|"opal1"|"opal2"|"enterprise"|"opalite"|"pyrite"|"ruby", "locking_enabled", "locked", "mbr_shadow", "block_sid"}` (unknown feature names stay absent; Opalite/Pyrite/Ruby/Block SID lines marked "confirm in lab")
  - `nvme_extras(disk, run) -> dict`, `sed_extras(disk, run) -> dict`, `emmc_extras(disk, run) -> dict` (`{"rpmb_bytes": int}` from `RPMB_SIZE_MULT` × 128 KiB)

- [ ] **Step 1: Write tests:** `test_unallocated_space` (unvmcap 256060514304 → value); `test_rpmb_and_wp`; `test_detached_namespace` (allocated [1,2], attached [1] → detached [2]); `test_namespace_without_block_device` (attached [1,2], block devs [nvme0n1] → [2]); `test_boot_partitions_unknown_when_regs_fail`; `test_opal_locked` (`Locked = Y`, `LockingEnabled = Y`); `test_opal_mbr` (`MBREnabled = Y`, `MBRDone = N` → mbr_shadow True); `test_no_tcg` (`... is NOT OPAL 2.0 or ENTERPRISE` → tcg "none"); `test_emmc_rpmb` (`RPMB Size [RPMB_SIZE_MULT]: 0x20` → 4194304); `test_nvme_garbage`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS. **Step 5:** Commit `eraser: NVMe areas, self-encrypting drive state, eMMC`.

### Task 1.6: Full report + warnings in plain words

**Files:** Create `eraser/engine/nw_eraser/report.py`, `eraser/engine/nw_eraser/hybrid-models.txt` (one model regex per line, seeded with Seagate `ST\d+LX\d+`, `ST\d+DX\d+`, WD `WD\d+.*SSHD`); Test `eraser/tests/test_report.py` (builds fake sysfs trees with the `w/link/disk` helpers copied from `agent-handoff/station/tests/test_discovery.py`)

**Interfaces:**
- Consumes: vendored `discovery.discover`, `discovery.Sys`, `ata.*`, `nvme_sed.*`, `allowlist.run`.
- Produces: `detect_all(root: str = "/", run=allowlist.run) -> dict`:
  ```
  {"version", "scanned_at", "machine": {...vendored system, "memory_kb", "tpm": v(...), "battery": v(...), "bios_password": unknown("not readable in a standard way — check in BIOS setup")},
   "machine_warnings": [Warning], "drives": [Drive], "hidden_removable": [{"model","size_bytes"}]}
  Drive = vendored drive dict + {"id": "d1".., "kind": "NVMe SSD"|"SATA SSD"|"SATA HDD"|"eMMC"|"Other",
          "hpa","dco","passwords","health","nvme","tcg","emmc" (present when relevant), "warnings": [Warning]}
  Warning = {"code": str, "level": "info"|"warn"|"block", "text": str}
  ```
  `WARNINGS: dict[str, tuple[level, text]]` holds every plain-language text, e.g. `ata_frozen` → ("warn", "Freeze lock is on: the laptop locked this drive's built-in erase commands at start-up. Unlocking comes in part 2."), `hpa` → ("warn", "Hidden area (HPA): part of this drive is hidden from normal use."), `dco`, `password_locked` ("block"), `tcg_locked` ("block"), `mbr_shadow`, `block_sid`, `nvme_unallocated`, `nvme_detached_ns`, `nvme_boot_partitions`/`_unknown`, `nvme_rpmb`, `nvme_write_protect`, `emmc` , `hybrid`, `health_failed`, `remapped_sectors`, `pending_sectors`, `unknown_value` ("Could not read <x>: <reason>"); machine: `low_memory`, `rst_raid_on` (vendored `raid_or_vmd_controller` flag → "Storage is set to RAID/Intel RST. Switch it to AHCI in BIOS setup so drives can be erased."), `no_internal_drives`, `removable_hidden`, `boot_medium_not_identified`, `virtual_machine` (info).
  - Drives with `is_boot_medium` or `removable` never appear in `drives`; removable ones go to `hidden_removable`.

- [ ] **Step 1: Write tests:** `test_nvme_and_sata_cards` (tree with nvme0n1 + sda + boot USB; fake `run` returning fixtures by argv → 2 drives, kinds right, sda has `hpa` warning); `test_only_boot_stick` (→ drives [], machine warning `no_internal_drives`); `test_removable_hidden`; `test_rst_warning`; `test_low_memory` (`MemTotal: 3800000 kB` → none; `3400000` → `low_memory`); `test_every_warning_code_has_text` (every code emitted in all tests ∈ WARNINGS); `test_unknown_has_reason` (walk the result: every dict with `value is None` has non-empty `unknown`); `test_hybrid_model` (model `ST1000LX015` → `hybrid`).
- [ ] **Step 2:** FAIL. **Step 3:** Implement; per-drive extras wrapped so one exception becomes `unknown_value` for that drive only. **Step 4:** PASS. **Step 5:** Commit `eraser: full detection report with plain-language warnings`.

### Task 1.7: Local web server

**Files:** Create `eraser/engine/nw_eraser/server.py`, `eraser/engine/nw_eraser/__main__.py`; Test `eraser/tests/test_server.py`

**Interfaces:**
- Consumes: `report.detect_all`.
- Produces: `make_server(screen_dir: str, detect=report.detect_all, port: int = 8088) -> ThreadingHTTPServer` bound to `127.0.0.1`. Scan runs in a background thread at start. `GET /api/drives` → `{"state": "scanning"}` or `{"state": "ready", "report": {...}}` or `{"state": "error", "reason": str}`; `GET /api/drives?rescan=1` starts a new scan if none running. Other paths serve files from `screen_dir` (no `..`, 404 otherwise). Non-GET → 405. `python3 -m nw_eraser serve|json` (`json` prints `detect_all()` once and logs one line `nw-eraser drives: <count> <ids+models>` to stderr — used by the VM test).

- [ ] **Step 1: Write tests** (server on port 0 in a thread, `urllib.request`): `test_scanning_state` (detect blocks on an Event → first GET says scanning; set Event → ready); `test_serves_index`; `test_path_traversal_404` (`/../AGENTS.md`); `test_post_405`; `test_detect_error` (detect raises → state error with reason); `test_binds_loopback` (`server.server_address[0] == "127.0.0.1"`).
- [ ] **Step 2–4:** FAIL → implement with `http.server` stdlib → PASS. **Step 5:** Commit `eraser: local web server for the laptop screen`.

### Task 1.8: Laptop screen + text fallback

**Files:** Create `eraser/screen/index.html`, `style.css`, `app.js`, `eraser/engine/nw_eraser/text_view.py`; Test `eraser/tests/test_text_view.py`

**Interfaces:**
- Consumes: `/api/drives` (1.7); report shape (1.6).
- Produces: `text_view.render(report: dict, width: int = 80) -> str`; `python3 -m nw_eraser text` prints it to tty1 and re-renders every 10 s.

Screen (fits 1024×768, NexWipe colours from `src/styles.css` tokens copied as CSS variables): header "NexWipe Eraser — preview, no erasing" + version; banner "This stick cannot erase. It only shows what it finds."; machine warnings strip; one card per drive: kind, model, size (decimal GB), serial, health, then warning chips — icon + **text label** (never colour alone), full sentence in a tooltip and also on keyboard focus; "unknown" values in grey with reason; footer "Removable media hidden: …"; "Scanning…" state polls every 2 s; empty state "No internal drives found". Erase/Locate/Hex buttons are **not** drawn.

- [ ] **Step 1: Write tests:** `test_text_view` (report with 2 drives + warnings → contains both models, each warning text, "no erasing"); `test_text_view_empty` ("No internal drives found").
- [ ] **Step 2–4:** FAIL → implement `render` → PASS. Then the page: check by running `python3 -m nw_eraser serve` against a fixture root (`ND_ROOT=<fake tree>` env read by `__main__`) and opening http://127.0.0.1:8088 in a browser; screenshot for the owner.
- [ ] **Step 5:** Commit `eraser: laptop screen and text fallback`.

### Task 1.9: Image recipe + GitHub build

**Files:** Create `eraser/image/{build.sh,packages.txt,grub.cfg,remove-destructive.txt,verify-image.sh,check-layout.sh,README.md}`, `eraser/image/rootfs/etc/systemd/system/{nw-engine.service,nw-screen.service,nw-text.service}`, `eraser/image/rootfs/etc/systemd/logind.conf.d/nexwipe.conf` (copy: lid ignored), `.github/workflows/eraser-image.yml`; Test `eraser/tests/test_image_files.py`

**Interfaces:**
- Consumes: `eraser/engine/nw_eraser` (copied to `/opt/nw-eraser`), `eraser/screen` (to `/opt/nw-eraser/screen`).
- Produces: `build/nexwipe-eraser-preview-0.1.0-preview-<variant>.img` (+ `.sha256`, `installed-packages.txt`); variant `vm-test` adds `console=ttyS0 systemd.journald.forward_to_console=1` to the default entry.

Notes for the implementer:
- `build.sh` = copy of `agent-handoff/usb-image/build.sh` with: `ENGINE_SRC=eraser/engine`, ESP_MB 2000, marker `.disk/nexwipe-eraser`, `.disk/info` "NexWipe Eraser preview (no erasing)", partition 2 named `NW-ERASER`, services `nw-engine nw-screen`, user `nwscreen` (no password, no shell) for the screen, no NetworkManager (offline in part 1).
- `packages.txt`: station list minus network/audio/webcam packages, plus `hdparm nvme-cli mmc-utils chromium cage seatd fonts-dejavu-core`. Pin each to the exact version in the 20260913 snapshot (look up with `apt-cache policy` in the debootstrapped chroot on the first CI run, then pin). `sedutil-cli`: if the snapshot has a `sedutil` package, pin it; otherwise build DTA sedutil tag `1.20.0` from source in `build.sh` with its sha256 pinned. Record which in README.
- `remove-destructive.txt`: station list **minus** `/usr/sbin/hdparm` and `/usr/sbin/nvme`.
- `verify-image.sh <rootfs>`: fails if any of `blkdiscard blkzone fstrim wipefs mkfs* mke2fs mkswap fdisk sfdisk cfdisk sgdisk parted debugfs badblocks dd shred cryptsetup sg_sanitize sg_format sg_raw sg_write_same` exist; fails if `grep -rEn -- '--security-erase|--sanitize-|--dco-restore|--dco-freeze|--security-set-pass|--yes-i-know|"format"|"sanitize"|create-ns|delete-ns|attach-ns|detach-ns|set-feature|revertTPer|PSIDrevert|O_WRONLY|O_RDWR|O_DIRECT|BLKDISCARD|BLKSECDISCARD|shell=True'` matches anything under `$ROOT/opt/nw-eraser`.
- `nw-engine.service`: root, `python3 -m nw_eraser serve`, hardening as `nd-console.service` (no `ReadWritePaths` needed). `nw-screen.service`: `User=nwscreen`, `PAMName=login`, `TTYPath=/dev/tty1`, `ExecStart=/usr/bin/cage -- /usr/bin/chromium --kiosk --incognito --no-first-run --noerrdialogs --disable-translate http://127.0.0.1:8088/`, `OnFailure=nw-text.service`, `StartLimitBurst=3`. `nw-text.service`: `python3 -m nw_eraser text` on tty1.
- `grub.cfg`: per Global Constraints; `search --no-floppy --set=root --file /.disk/nexwipe-eraser`.
- Workflow: triggers `workflow_dispatch` + push on `eraser/**` and the workflow file; steps: engine unit tests → install build tools → `sudo ./eraser/image/build.sh` → `check-layout.sh` → xz + sha256 → upload artifact `nexwipe-eraser-preview-<sha>` (30 days). **No upload to the app.**

- [ ] **Step 1: Write tests** (run locally on the Mac): `test_verify_catches_erase_string` (temp rootfs with `opt/nw-eraser/x.py` containing `"--security-erase"` → `verify-image.sh` exits 1); `test_verify_passes_real_engine` (copy `eraser/engine` into temp rootfs → exit 0); `test_grub_entries` (three menuentries, `timeout=5`, `timeout_style=hidden`, marker search, default has `toram`, safe-graphics has `nomodeset`); `test_hdparm_nvme_kept` (neither in remove-destructive.txt).
- [ ] **Step 2–4:** FAIL → write files → PASS.
- [ ] **Step 5:** Commit `eraser: image recipe and GitHub build`. **Ask the owner before pushing** the branch so GitHub builds it; then watch the run and download the image (parallel ranged curl if slow).

### Task 1.10: Real test laptop (Dell Inspiron 3585)

> Owner decision 2026-11-30: no virtual laptops on the owner's Mac; all start-up tests run on the Dell bought for testing.
> The byte-for-byte "disks unchanged" check (needs virtual disks) is dropped; protection rests on the allow-list,
> verify-image.sh and the absence of erase code.

**Files:** evidence in `eraser/tests/lab/<date>-dell-inspiron-3585.md` (owner's photos described, not stored if they show personal data)

- [ ] **Step 1:** Owner downloads the production `.img.xz` from the green CI run and writes it to the spare HP stick with Etcher.
- [ ] **Step 2:** Owner starts the Dell from it (F12 → USB1 HP). Expected: no menu shown (hidden, 5 s), then the NexWipe screen
  full-screen; one card "SSD 128GB · NVMe SSD", health passed; the HP stick not listed; banner "This stick cannot erase".
- [ ] **Step 3:** If the screen stays black: restart, press an arrow key, choose "safe graphics"; then "show startup messages"; photo of the last lines.
- [ ] **Step 4:** Record the result (what showed, how long, any warnings) in the evidence file; fix and rebuild for any problem.
- [ ] **Step 5:** Commit evidence `eraser: real Dell Inspiron 3585 start-up test`.

### Task 1.11: Status line + handover

**Files:** Modify `docs/STATUS.md`, `docs/plans/blancco-replica/before-we-start/build-order.md` ("Where we are")

- [ ] **Step 1:** Add STATUS line exactly: "NexWipe Eraser preview (detection only, no erasing): tested on one Dell Inspiron 3585 only". Do **not** add it to the dashboard "What you can use today" panel (not available to companies).
- [ ] **Step 2:** build-order.md: part 1 done (VM), next = part 2; list lab checks still open (sedutil Pyrite/Ruby/Block SID codes, NVMe boot partitions, write protection, real-laptop Chromium graphics).
- [ ] **Step 3:** Commit; ask owner before pushing. Handover: **no migration** in this update; nothing to apply in Lovable.

---

**Not in part 1 (later parts / Milestone 2):** erasing, unlocking, freeze-lock boot entries, bay IDs, grid view, search, locate LED, hex viewer, reports, network, Prepare stick section, Stick Creator, RAID metadata (`mdadm`), Thunderbolt icons, USB device list in report.
