# Before we start — Build order and milestones

The plan steps 00–18 follow **Blancco's order** (the same as the research), so you can compare item by item.
This file says in which **order we build** them. Estimates are guesses, not measurements.
Phase labels used in every plan file: **V1** = any device that runs Windows, any manufacturer · **Later** = Macs,
Chromebooks, servers/RAID, PXE, reimaging · **V2** = certification.

## Milestone 0 — Ready to start
- Owner decisions recorded ([owner-decisions.md](owner-decisions.md)) — done except: desktops in V1? Boot Camp Macs out?
- Test lab collected and labelled ([test-lab.md](test-lab.md)).
- Safety rules agreed and the AGENTS.md change approved ([safety-rules.md](safety-rules.md), plan step 18).

## Where we are (2026-12-21) — START HERE in a new session
- **Milestone 1 closed (owner, 2026-12-21).** Part 5 proven on the Dell 2026-12-18
  ([lab record](../../../../eraser/tests/lab/2026-12-18-dell-inspiron-3585-part5.md)): NIST 800-88 Purge → Erased,
  "Purge (vendor-dependent)"; report saved to the stick and read back on the Mac; marker check found the planted
  data before erasing. **Pending, next Dell session:** independent marker check PASS after erasing (two live-Ubuntu
  freezes, both fixed and CI-proven). Next: **milestone 2**.
- **Owner rule (2026-12-21):** Dell test rounds were costing 5–10 h of owner time. At most one Dell session per
  milestone (≈1 h of owner time), every tool proven on CI first, prefer driving the laptop remotely.

## Where we were (2026-12-16)
- **Parts 1–4 of milestone 1 are closed; everything is on `main` (`6e33fc5`).** Next: **part 5** (report saved to the
  stick + independent marker test), the last part of milestone 1.
- **First thing in the first part 5 Dell session:** the checks carried over from part 4 (list below: battery refusal,
  result saved, dry run, NexWipe SSD result photo, glance at logo/window/notes).
- Part 4 proven on the Dell (2026-12-14/16): NIST 800-88 Purge (NVMe Format) → Erased, Purge (vendor-dependent);
  NexWipe SSD method → wipe successful (slow random overwrite, backlog).
- Working rule from the owner: a build → download → flash → Dell round trip takes 1–2 h, so **one Dell session per
  part**, fixes batched; plan the build-loop speedups (lab-only build, smaller image) at the start of part 5.
- **External dependency, not a blocker (owner, 2026-12-16):** the hardware-blocked tests (SATA unlocking + Secure
  Erase/Sanitize, NVMe Sanitize, self-encrypting drives, power-cut recovery, eMMC) wait for the owner's team to find
  the hardware. Part 5 and milestone 1 go on without them; they are tested when the hardware arrives.
