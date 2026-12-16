# Eraser M1 part 5 — Erasure report on the stick + independent marker test (design)

Status: **approved by the owner 2026-12-16**. Part 5 is the last part of milestone 1
(`docs/plans/blancco-replica/before-we-start/build-order.md`): **done when a lab laptop's SSD is wiped to Purge level
and the independent marker test finds nothing.** Sub-steps: 5.1 build loop (done), 5.2 this design, 5.3 plan,
5.4 report, 5.5 marker tools, 5.6 one Dell session, 5.7 close.

## Why
- **Technician** reads the report right after the wipe: did each drive erase, and if not, why.
- **Customer** gets a certificate that the laptop was wiped; **the company** keeps the report as proof.
  The owner's direction (2026-12-16): the certificate is produced **in the NexWipe cloud** — the stick uploads the report,
  someone clicks **"Fetch Certificate"** in the app. Both are milestone 2. Part 5 makes the report those will be built on.
- **Marker test:** our report is our own software checking itself. A bug that skipped part of a drive could still say
  "Erased". An independent tool on a different system must find no trace of data planted before the wipe.

## Goals
1. After each drive finishes (Erased, Not erased, or cancelled), the stick writes a **report for the laptop** to the
   stick's **visible NEXWIPE section** (opens on any Windows/Mac): a readable page (`.html`) and a data file (`.json`).
2. The laptop screen shows the same report page (plan 13: "Report" view, viewable during and after).
3. Two lab scripts, run from an **Ubuntu "Try Ubuntu" stick** (not our stick): **fill** the drive with markers, and
   **check** the whole drive for them afterwards. Pass = zero markers found.

## Non-goals (milestone 2 or later — shown as "Planned", never as working)
Upload to the cloud and the "Fetch Certificate" button; the customer certificate layout (owner may send the company's
current certificate as a sample — layout follows it then); digital signatures (plan 13 rows 90–92); company /
customer / technician fields and custom fields; Save-to-another-stick dialog (Ctrl+S) and file formats beyond
HTML + JSON (XML, PDF); report per connected device; hardware test results (plan 12).

## Anti-goals (would be a failure even if it works)
- A report that says **Erased** when the engine did not reach Erased, or that hides a note, error or warning.
- Wording that claims "certified", "verified" or independent validation (root `AGENTS.md`, plan 17). The report says
  what was done and checked, e.g. "Level reached: NIST 800-88 Purge — checked by NexWipe Eraser".
- A lab-stick report that could pass as a customer document: every report from a lab image is stamped
  **"TEST REPORT — lab stick, not for customers"** on the page and `"lab": true` in the data.
- Writing the report breaking the stick's ability to start (the visible section also holds the boot files).
- A marker tool that can write to the wrong drive.

## Constraints
- Only the lab image erases in M1 (`eraser/AGENTS.md`); the report code itself is read-only/presentation and lives in
  `engine/nw_eraser/` (no erase strings — `verify-image.sh` must still pass for the normal image).
- Python stdlib only (no new packages in the image).
- Repo is public: no real serials in tests or docs (fixtures use masked serials, as today).
- Tests on the Mac (unit tests); hardware tests only on the Dell Inspiron 3585 in 5.6.

## Approaches (owner picked A1 + B1 on 2026-12-16)
**Report.** A1 — readable page + data file, PDF made later in the cloud (**picked**: the certificate is made in the cloud,
so a PDF on the stick is not needed). A2 — the stick also makes a PDF with its Chromium (more to build; made redundant
by the cloud certificate). Rejected: a PDF library (bigger image, no gain).
**Marker test.** B1 — an Ubuntu "Try" stick fills and checks with our scripts (**picked**: independent, ~1–2 h Dell time).
B2 — install Windows and copy real files (realistic, but hours per run; later, for milestone 2). Rejected: using our own
stick to check (not independent).

## Design — the report

### When and what
- **One report per laptop session**, with one section per erased drive. It is (re)written when a drive **starts**
  (entry "In progress — not erased yet") and when it finishes, so a two-drive laptop has one report that grows.
