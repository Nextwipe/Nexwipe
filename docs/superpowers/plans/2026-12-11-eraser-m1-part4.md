# Eraser M1 part 4 — the drive's own erase commands: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Owner rule:** one numbered sub-step at a time (4.2, 4.3 …). Before each, ask the owner (why + how it helps), wait for yes, do it, verify, report, then ask about the next.

**Goal:** Lab stick can run drives' built-in erase commands (NVMe Format/Sanitize, ATA Secure Erase/Sanitize) inside the NIST/IEEE Purge family and the NexWipe SSD method, verified and reported with the level actually reached.

**Architecture:** Read-only support check in `nw_eraser` (both images). Erase commands, chains, markers and levels in `nw_erase` (lab image only), each command shape-checked against its own allow-list and logged. Jobs run a method as a list of steps, reusing `wipe.py` for overwrite and reads.

**Tech Stack:** Python 3 stdlib only; hdparm, nvme-cli (already on the stick); `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-11-eraser-m1-part4-firmware-erase-design.md`

## Global Constraints
- Tests: `cd eraser && python3 -m unittest discover -s tests` must pass after every task (151+ today).
- No new dependencies; stdlib only.
- `engine/nw_eraser/` must never contain the strings `image/verify-image.sh` forbids (`--security-(erase|set-pass|disable|unlock)`, `--sanitize-`, `"format"`, `"sanitize"`, `set-feature`, `revertTPer`, `O_WRONLY`, `O_RDWR` …). Erase command strings live only in `engine/nw_erase/`. Detection keys therefore use names like `nf_ude`, `san_be`.
- Every erase/firmware command: an exact-shape regex allow-list, bound to the job's device, logged as `{"step": <name>, "command": <argv str>, "start", "end", "exit", "error"}`.
- Messages on screen and in results: plain language (owner is not technical). Failure texts exactly: "Drive's secure erase failed", "Drive's enhanced secure erase failed", "Drive's sanitize block erase failed", "Drive's sanitize overwrite failed", "Drive's cryptographic erase failed", "Drive's NVMe format failed".
- Temporary ATA password: `NexWipe`. NVMe Format time limit: 3600 s (knob). Sanitize/ATA limit: drive estimate × 2 + 600 s; no estimate → 3600 s NVMe, 12 h ATA (knobs).
- Purge-family verification minimum 10% (user value raised to 10, never lowered).
- TCG CE is always "not supported" in this part. eMMC out of scope.
- Every eraser change: one plain-language line in `eraser/CHANGELOG.md` in the same commit. Never commit a real drive serial (repo is public).
- Commit on `eraser-m1-boot-detect` only; no push without the owner's OK. No migration.

## Review Focus
1. NVMe controller with more than one namespace, or Format that hits all namespaces (FNA bit 0) while another namespace is not the job's drive → refuse before any command (test in Task 2).
2. Sanitize log with no estimate (`0xFFFFFFFF`/missing) or stuck "in progress" → default limit, then fail with plain reason (Task 2).
3. ATA Secure Erase succeeds but security stays enabled, and `--security-disable` also fails → Not erased + "Drive is locked with password NexWipe" (Task 3).
4. Laptop on battery → firmware methods refused; desktop with no power-supply info → allowed (Task 6).
5. Drive missing, renamed or a different size after the firmware step → Not erased (R8) (Task 4).

---

### Task 1 (step 4.2): Support check, read-only, shown on the drive card

**Files:**
- Modify: `eraser/engine/nw_eraser/nvme_sed.py` (new `parse_fw_support_nvme`, called from `nvme_extras`, new key `firmware_support`)
- Modify: `eraser/engine/nw_eraser/ata.py` (new `parse_fw_support_ata`, set in `sata_extras` from the IDENTIFY words it already reads)
- Modify: `eraser/engine/nw_eraser/report.py:242` (add `"firmware_support"` to the NVMe keys tuple; SATA gets it from `sata_extras` keys)
- Modify: `eraser/screen/app.js`, `eraser/engine/nw_eraser/text_view.py` (one line per drive)
- Test: `eraser/tests/test_nvme_sed.py`, `eraser/tests/test_ata.py`, `eraser/tests/test_report.py`

