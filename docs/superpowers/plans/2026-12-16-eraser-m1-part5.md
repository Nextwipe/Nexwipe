# Eraser M1 part 5 — Report on the stick + marker test: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Owner rule:** one numbered sub-step at a time (5.4.1, 5.4.2 …): ask the owner, do it, verify, report, then the next.

**Goal:** After every drive the lab stick writes one readable report (HTML) + data file (JSON) per laptop to the stick, shows it on screen, and two Ubuntu-side lab scripts prove independently that no planted data survives.

**Architecture:** A new read-only module `engine/nw_eraser/erasure_report.py` keeps a session (report ID + drive entries) in the hidden NW-ERASER section, builds the data and HTML, and saves them (hidden first, then visible). The erase engine (`nw_erase/jobs.py`) calls an optional `reporter` at drive start and finish; `__main__` wires it. The marker test is one standalone Python script in `eraser/tools/marker-test/`, never on a NexWipe stick.

**Tech Stack:** Python 3 stdlib only (engine and marker script), systemd units in `image/build.sh`, plain HTML/CSS/JS screen. Tests: `cd eraser && python3 -m unittest discover -s tests`.

**Spec:** `docs/superpowers/specs/2026-12-16-eraser-m1-part5-report-and-marker-test-design.md`

## Global Constraints
- Python stdlib only; nothing new installed in the image.
- `engine/nw_eraser/` must stay free of the strings `verify-image.sh` forbids (`O_WRONLY`, `O_RDWR`, `"format"`, `"sanitize"`, …): write files with `open(path, "w")` + `os.replace`, never `os.open` flags.
- Report and screen text never say "verified" or "certified"; level line reads e.g. `Level reached: NIST 800-88 Purge (vendor-dependent) — checked by NexWipe Eraser`.
- Lab image reports: page banner `TEST REPORT — lab stick, not for customers`, data `"lab": true`.
- Data file: `"schema": "nexwipe-erasure-report/1"`; unknown values `{"value": null, "unknown": "<reason>"}`.
- File names: `<yyyymmdd>_<hhmmss>_<laptop serial>_report.html|.json` (UTC session start; serial sanitised to `[A-Za-z0-9._-]`, `unknown-serial` if missing).
- Time source text: `laptop clock (UTC as Linux reads it; not checked against the internet)`.
- Planned items shown as text: `Signature: planned (milestone 2)`, `Uploaded to NexWipe: planned (milestone 2)`.
- Repo is public: tests use masked serials (`TESTSN…`), never real ones.
- Every eraser change adds a plain-language line to `eraser/CHANGELOG.md`.

## Review Focus
1. Drive/laptop text from hardware containing `<`, `&`, quotes → HTML shows it literally (escaped) — test in Task 2.
2. Engine restarts mid-erase (Restart=always) → same report ID, the running drive becomes `Interrupted — not erased` — test in Task 2.
3. Visible section full or read-only → hidden copy still written, status says `Report could not be saved to the stick: <reason>` — test in Task 3.
4. A different laptop booted with the same stick (other machine serial) → new session/report, old one untouched — test in Task 2.
5. Marker hit straddling two read blocks or in the drive's last bytes → still found — test in Task 6.

---

## 5.4 — The report

### Task 1 (5.4.1): Clock times in erase results

**Files:** Modify `engine/nw_erase/jobs.py` (`_finish`), `engine/nw_erase/methods.py`, `engine/nw_erase/wipe.py`, `engine/nw_erase/firmware.py`, `engine/nw_erase/unlock.py` (step log entries). Test: `tests/test_jobs.py`, `tests/test_methods.py`.

**Interfaces:** Produces: saved result dict gains `started_at`, `finished_at` (UTC ISO `YYYY-MM-DDTHH:MM:SSZ`), and every dict in `result["steps"]` gains `ended_at` (same format). Helper `nw_erase.jobs.utc_iso(t: float) -> str`.