- The "drive that cannot be erased" flow (company's answer) belongs to **milestone 2 only**; not tracked in part 5.
- **5.3–5.5 done (2026-12-18):** plan [`2026-12-16-eraser-m1-part5.md`](../../../superpowers/plans/2026-12-16-eraser-m1-part5.md);
  report on the stick + Report button (5.4), marker test tool + CI proof fill→FAIL / zero→PASS (5.5); final review
  fixes committed; CI green (50239888770). **Next: 5.6 Dell session** (needs part 5 on `main` first — the marker
  README downloads the script from `main`).
  Deferred minors (from the review, not blocking): "What was erased" heading also on not-erased drives; marker
  check stops with a traceback on a bad sector instead of "incomplete"; fill does not save a markers-<run>.txt
  file (summary is on screen); after a hard power-off Windows/macOS may offer to "scan and fix" the stick (visible
  section is now written by the lab stick) — mention in the 5.6 checklist.
- **5.2 done (2026-12-16):** design approved — [`2026-12-16-eraser-m1-part5-report-and-marker-test-design.md`](../../../superpowers/specs/2026-12-16-eraser-m1-part5-report-and-marker-test-design.md).
  Owner: milestone 1 closes with "Purge (vendor-dependent)" + marker test PASS on the Dell. Added to **milestone 2**:
  upload report to the NexWipe cloud, **"Fetch Certificate"** button + certificate layout (company sample if it
  arrives), signatures, company/customer/technician fields, Save to another stick.
- **5.1 done (2026-12-16, `b1a97d1`):** image 2,166 MB → 916 MB (NEXWIPE section sized to its contents, 808 MB);
  a lab run builds only the lab image (CI ~9 → ~4.5 min). Also fixed: every image build had failed since `568aa13`
  (start-up check wanted `box.png`, which Debian's spinner theme does not have). CI green: normal 49733353359, lab 49733388347.

## Where we were (2026-12-11)
- **Part 3 done on real hardware:** the lab stick wiped the Dell Inspiron 3585's 128 GB NVMe twice (2026-12-10):
  **Erased** both times (HMG IS5 Lower, 100% then 1% checked). Heat pause worked (15–19 min). Evidence:
  [`eraser/tests/lab/2026-12-10-dell-inspiron-3585-first-wipe.md`](../../../../eraser/tests/lab/2026-12-10-dell-inspiron-3585-first-wipe.md).
  Test serials now go in `nexwipe-lab-serials.txt` on the flashed stick (never in git; repo is public).
- Lab build `23c68dc` (slow-start fixes, "test list empty" label, NVMe heat limit from WCTEMP) confirmed by a third
  wipe on 2026-12-11: **Erased**, result saved, heat pause 1 min (was 15–19). **Part 3 closed.** Branch `eraser-m1-boot-detect`, not on `main` yet.
- **Part 4 CLOSED 2026-12-16 by the owner**, with these carried into the FIRST part 5 Dell session (do them first;
  a failure is a bug to fix before part 5 goes on):
  - [x] Functional: battery refusal (charger out → ERASE with a firmware method refused). **PASS 2026-12-18** (lab
        build 964af44): "Plug the laptop into mains power before a drive erases itself." (photos IMG_3760/3762).
  - [x] Functional: result saved to the stick. **PASS 2026-12-18** (part 5 wipe, NIST 800-88 Purge on the Dell NVMe):
        Erased, "Purge (vendor-dependent)"; the report (HTML + JSON) was on the stick's NEXWIPE section afterwards and
        copied off byte-identical on the Mac (kept privately, never in git — it holds serials).
  - [x] Functional: "Show what would happen" shows steps + command on the Dell. **PASS 2026-12-18**: "Would run on
        /dev/nvme0n1: drive's own erase (NVMe Format (user data)) → verification · check 10% … Nothing was erased."
  - [ ] NexWipe SSD method result photo (level shown) — owner may already have it.
  - [x] Cosmetic (fixed in 568aa13, rides with the first part 5 build): logo start-up screen, erase window width,
        drive card notes plain. **PASS 2026-12-18**: logo + "Starting up, this takes 1–3 minutes" with spinner; erase
        window fits (long method name is cut inside its drop-down only); drive card shows no "exit 136"/"blocked" notes.
  **Backlog (before milestone 2, not blocking):** faster random overwrite (generate while writing; the Dell wrote
  random data at ~15 MB/s vs ~100 MB/s for zeros), "time left" on screen.
  **Build loop speed (do with part 5):** one Dell session per part, not per fix; lab-only CI build on request;
  shrink the image to its contents so flashing/validation take about half as long.
  **Blocked on hardware (code built + unit-tested only):** SATA Secure Erase/Sanitize + part 2 unlocking (SATA
  laptop), NVMe Sanitize (newer NVMe), self-encrypting drive erase (SED drive), power-cut recovery (spare drive), eMMC (not built).
- History — part 4 checklist as of 2026-12-14 (superseded by the line above):
  On the Dell, with the next lab build:
  - [ ] Start-up: NexWipe logo instead of a black screen; note how long until the drive screen. **Failed on build
        30a5eef (2026-12-16):** "prohibited by secure boot policy" (GRUB font from the stick) and three squares
        (Plymouth missing pictures). Fixed in the next build; re-test.
  - [x] Screen fixes: step number right ("step 1 of 4" seen), bar moves, battery line updates when the charger is
        pulled out — confirmed by the owner 2026-12-16 (build 30a5eef).
  - [ ] Erase window fits the screen (method name was cut off with a sideways scrollbar on the Dell, 2026-12-16;
        fixed, checked in Chrome on the Mac); re-check on the Dell.
  - [ ] Drive card: boot-partition and self-encryption notes in plain words (no "exit 136", no "blocked by the system").
  - [ ] **Safety on battery:** charger out → ERASE with a firmware method must be refused ("Plug the laptop into mains
        power…"). Never tried on the real laptop.
  - [ ] **"Show what would happen"** (dry run): lists the steps and the exact command, erases nothing. Skipped on 14 Dec;
        "no" on 16 Dec (likely hidden by the too-wide window; works in Chrome on the Mac). Re-test.
  - [ ] **Result saved to the stick** after a firmware method (diagnostic-log menu entry lists saved results).
  - [ ] **NexWipe SSD method** run once: Format → full random overwrite → Format again → check. Ran 2026-12-16:
        owner reports wipe successful; result photo (level) still to see. Took far longer than expected (random
        overwrite ~15 MB/s vs ~100 MB/s for zeros) — measure step times from the diagnostic log and decide on a fix
        (generate random data while writing; time-left on screen).
  - [x] Merge `eraser-m1-boot-detect` to `main` after the CI build is green — done 2026-12-14 (`693ea68`, fast-forward).
  Deliberately not tested (decided): pulling the power while the drive erases itself (can break the drive; recovery is
  built and unit-tested); "NIST 800-88 Purge + overwrite" (both halves already proven on the Dell).
  Blocked on hardware (part 4 is built for these, close without them; test when the hardware exists): SATA Secure
  Erase / Sanitize and part 2 unlocking (need a SATA laptop), NVMe Sanitize (newer NVMe drive), self-encrypting drive
  erase (SED drive), eMMC (not built).
- **Part 4 proven on the Dell** (2026-12-14, lab build `ffaa4a9`): NIST 800-88 Purge via NVMe Format → **Erased**,
  level "Purge (vendor-dependent)", test marks all gone. Small screen fixes to follow (step label, progress bar during
  test marks, battery line). Untested on real hardware: SATA, Sanitize, self-encrypting drives.
- **Part 4 started** (2026-12-11): design written, awaiting owner OK —
  [`2026-12-11-eraser-m1-part4-firmware-erase-design.md`](../../../superpowers/specs/2026-12-11-eraser-m1-part4-firmware-erase-design.md).
  Part 2 still waits for a SATA laptop.
- **Merged 2026-12-14:** branch `eraser-m1-boot-detect` (parts 2–4) is on `main` (`693ea68`, fast-forward; no migration, no Lovable step).

## Where we were (2026-12-01)
- All owner decisions made ([owner-decisions.md](owner-decisions.md)); AGENTS.md eraser rule applied.
- **Milestone 1, part 1 done** (on `main`, 9a8b0d5): the eraser stick starts the Dell Inspiron 3585 test laptop into the
  graphical page and lists its drive with health and warnings; no erasing. The stick now recognises itself after start-up
  (Dell run 4, 2026-12-01). Evidence: [`eraser/tests/lab/2026-11-30-dell-inspiron-3585.md`](../../../../eraser/tests/lab/2026-11-30-dell-inspiron-3585.md).
  Owner decision 2026-11-30: start-up tests run on the Dell, not on virtual laptops on the owner's Mac.
- **Part 2 (unlocking) built, not yet tested on hardware** (2026-12-01, owner: "do complete 2, will test it anyhow"):
  `eraser/engine/nw_erase/unlock.py` — on the lab image, before a wipe: freeze lock removed by one ~5 s sleep-wake per
  start-up (`rtcwake -m mem`, warns when the laptop only has s2idle; skipped while another drive is being written),
  then HPA (`hdparm -Np<native>`) and DCO (`--dco-restore`, after HPA) removed and the drive size rescanned. Optional
  step: failure leaves a "data may remain" note. Refused through USB adapters. **Needs a SATA laptop with a DISPOSABLE
  drive to test**; the Dell (NVMe) cannot.
- **Part 3 started** (branch `eraser-m1-boot-detect`): overwrite engine `eraser/engine/nw_erase/` — 17 overwrite-only
  standards, bad-sector halving with 3 tries, error limit, NIST-sampling verification, Erased/Not erased rules. Tested on
  virtual disks and in CI on real Linux disks with kernel-made bad sectors. **Not on the stick** (erasing still off).
  Design: [`2026-12-01-eraser-m1-part3-overwrite-engine-design.md`](../../../superpowers/specs/2026-12-01-eraser-m1-part3-overwrite-engine-design.md).
  Since then: resume after a power cut, heat pause, several drives at once, and a **lab image** (built by hand) that
  erases from the laptop screen — only drives on `eraser/image/lab-serials.txt` (ships empty), typed ERASE, pause/cancel
  ([part 3b design](../../../superpowers/specs/2026-12-01-eraser-m1-part3b-lab-erasing-design.md)). The normal image still
  cannot erase. **Still to do in part 3:** first real wipe of a DISPOSABLE drive with the lab stick.
- Lab checks still open: sedutil Pyrite/Ruby/Block SID codes, NVMe boot partitions, NVMe write protection, Chromium
  graphics on other laptops (Intel, other makers), SATA drives.

### Milestone 1 broken into parts
| Part | What | Needs real laptop? |
|---|---|---|
| 1 | Eraser stick boots, graphical screen lists all drives + warnings (no erasing) — **done 2026-11-30** | Tested on the Dell Inspiron 3585 |
| 2 | Unlocking: freeze-lock sleep/wake, HPA/DCO removal — **built 2026-12-01, needs a SATA laptop to test** | Yes (freeze lock only happens on real laptops) |
| 3 | Overwrite engine + NIST Clear + verification + result rules, on virtual disks first — **closed 2026-12-11** (3 real wipes on the Dell) | Virtual first, then a DISPOSABLE drive |
| 4 | Firmware commands (ATA Secure Erase/Sanitize, NVMe Format/Sanitize) + NIST Purge + NexWipe SSD method — **closed 2026-12-16** (NVMe proven on the Dell; SATA/Sanitize/SED need hardware) | Yes, DISPOSABLE drives |
| 5 | Report saved to the stick + independent marker test — **closed 2026-12-21** (marker PASS after erasing pending, next Dell session) | Yes |

## Milestone 1 — First real wipe of a Windows laptop (≈ months 1–3)
Build the V1 rows of:
- 03 Booting (eraser stick boots with Secure Boot)
- 05 Detection
- 07 Removing locks (freeze lock, HPA/DCO first)
- 09 Erasure standards (overwrite engine + firmware commands; NIST Clear, NIST Purge, NexWipe SSD method first)
- 10 Verification, 11 Errors and result
- 13 Report (saved to USB; signing can follow)
**Done when:** a lab laptop's SSD is wiped to Purge level and the independent marker test (step 17, own testing) finds nothing.

## Milestone 2 — Sellable V1 (≈ months 3–6)
V1 rows of:
- 01 Preparation (new "Prepare stick" section + Stick setup page; sticks are written with balenaEtcher)
- 02 BIOS setup help, 04 Screen and settings (graphical screen)
- 06 Process modes (Manual / Semi-automatic / Automatic)
- 08 Erasure settings, all standards in 09
- 13 Signed reports + report library in the app
- 14 Restart/shutdown, 16 Where data may remain (all detection warnings in the report)
- 18 NexWipe integration (new section, migrations)
**Done when:** a company prepares sticks in the new section, technicians wipe Windows laptops without help, signed
reports appear in the app, and `docs/STATUS.md` is updated.

### Milestone 2 broken into parts (owner approved 2026-12-23)
| Part | What | Database change |
|---|---|---|
| 1 (built 2026-12-29, not released) | Company stick: "NexWipe Eraser" section, basic Prepare stick page, networking on the stick, registration, owner/admin approval (two-step sign-in) before it may erase | Yes |
| 2 | Reports in the app: signing, upload with retry (kept on the stick when offline), report library, "Check a report" page, Fetch Certificate, company/customer/technician | Yes |
| 3 | Drive can't be erased: the drive goes to scrap (owner's answer, 2026-12-23) | Yes |
| 4 | Stick settings: manual/semi-automatic/automatic, allowed standards, locked settings, custom fields, save to another stick, restart/shutdown | Probably not |
| 5 | The 9 missing standards, erasure options (step 08), all "data may remain" warnings in the report (step 16) | No |
| 6 | **Dropped (client's answer, 2026-12-29):** no NexWipe Stick Creator; sticks are written with balenaEtcher. The other parts keep their numbers | No |
| 7 | Ready for technicians: BIOS and boot-key help, screen polish, the one Dell session (incl. milestone 1's pending marker check PASS), STATUS.md | No |

- **Moved to milestone 3 (owner approved):** rarely used step 04 screen settings, e.g. 802.1X, VLAN, network share,
  proxy, screensaver. They stay in the plan.
- **For the part 2 design (told to the owner 2026-12-23):** reports wait signed on the stick and are sent when it is next
  online, on any laptop; "N reports not sent yet" on the screen; manual upload of the report file in the app; a certificate
  only after the report arrived, its signature checked and the result is Erased; guide rule "connect every stick at the end
  of the day, don't ship a laptop until the app says Erased". Proposed: a watch-only "Live erasures" page (percentage,
  time left; "Offline, last seen …"), to confirm in that design.
- **SATA drives: overwrite only** on company sticks until a SATA laptop has been tested.

## Milestone 3 — Full Blancco parity for Windows devices (≈ months 6–10)
Rarely used step 04 settings moved from milestone 2 (802.1X, VLAN, network share, proxy, screensaver). Remaining V1 rows: 06 workflows and remote control, 12 hardware tests (all 21), 15 special hardware for Windows devices
(eMMC, hybrid, Surface specifics…), self-encrypting drives/PSID/Block SID/TPM in 07.

## Milestone 4 — Later and V2
"Later" rows (Macs, Chromebooks, servers/RAID, PXE, reimaging) and "V2" rows (independent lab + certification, step 17).

## Owner's working rule: one sub-step at a time
Every part is split into numbered sub-steps (1.1, 1.2, 1.3 …). Only **one** sub-step is done at a time: do it, check it,
tell the owner in plain words what was done and what comes next, then start the next one. Never several at once.

## The loop for every piece of work
1. Claude writes a short design for the piece; the owner approves.
2. Claude builds it on a branch with tests; migrations rehearsed locally with an undo file.
3. The owner tests on lab hardware with Claude's step-by-step checklist.
4. Claude asks before pushing; the handover says whether there is a migration and gives the exact Lovable prompt.
5. The owner applies the migration in Lovable → checks preview → Publish.
6. `docs/STATUS.md` updated with what was tested and what is still unverified.