**Interfaces:**
- Produces: `drive["firmware_support"]` = `v({...}, source)` or `unknown(reason)`; value dict keys:
  `nf_ude, nf_ce, san_be, san_ce, san_ow, se, ese, tcg_ce` (bools; `tcg_ce` always False),
  NVMe extra `format_all_namespaces` (bool); ATA extras `security_enabled, locked, frozen` (bools),
  `se_minutes, ese_minutes` (int or None).
- NVMe bits (from `nvme id-ctrl -o json`): `nf_ude` = OACS bit 1; `nf_ce` = OACS bit 1 and FNA bit 2; `format_all_namespaces` = FNA bit 0; `san_ce` = SANICAP bit 0, `san_be` bit 1, `san_ow` bit 2.
- ATA words: security supported = word 82 bit 1; word 128 bit 1 enabled, bit 2 locked, bit 3 frozen, bit 5 enhanced supported; `se` = supported and not locked; `ese` = `se` and bit 5; minutes from words 89/90 (bit 15 set → bits 14:0 × 2, else bits 7:0 × 2; 0 → None); sanitize: word 59 bit 12 supported, bit 13 crypto (`san_ce`), bit 14 overwrite (`san_ow`), bit 15 block erase (`san_be`), each only if bit 12.

- [ ] **Step 1: Write failing tests**
  - `test_dell_nvme_support`: real fixture `tests/fixtures/real/dell-inspiron-3585/nvme0-id-ctrl.json` → `nf_ude True, nf_ce False, san_be/san_ce/san_ow False, format_all_namespaces True, tcg_ce False`.
  - `test_nvme_full_support`: `tests/fixtures/nvme-id-ctrl-full.json` with oacs=0x2, fna=0x4, sanicap=0x7 → all NVMe commands True.
  - `test_ata_support_words`: synthetic words (82=0x0002, 128=0x0021, 89=0x8010, 90=0, 59=0xF000) → `se True, ese True, se_minutes 32, ese_minutes None, san_be/ce/ow True, frozen False`.
  - `test_ata_frozen_and_locked`: 128 bit 2 set → `se False`; bit 3 set → `frozen True`.
  - `test_ata_no_security`: word 82 = 0 → all False.
  - `test_report_has_firmware_support`: fake laptop scan → each sata/nvme drive has `firmware_support`.
  - `test_image_strings` (existing `test_image_files.py` scan of `nw_eraser/`) still passes.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_nvme_sed tests.test_ata tests.test_report -v` → FAIL (no function).
- [ ] **Step 3:** Implement `parse_fw_support_nvme(js: dict) -> Optional[dict]` and `parse_fw_support_ata(words: list) -> dict`; wire into `nvme_extras`/`sata_extras`; screen line "Drive's own erase commands: NVMe Format (user data)" / "none found" / "unknown: <reason>" (plain names table in app.js and text_view.py).
- [ ] **Step 4:** Full test run → PASS.
- [ ] **Step 5:** CHANGELOG line ("The eraser now shows which built-in erase commands each drive has."), commit `eraser part 4.2: show each drive's built-in erase commands (read-only)`.

### Task 2 (step 4.3): NVMe commands

**Files:**
- Create: `eraser/engine/nw_erase/firmware.py`
- Test: `eraser/tests/test_firmware.py`

**Interfaces:**
- Produces:
  - `class FirmwareFailed(Exception)` (message = plain failure text + short reason).
  - `class Refused(Exception)`.
  - `SHAPES: list[re.Pattern]` and `run(argv: list, timeout: int) -> tuple[str, str|None, int]` (stdout, reason, exit code); raises `Refused` for any other shape.
  - NVMe shapes: `nvme format /dev/nvme\d+n\d+ --ses=[12] --force --timeout=\d+`, `nvme sanitize /dev/nvme\d+ --sanact=[234]( --ovrpat=0)?`, `nvme sanitize-log /dev/nvme\d+ -o json`, `nvme list-ns /dev/nvme\d+ -o json`.
  - `COMMANDS: dict[str, dict]` key → `{"name", "failure", "interface"}` for `nf_ude, nf_ce, san_be, san_ce, san_ow, se, ese, tcg_ce`.
  - `nvme_controller_ok(ns: str, allowed: set[str], run) -> str|None` (None = ok, else plain refusal) — every attached namespace of the controller must be in `allowed`.
  - `run_nvme(key: str, ns: str, run, log: list, clock=time.monotonic, sleep=time.sleep, poll=5) -> None` — raises `FirmwareFailed`.