- [ ] **Step 1: failing tests** — in `test_jobs.py` `test_result_has_clock_times`: run a lab job with the existing fake runner to the end; assert the saved results JSON has `started_at`/`finished_at` matching `^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$`, `started_at <= finished_at`, and every step has `ended_at`. In `test_methods.py` `test_steps_have_ended_at`: run an overwrite method and a firmware method with the existing fakes; every `steps` entry has `ended_at`.
- [ ] **Step 2:** run `python3 -m unittest tests.test_jobs tests.test_methods` → FAIL (KeyError / assertion).
- [ ] **Step 3:** implement: `started_at` from `job["started"]`, `finished_at` at `_finish`; add `"ended_at": utc_iso(time.time())` at every step-log append (12 sites today; `grep -n "log.append" engine/nw_erase/*.py`). Unlock entries arrive via `log.append` callbacks — stamp them in the same way at their source.
- [ ] **Step 4:** full test run → all pass.
- [ ] **Step 5:** commit `eraser 5.4.1: clock times in erase results` (+ CHANGELOG line).

### Task 2 (5.4.2): Report session, data and page

**Files:** Create `engine/nw_eraser/erasure_report.py`, `tests/test_erasure_report.py`.

**Interfaces:**
- Consumes: scan dict from `report.detect_all()` (`machine`, `machine_warnings`, `drives`, `version`); results from Task 1.
- Produces:
  - `class Session(state_dir: str, scan: Callable[[], dict], lab: bool, image_release: str, now=time.time, new_id=uuid4-str)`
    - `drive_started(job: dict) -> None` — job keys as in `Jobs.start` (`serial`, `model`, `name`, `standard`, `total_bytes`).
    - `drive_finished(job: dict, result: dict) -> None` — `result` = the saved result (Task 1).
    - `data() -> dict`, `html() -> str`, `status() -> dict` (`{"saved_to": str|None, "error": str|None}`).
  - Session file: `<state_dir>/reports/session.json` (`report_id`, `created_at`, `laptop_serial`, `entries`).
  - `render_html(data: dict) -> str` (pure function; page made only from `data`).

- [ ] **Step 1: failing tests** (fake scan from `tests/fixtures/real/dell-inspiron-3585/` via the existing fake-laptop helper, masked serial):
  - `test_one_report_two_drives`: start+finish d1 (Erased), start+finish d2 (Not erased, reason "x") → `data()["drives"]` has 2 entries, one `report_id`.
  - `test_in_progress_then_interrupted`: `drive_started` only; new `Session` on same `state_dir` → same `report_id`, entry `result == "Interrupted — not erased"`.
  - `test_resume_updates_same_entry`: after the interrupted case, `drive_finished` for the same serial → still one entry, `result == "Erased"`.
  - `test_other_laptop_new_session`: scan's machine serial changes → new `report_id`.
  - `test_drives_not_erased_listed`: scanned drive never started → entry `result == "Not erased in this session"`.
  - `test_lab_stamp`: `lab=True` → `data()["lab"] is True` and html contains `TEST REPORT — lab stick, not for customers`.
  - `test_html_escapes_hardware_text`: model `<script>&"x` → html contains `&lt;script&gt;&amp;&quot;x`, not `<script>`.
  - `test_wording`: html and json lower-cased contain neither `verified` nor `certified`; contain `checked by nexwipe eraser`, `signature: planned (milestone 2)`.
  - `test_schema_and_unknowns`: `data()["schema"] == "nexwipe-erasure-report/1"`; a missing laptop serial is `{"value": None, "unknown": ...}`.
- [ ] **Step 2:** run `python3 -m unittest tests.test_erasure_report` → FAIL (module missing).
- [ ] **Step 3:** implement. Data per spec "Contents" (laptop; per drive identity, method, result, reason, level + note, started/finished, steps with `ended_at`, notes, warnings, error counts, next steps, health summary when scanned). Page: one column, printable CSS inline, the four headline facts first per drive; `html.escape` on every value. Session saved with `open(tmp,"w")` + `os.replace`.
- [ ] **Step 4:** full test run → all pass; `grep -nE 'O_WRONLY|O_RDWR|"format"|"sanitize"' engine/nw_eraser/erasure_report.py` → nothing.
- [ ] **Step 5:** commit `eraser 5.4.2: erasure report session, data and page`.

### Task 3 (5.4.3): Saving to the stick (hidden first, then visible)

**Files:** Modify `engine/nw_eraser/erasure_report.py`; test `tests/test_erasure_report.py`.