- **Session survives restarts (builder's call, after review):** the report ID (random UUID) and the drive entries are
  kept on the hidden NW-ERASER section (`reports/session.json`) and reloaded when the engine starts; a new session
  begins only when a different laptop (other serial number) is found. An entry still "In progress" after a restart or
  power cut becomes **"Interrupted — not erased"** (safety rule 8), and a resumed erase updates that same entry.
- Built from the engine's saved result (`nw_erase/jobs.py` `_finish`) plus the laptop scan (`report.detect_all`).
  **Change needed in erase code:** the saved result gets `started_at`/`finished_at` and each step a clock time
  (today it has only `seconds`); `verify-image.sh` still applies. The raw per-drive result files stay as they are.

### Contents (from plan 13 "Report contents", the V1 subset for M1)
Top of page: **NexWipe Eraser — Erasure report**; lab stamp if lab; report ID; created / last updated time **with its
source** ("laptop clock, not checked against the internet"); eraser version and image build (`/etc/nw-eraser/image-release`).
1. **Laptop:** maker, model, serial number, BIOS/firmware version, memory, the scan's machine warnings.
2. **Per drive** (the four Blancco "page 1" facts first): what was erased (model, serial, size, type NVMe/SATA SSD/HDD),
   the method (standard name), **result** (Erased / Not erased + reason), **level reached** + its note; then
   start/end time and duration, each step with its time (overwrite passes, firmware commands that succeeded, check
   %-read and outcome), hidden-area handling (HPA/DCO notes), drive warnings at scan time, all notes, error counts,
   and "what to try next" if not erased. Health (SMART) summary when the scan had it.
3. **Not erased drives and drives left alone** are listed too (a drive found but not erased this session appears as
   "Not erased in this session"), so the report never implies the whole laptop is clean when it is not.
4. Footer: "Signature: planned (milestone 2)". "Uploaded to NexWipe: planned (milestone 2)".
Wording follows the screen's plain-language rules; no "verified".

### Files and where they go
- Folder `reports/` on the visible NEXWIPE section. Names: `<yyyymmdd>_<hhmmss>_<laptop serial>_report.html` and
  `.json` (Blancco's default pattern + serial so a technician can find a laptop; unsafe characters replaced).
- **Main copy on the hidden NW-ERASER section** (ext4, journaled — safe against power cuts): `reports/` there is
  always written first. The **visible copy** on NEXWIPE is written right after, for the technician.
- **Visible section (FAT32, no journal) — risk stated plainly:** a power cut during the few seconds of a write can
  damage the folder table, not only the file; the boot files are never opened for writing, but in the worst case the
  stick must be reflashed. The main copy on NW-ERASER survives a damaged visible section, but **reflashing erases
  both**, so reports are copied off the stick before any reflash (until milestone 2 uploads them to the cloud). Mitigation: write a temp file, flush, rename, flush; mount with `flush`; writes
  happen only at drive start/finish. A FAT mount cannot be limited to one folder: the engine's sandbox gets write
  access to `/run/nwstick/reports` only (`ReadWritePaths`), the mount itself becomes `rw` in the lab image
  (`build.sh`: `run-nwstick.mount` options and `lab.conf`); `nw-diag` (which unmounts `/run/nwstick` to save its
  log) is checked to still work. Normal image: unchanged, read-only (it cannot erase in M1).
- If the visible section cannot be written (missing, full, read-only), the report is also kept in the hidden
  NW-ERASER section (`reports/`) and the screen says **"Report could not be saved to the stick: <reason>"** — never
  silent. The JSON data file contains everything the page shows (the page is made from it).

### Data file
JSON, `"schema": "nexwipe-erasure-report/1"`, keys: `report_id`, `lab`, `created_at`, `updated_at`, `time_source`,
`eraser` {version, image}, `laptop` {…}, `drives` [ {identity, method, result, reason, level, level_note, started_at,
finished_at, steps, notes, warnings, errors, next_steps} ]. Unknown values follow the eraser rule
`{"value": null, "unknown": "<reason>"}`. Designed so a signature can later be added over the canonical JSON without
changing the fields.

### Screen
A **Report** button/view on the laptop screen shows the same HTML page (served by the existing local server), with a
line "Saved to the stick: reports/<name>" or the failure reason.

### Tests (Mac)
Report builder from recorded results (Erased / Not erased / cancelled / two drives / unknown values / lab stamp);
HTML escapes all drive-provided text (model/serial strings come from hardware); safe-write (temp + rename; full or
read-only folder → fallback + message); never "verified"/"certified" in output; normal image still passes
`verify-image.sh`.

## Design — the marker test (B1)
Scripts in `eraser/tools/marker-test/` (lab tools, not on any NexWipe stick). The owner gets them on the Ubuntu stick
by downloading from the public repo in Ubuntu's browser/terminal (one command given in the 5.6 checklist).

### `marker-fill.sh` (writes — the only dangerous part)
- Runs under "Try Ubuntu" with sudo. Lists internal drives; **refuses** USB/removable drives and the drive Ubuntu
  started from; the operator must **type the drive's serial number** to continue (same idea as the lab list).
- Writes a run ID (random) and fills the drive: a fresh partition table + one ext4 partition filled with files
  (≈80% of the drive) — each file holds a unique marker `NWMARK-<runid>-<n>` repeated, and some files start with real
  file headers (JPEG, PNG, PDF, DOCX/ZIP) so recovery tools have something to find; plus **raw markers written
  directly** at the first and last MB of the drive and at fixed points across it (covers space outside the filesystem).
- Saves `markers-<runid>.txt` (run ID, drive model, masked serial, size, what was written where, time) to the Ubuntu
  user's home **and prints a short summary to photograph**.
- Time on the Dell (128 GB at ~100 MB/s): about 20–25 min.

### `marker-check.sh` (reads only)
- Same drive selection rules; asks for the run ID (from the photo/file).
- Reads the **whole** drive raw (every byte, start to end) and searches for `NWMARK-<runid>` and for the file headers
  that were planted; reports the offset of any hit. Then runs **PhotoRec** (free, `testdisk` package) on the drive
  into a temp folder and counts recovered files.
- Result: **PASS** = 0 marker hits and 0 recovered planted files; otherwise **FAIL** with counts and offsets. Prints
  the result to photograph and saves `check-<runid>.txt`.
- Time on the Dell: full read ~20–25 min + PhotoRec ~20–30 min.

### Order on the Dell (5.6)
Part-4 leftovers first → Ubuntu stick: fill → NexWipe lab stick: erase with **NIST 800-88 Purge** (on the Dell's
drive this is NVMe Format, which the report must label **"Purge (vendor-dependent)"** — the drive has no Sanitize or
crypto erase; see "Owner decision" below) and check the new report on the screen and on the stick → Ubuntu stick: check.
Optionally a second round with an overwrite method. Results recorded in `eraser/tests/lab/` (masked serial).

### Tests (Mac)
Unit-level: the check's search finds markers planted at offsets (incl. across a read-block boundary and in the last
bytes) in a disk image file; the fill refuses a removable/boot device in a fake `/sys`. Fill/check on a real loop
device runs in CI next to `kernel_check.py`, through a test-only switch that exists only in the CI test file (the
scripts accept a loop device only when called with a variable the CI test sets; a real run never sets it, and the
switch never accepts a real disk).

## Left to the builder
Exact HTML layout and CSS (plain, printable, one column); file-name sanitising; how the screen opens the report;
PhotoRec options; marker spacing; which Ubuntu version's packages are assumed (24.04 LTS, as used before).

## Milestone 2 list (record in build-order.md)
Upload report to the NexWipe cloud; "Fetch Certificate" button + certificate layout (company sample if it arrives);
signatures; company/customer/technician fields; Save to another stick (Ctrl+S); report history in the app.

## Owner decision (decided 2026-12-16: yes)
The Dell's drive can only reach **"Purge (vendor-dependent)"**, not plain Purge (no Sanitize / crypto erase on the
SM2263). Decided: milestone 1 counts as done with vendor-dependent Purge **plus a PASS marker test** on the Dell,
stated exactly that way; plain Purge is proven when a newer NVMe drive arrives (external dependency, owner's team).