- Sanitize: start, then poll `sanitize-log`; JSON field `sstat` bits 2:0 → 2 in progress, 1 or 4 success, 3 failed; progress `sprog/65536`; estimate by action `etce` / `etbe` / `eto` seconds (`0xFFFFFFFF` or missing = none). Field names must be checked against nvme-cli JSON output in a CI container (`nvme sanitize-log --help` is not enough: record a fixture from the docs and mark it `recorded: no` in `tests/fixtures/README.md`).

- [ ] **Step 1: failing tests** with a fake `run` recording argv:
  - `test_format_ude_argv`: `run_nvme("nf_ude","nvme0n1",…)` sends exactly `nvme format /dev/nvme0n1 --ses=1 --force --timeout=3600000`, logs one entry.
  - `test_format_failure_message`: fake exit 1 → `FirmwareFailed` with "Drive's NVMe format failed".
  - `test_sanitize_polls_until_success`: logs in-progress ×2 then success → returns; 3 polls.
  - `test_sanitize_failed_state`: `sstat`=3 → "Drive's sanitize block erase failed".
  - `test_sanitize_timeout_default`: estimate `0xFFFFFFFF`, fake clock jumps past 3600 s while in progress → `FirmwareFailed` mentioning "did not finish in time".
  - `test_controller_other_namespace_refused`: list-ns `[1,2]`, allowed `{"nvme0n1"}` → refusal string.
  - `test_shape_refused`: `run(["nvme","format","/dev/sda"])` → `Refused`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS.
- [ ] **Step 5:** CHANGELOG ("Lab stick: built-in NVMe erase commands added (not yet usable from the screen)."), commit `eraser part 4.3: NVMe format and sanitize commands`.

### Task 3 (step 4.4): SATA commands

**Files:** Modify `eraser/engine/nw_erase/firmware.py`; test `eraser/tests/test_firmware.py`.

**Interfaces:**
- Consumes: `run`, `FirmwareFailed`, `COMMANDS` (Task 2); `unlock.SleepWake` (existing).
- Produces: `run_ata(key: str, dev: str, run, log: list, support: dict, sleepwake=None, clock=…, sleep=…, poll=5) -> None`; `PASSWORD = "NexWipe"`; `ata_security_state(text: str) -> dict` parsing `hdparm -I` Security block → `{"enabled", "locked", "frozen"}`.
- ATA shapes: `hdparm -I /dev/sd[a-z]{1,2}`; `hdparm --user-master u --security-set-pass NexWipe DEV`; `hdparm --user-master u --security-erase(-enhanced)? NexWipe DEV`; `hdparm --user-master u --security-disable NexWipe DEV`; `hdparm --user-master u --security-unlock NexWipe DEV`; `hdparm --yes-i-know-what-i-am-doing --sanitize-(block-erase|crypto-scramble) DEV`; `hdparm --yes-i-know-what-i-am-doing --sanitize-overwrite hex:00000000 DEV`; `hdparm --sanitize-status DEV`.
- Order: if `frozen` → `sleepwake()` once, re-read `hdparm -I`; still frozen → `FirmwareFailed("Drive stays locked against erase commands (frozen) …")`. SE/ESE: set-pass → erase (timeout from minutes) → `hdparm -I` → if enabled: disable once → still enabled → `FirmwareFailed("… Drive is locked with password NexWipe")`. Sanitize: start → poll `--sanitize-status` (text: "In Process" → continue, "Completed Without Error" → ok, "Completed With Error"/"failed" → fail; synthetic fixtures marked `recorded: no`).