**Interfaces:** Produces `save(data: dict, page: str, hidden_dir: str, visible_dir: str|None) -> dict` returning `{"saved_to": "<visible path>"|None, "error": str|None}`; `Session.drive_started/finished` call it with `<state_dir>/reports` and `visible_dir` (constructor arg `visible_dir`, default `None`).

- [ ] **Step 1: failing tests:** `test_save_both` (both dirs get `.html` + `.json`, names match the pattern, no `.tmp` left); `test_visible_readonly` (chmod 0500 visible dir → hidden written, `error` starts `Report could not be saved to the stick:`); `test_visible_missing` (`visible_dir` nonexistent → same message); `test_rewrite_replaces` (second save overwrites same names).
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3:** implement: for each dir write `name.tmp`, `flush()` + `os.fsync`, `os.replace`, then fsync the folder (open dir read-only fd via `os.open(d, os.O_RDONLY)` is allowed — it contains neither forbidden flag). Hidden first; visible failure never raises.
- [ ] **Step 4:** full run → pass.
- [ ] **Step 5:** commit `eraser 5.4.3: report saved to the stick, hidden copy first`.

### Task 4 (5.4.4): Engine wiring and Report view on screen

**Files:** Modify `engine/nw_erase/jobs.py` (`Jobs.__init__` arg `reporter=None`; call in `start` after the job is registered and in `_finish` after the result file is written; reporter exceptions caught and appended to notes), `engine/nw_eraser/__main__.py` (`_lab_jobs` builds `Session(state, scan=detect, lab=True, image_release=<contents of /etc/nw-eraser/image-release or "unknown">, visible_dir=os.environ.get("NW_REPORTS", "/run/nwstick/reports"))`), `engine/nw_eraser/server.py` (`GET /report` → `Session.html()` text/html, 404 if no session; `GET /api/report` → `Session.status()`), `screen/index.html` + `screen/app.js` (a **Report** button, shown once any job exists, opens `/report` in a full-screen panel with a **Back** button; under it the line `Saved to the stick: reports/<name>` or the error). Tests: `tests/test_jobs.py`, `tests/test_server.py`, `tests/test_image_files.py`.

**Interfaces:** Consumes Task 2/3 `Session`. `make_server(..., reporter=None)`.

- [ ] **Step 1: failing tests:** `test_reporter_called_start_and_finish` (fake reporter records calls in order); `test_reporter_error_does_not_break_erase` (reporter raises → job still `done`, note contains `Report could not be written`); `test_get_report_html` / `test_get_report_404_without_session`; `test_screen_has_report_button` (index.html/app.js contain the button id and `/report`).
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3:** implement as above.
- [ ] **Step 4:** full run → pass.
- [ ] **Step 5:** commit `eraser 5.4.4: report wired to the engine and shown on screen`.

### Task 5 (5.4.5): Lab image — visible reports folder writable

**Files:** Modify `image/build.sh` (lab branch: `run-nwstick.mount` options `rw,nosuid,nodev,noexec,noatime,nofail,flush,umask=0022,x-systemd.device-timeout=30s`; `lab.conf` `ReadWritePaths=-/var/lib/nweraser -/run/nwstick/reports`; lab stage gets `reports/README.txt` "Erasure reports from this stick. Copy them off before writing a new image onto the stick — that erases them."), `image/rootfs/usr/local/sbin/nw-diag` (also list `/var/lib/nweraser/reports` and `/run/nwstick/reports`; its own mount still works because it unmounts `/run/nwstick` first). Normal image unchanged. Test: `tests/test_image_files.py`.

- [ ] **Step 1: failing tests:** `test_lab_mount_rw_flush` (build.sh lab mount line has `rw,` and `flush`); `test_lab_reports_writable_path`; `test_normal_image_mount_untouched` (non-lab unit text unchanged: the only `run-nwstick.mount` is written inside the lab branch); `test_nw_diag_lists_reports`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** full run → pass; `bash -n image/build.sh`.
- [ ] **Step 5:** commit; push branch; CI normal + lab run green (`gh workflow run eraser-image.yml --ref eraser-m1-boot-detect -f lab=true`); both logs show `verify-image: OK` and `check-layout: OK`.

## 5.5 — The marker test

### Task 6 (5.5.1): `marker_test.py` fill / check