- [ ] **Step 1: failing tests**:
  - `test_se_sequence`: argv order set-pass → security-erase → `-I`; success when `-I` shows "not enabled".
  - `test_ese_uses_enhanced`.
  - `test_password_left_then_disabled`: `-I` shows enabled → disable sent → second `-I` not enabled → success, log has disable.
  - `test_password_stuck`: disable fails → `FirmwareFailed` containing "password NexWipe".
  - `test_frozen_sleepwake_once`: frozen then not frozen → one sleepwake call; frozen both times → fails, no erase argv sent.
  - `test_sanitize_block_erase_polls`.
- [ ] **Steps 2–4:** fail, implement, pass.
- [ ] **Step 5:** CHANGELOG ("Lab stick: built-in SATA erase commands added; not tested on a real SATA drive yet."), commit `eraser part 4.4: SATA secure erase and sanitize commands`.

### Task 4 (step 4.5): Methods, markers, levels

**Files:**
- Create: `eraser/engine/nw_erase/methods.py`
- Test: `eraser/tests/test_methods.py`

**Interfaces:**
- Consumes: `firmware.run_nvme`, `firmware.run_ata`, `firmware.COMMANDS` (Tasks 2–3); `wipe.Disk, wipe.write_pass, wipe.verify, wipe.sample_blocks, wipe._Errors, wipe.Stop`; `standards.Fixed, standards.Aperiodic, standards.BLOCK`.
- Produces:
  - `METHODS: dict[str, tuple[str, str]]` key → (name, step string). Keys: `nist_purge`, `nist_800_88`, `nist_clear`, `nist_r2_purge`, `ieee_2883_purge`, `sanitize_crypto`, `nexwipe_ssd`. Step tokens: `HIDDEN` (SATA hidden areas, mandatory), `FW` (the method's chain), `W00`, `WAP`, `FW2` (chain again if supported, else skipped), `V`.
  - `CHAINS: dict[tuple[str, str], list[str]]` (method, kind) → command keys, kind ∈ `nvme`, `sata_ssd`, `sata_hdd`; copied from the spec's table (NIST Clear: `sata_ssd` → `["se"]`, others none = overwrite only).
  - `kind_of(drive: dict) -> str|None`.
  - `pick(chain: list, support: dict) -> str|None` (first key whose support is True; `tcg_ce` never).
  - `available(method: str, drive: dict) -> str|None` (None = can run, else plain reason, e.g. "This drive has none of the built-in commands this method needs").
  - `LEVELS`, `level(method, used: list[str], kind: str, verified: bool) -> tuple[str, str|None]` → `("Purge"|"Purge (vendor-dependent)"|"Clear"|"none", note)` per the spec's table; `nf_ude` anywhere → vendor-dependent note; `se` on `sata_ssd` → Clear + "Drive supports only Secure Erase".
  - `write_markers(disk, blocks: list[int], seed: int) -> None` (Aperiodic data at those blocks) and `check_markers(disk, blocks, seed, errs) -> str` (every sector must differ from its marker and be readable; returns plain pattern description: "all 0x00", "all 0xFF", "mixed").
  - `run_method(path: str, method: str, drive: dict, verify_pct: float, fw: callable, hidden: callable|None, still_same: callable, rng=None, progress=None, inflight_path: str|None=None, allow_block_device=False) -> dict` — same result keys as `wipe.run` plus `level`, `level_note`, `firmware_commands` (keys used). `fw(key) -> None` raises `FirmwareFailed`; `hidden() -> list[str]` returns failure notes (non-empty → Not erased); `still_same() -> bool` (R8). Before each firmware step: write `inflight_path` `{"command", "started"}`; remove it when the step ends either way except on crash. Disk is closed during firmware steps and reopened after. `verify_pct` raised to at least 10. SATA results always carry the note "Newer hidden areas (AMA) and disabled storage areas were not checked".
- Marker positions = `sample_blocks(nblocks, pct, rng)`; markers are written before `FW`, checked after it; for `nexwipe_ssd` the `WAP` pass data is checked after `FW2` the same way (seed kept).

- [ ] **Step 1: failing tests** (file-backed disk, fake `fw` that zeroes or randomises the file):
  - `test_purge_dell_shape`: drive with only `nf_ude` → `run_method("nist_purge")` uses `nf_ude`, Erased, level "Purge (vendor-dependent)", note present.
  - `test_fw_returns_random_data`: fake fw writes fresh random data → Erased, pattern "mixed".
  - `test_fw_noop_leaves_markers`: fake fw does nothing → Not erased, reason mentions markers still present.
  - `test_fw_failure_not_erased`: `FirmwareFailed` → Not erased, level "none", inflight file removed.
  - `test_drive_changed_after_fw`: `still_same` False → Not erased (R8).
  - `test_no_supported_command`: `available` returns reason; `run_method` → Not erased.
  - `test_hidden_areas_mandatory_sata`: `hidden()` returns ["…failed"] → Not erased.
  - `test_verify_pct_floor`: 1 → 10 recorded in result.
  - `test_nist_800_88_overwrites_zero`: fw then 0x00 pass then verify → Erased, level from fw.
  - `test_nexwipe_ssd_second_round_skipped_if_unsupported` and `..._runs_twice`.
  - `test_sata_ssd_nist_clear_is_clear`: `se` → level "Clear" with note.
- [ ] **Steps 2–4:** fail, implement, pass.
- [ ] **Step 5:** CHANGELOG ("Lab stick: Purge methods and the NexWipe SSD method, with checks and honest levels."), commit `eraser part 4.5: firmware methods, markers and level rules`.

### Task 5 (step 4.6): Two INFO notes from the Dell

**Files:**
- Modify: `eraser/engine/nw_eraser/nvme_sed.py`, `eraser/engine/nw_eraser/allowlist.py`, `eraser/engine/nw_eraser/report.py:245`
- Test: `eraser/tests/test_nvme_sed.py`, `eraser/tests/test_allowlist.py`

**Interfaces:**
- Allow-list adds (read-only): `nvme get-log /dev/nvme\d+ --log-id=0x15 --log-len=16 -b` and `nvme security-recv /dev/nvme\d+ --secp=1 --spsp=1 --al=2048 -b` (exact flag spelling: confirm against `nvme help security-recv`/`get-log` in a Debian container before writing the regex).
- `boot_partitions_from_log(raw: bytes|None, why: str|None) -> dict`: readable log → `v({"boot_partitions": True, "size_kib": …}, "nvme get-log 0x15")`; "Invalid Log Page"/"Invalid Field" error → `v({"boot_partitions": False}, …)`; other → `unknown("Could not check for NVMe boot partitions: <reason>")`. Used only when `show-regs` fails.
- `parse_level0(raw: bytes) -> Optional[dict]`: TCG Level 0 Discovery (48-byte header, then features: code u16 BE, version, length); same output dict as `parse_sedutil` (codes `0x0203` opal2, `0x0200` opal1, `0x0100` enterprise, `0x0301` opalite, `0x0302`/`0x0303` pyrite, `0x0304` ruby; `0x0002` locking: bit 1 enabled, bit 2 locked, bit 5 MBR done/enabled per spec; `0x0402` block SID). No features → `{"tcg": "none"}`.
- `sed_extras` on NVMe uses `security-recv` first; SATA keeps `sedutil-cli`. sedutil exit 136 → `unknown("The self-encryption check program crashed on this drive")`.
- `run` must return bytes for `-b` commands: add `binary: bool` to `allowlist.run`.

- [ ] **Step 1: failing tests**: `test_level0_opal2_unlocked` (hand-built bytes), `test_level0_empty_is_none`, `test_boot_log_invalid_means_none`, `test_boot_log_present`, `test_sedutil_136_plain`, allow-list accepts the two new shapes and refuses `security-send`.
- [ ] **Steps 2–4:** fail, implement, pass. `image/verify-image.sh` forbidden list unchanged (no forbidden string added).
- [ ] **Step 5:** CHANGELOG ("Clearer notes about NVMe boot areas and self-encrypting drives."), commit `eraser part 4.6: boot-partition and self-encryption checks that work with Secure Boot on`.

### Task 6 (step 4.7): Jobs, screen, lab build

**Files:**
- Modify: `eraser/engine/nw_erase/jobs.py`, `eraser/engine/nw_eraser/server.py` (GET `/api/erase` passes the latest scan's drives to `options`), `eraser/screen/app.js`, `eraser/screen/index.html`, `eraser/image/build.sh` (lab drop-in: `CapabilityBoundingSet`/device access for `/dev/nvme*` char devices if the sandbox blocks them — check `nw-engine.service`), `eraser/CHANGELOG.md`
- Test: `eraser/tests/test_jobs.py`, `eraser/tests/test_server.py`

**Interfaces:**
- Consumes: `methods.METHODS, methods.available, methods.run_method`, `firmware.run_nvme/run_ata`, `unlock` (existing unlocker as `hidden`).
- Produces:
  - `Jobs.options(drives: list|None = None)` adds `"methods": [{"key","name","steps","firmware": True}]` and `"available": {drive_id: {method_key: None|reason}}`.
  - `Jobs.start(...)`: `standard` may be a method key; refuses with `available()` reason; refuses on battery (`on_mains(root) is False` → "Plug the laptop into mains power before a drive erases itself."); dry run adds `"command": pick(...)`.
  - `on_mains(root="/") -> bool|None` in `jobs.py`: any `/sys/class/power_supply/*` with `type` "Mains" and `online` "1" → True; batteries but no mains online → False; nothing → None.
  - Job field `firmware_running: bool`; `act()` refuses pause/cancel while True ("The drive is erasing itself; it cannot be paused or stopped.").
  - `interrupted()` also lists `inflight/*.json` as `{"serial", "firmware_command", "kind": "firmware"}`; the next job on that serial runs `security-unlock NexWipe` + disable (SATA) or polls sanitize-log until not in progress (NVMe) before its chain, then removes the file.
  - Screen: method picker shows overwrite standards plus available methods marked "includes the drive's own erase command"; red banner "Do not switch off or unplug — the drive is erasing itself" while `firmware_running`; result shows level + note.

- [ ] **Step 1: failing tests**: `test_method_refused_when_unsupported`, `test_method_refused_on_battery`, `test_desktop_no_power_info_allowed`, `test_no_cancel_during_firmware`, `test_inflight_listed_after_restart`, `test_dry_run_shows_command`, `test_options_available_per_drive`, server test that GET passes drives.
- [ ] **Steps 2–4:** fail, implement, pass. Then `bash image/verify-image.sh` logic covered by `test_image_files.py` → PASS.
- [ ] **Step 5:** CHANGELOG, commit `eraser part 4.7: firmware methods on the lab screen`.
- [ ] **Step 6 (needs owner OK):** push branch, CI normal run green; owner starts the lab run ("Run workflow" + lab).

### Task 7 (step 4.8): Dell test

**Files:** Create `eraser/tests/lab/2026-12-XX-dell-inspiron-3585-nvme-format.md`; modify `docs/STATUS.md`, `docs/plans/blancco-replica/before-we-start/build-order.md`, `eraser/CHANGELOG.md`.

- [ ] **Step 1:** Download lab artifact (aria2c), owner flashes and boots the Dell; serial added to `nexwipe-lab-serials.txt` by Claude (owner-allowed file), eject.
- [ ] **Step 2:** Owner checks the drive card: "Drive's own erase commands: NVMe Format (user data)"; boot-partition and self-encryption notes are plain (no "exit 136").
- [ ] **Step 3:** Laptop on mains; NIST 800-88 Purge, 10%; dry run first, then ERASE.
- [ ] **Step 4:** Expect: banner shown, no pause/cancel, Erased, "Purge (vendor-dependent)", result saved. Record photos' facts (no serial) in the lab note.
- [ ] **Step 5:** Commit lab note + STATUS/build-order/CHANGELOG ("Built-in NVMe erase proven on the Dell").