**Files:** Create `eraser/tools/marker-test/marker_test.py`, `eraser/tools/marker-test/README.md` (Ubuntu steps in plain words), `eraser/tests/test_marker_test.py`.

**Interfaces:** CLI `sudo python3 marker_test.py fill|check`. Functions: `internal_drives(sys_block="/sys/block", mounts="/proc/mounts") -> list[dict]` (name, model, serial, size; excludes removable, `/usb` path, any disk with a mounted partition, loop/ram/sr/zram unless test switch); `search(dev_path, chunk=4 MiB) -> list[int]` (offsets of `b"NWMARK-"`, overlap `len(b"NWMARK-")-1` between chunks); `MARK = b"NWMARK-"`.

- **fill:** list drives → operator types the chosen drive's serial (exact) → random run ID (8 hex) → write raw marker blocks (4 KiB, each beginning `NWMARK-<run>-raw-<i>`) at the first and last 1 MiB and 1,000 evenly spaced points → new GPT with one partition (`sgdisk -Z` then `-n 1:0:0`) → `mkfs.ext4 -F` → mount → write files of 64 MiB until 80% full; every 4 KiB block starts `NWMARK-<run>-f<n>-b<k>`; every 5th file starts with a real header (JPEG `FF D8 FF E0`, PNG `89 50 4E 47 0D 0A 1A 0A`, PDF `%PDF-1.7`, ZIP/DOCX `PK\x03\x04`) → sync, unmount → print summary (run ID, model, serial masked to last 4, MB written).
- **check:** same selection + typed serial → `search()` over the whole device → install hint if `photorec` missing (`sudo apt install testdisk`) → run PhotoRec non-interactively into `/tmp/nw-photorec` → count recovered files containing `NWMARK-` → print `PASS` (0 and 0) or `FAIL` with counts and first 20 offsets; save `~/check-<time>.txt`. **Any** `NWMARK-` counts (old runs too).
- **Test switch:** loop devices are accepted only when env `NWMARK_ALLOW_LOOP=1` **and** the name starts with `loop`; never any other device.

- [ ] **Step 1: failing tests:** `test_search_finds_marker_across_chunk_boundary` (temp file, marker at `chunk-3`); `test_search_finds_marker_in_last_bytes`; `test_search_clean_file_none` (zeros + random bytes without the marker → `[]`); `test_internal_drives_excludes_usb_removable_mounted` (fake `/sys/block` tree + fake mounts); `test_loop_only_with_switch`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** full run → pass.
- [ ] **Step 5:** commit `eraser 5.5.1: marker test fill/check (Ubuntu side, not on any stick)`.

### Task 7 (5.5.2): Marker test on a real Linux disk in CI

**Files:** Modify `.github/workflows/eraser-image.yml` (step after `kernel_check.py`), create `eraser/tests/marker_ci.sh`.

- [ ] **Step 1:** `marker_ci.sh`: 1 GiB file → `losetup` → `NWMARK_ALLOW_LOOP=1 fill` (serial given via env `NWMARK_SERIAL` only with the switch) → `check` must print `FAIL` with hits > 0 (proves the checker sees markers) → overwrite the loop with zeros → `check` must print `PASS` (PhotoRec skipped in CI with `NWMARK_NO_PHOTOREC=1`, switch-only) → detach.
- [ ] **Step 2:** push; CI green; the log shows both the expected FAIL and the PASS.
- [ ] **Step 3:** commit `eraser 5.5.2: marker test exercised on a loop disk in CI`.

## 5.6 — Dell session (owner; checklist written into build-order.md with Task 7)
Copy old reports off (none yet) → flash lab build → Claude adds the Dell serial to `nexwipe-lab-serials.txt` → part-4 leftovers (battery refusal, dry run, logo, window width, card notes, result saved) → Ubuntu stick: `fill` → `check` (expect FAIL = markers present) → lab stick: **NIST 800-88 Purge** → Report button + `reports/` on the Mac → Ubuntu stick: `check` (expect PASS) → photos into `eraser/tests/lab/2026-12-xx-…md` (serial masked).

## 5.7 — Close
Tick build-order checklist with evidence; milestone 1 recorded as "Purge (vendor-dependent) + marker PASS on the Dell"; CHANGELOG; fast-forward `main` after green CI with the owner's OK (no migration, no Lovable step).
