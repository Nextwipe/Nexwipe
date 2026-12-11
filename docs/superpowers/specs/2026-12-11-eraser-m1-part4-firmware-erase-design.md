# NexWipe Eraser — Milestone 1, part 4: the drive's own erase commands (design)

Date: 2026-12-11 · Status: written for owner review (step 4.1).
Builds on: [part 3 engine](2026-12-01-eraser-m1-part3-overwrite-engine-design.md),
[part 3b lab erasing](2026-12-01-eraser-m1-part3b-lab-erasing-design.md). Source of truth for commands and chains:
[plan 09 firmware-commands.md](../../plans/blancco-replica/09-erasure-standards/firmware-commands.md), §9.4–9.6 of
[plan 09 README](../../plans/blancco-replica/09-erasure-standards/README.md), [plan 10](../../plans/blancco-replica/10-verification/),
result rules R1–R9 in [plan 11](../../plans/blancco-replica/11-errors-and-result/). Safety:
[safety-rules.md](../../plans/blancco-replica/before-we-start/safety-rules.md).

## Why
Overwriting (part 3) writes from outside the drive. On SSDs and NVMe drives that cannot reach the spare flash cells the
drive keeps hidden, so it can only reach NIST **Clear**. NIST **Purge**, the level resellers' customers ask for, needs the
drive's own built-in erase commands. Part 4 adds them, exactly as the plan lists them: same commands, same fallback
order, and the report states the level actually reached.

## Goals
- Find out, read-only, which built-in erase commands each drive supports, and show it on the screen.
- Run those commands on the **lab image only**, on lab-listed drives only, with every part 3b safety check.
- Offer these methods (each listed for a drive only if the drive can do it):

| Method | NVMe chain (→ = "if not supported, try the next") | SATA chain | Afterwards |
|---|---|---|---|
| NIST 800-88 Purge | NF(UDE) → Sanitize BE → TCG CE → NF(CE) → Sanitize CE → Sanitize OW | SSD: Sanitize BE → TCG CE → Sanitize CE · HDD: TCG CE → Sanitize CE → Sanitize OW → ESE → SE | verify ≥10% |
| NIST 800-88 (Purge + overwrite) | same as Purge | same as Purge | full 0x00 overwrite, verify |
| NIST 800-88 Clear | — (overwrite only, as today) | SSD: SE, then overwrite | verify ≥10% |
| NIST 800-88 r2 Purge | Sanitize CE → Sanitize BE → Sanitize OW → TCG CE | TCG CE → Sanitize CE → Sanitize BE → Sanitize OW → ESE | verify ≥10% |
| IEEE 2883-2022 Purge | Sanitize CE → Sanitize BE → Sanitize OW → TCG CE → NF(CE) | as NIST r2 Purge | verify ≥10% |
| Sanitize Cryptographic Erasure | Sanitize CE | Sanitize CE | verify (marker method) |
| NexWipe SSD method | hidden areas → Sanitize BE → Sanitize CE → TCG CE → NF(CE) → NF(UDE) → one aperiodic random overwrite → same chain again → verify ≥10% | same | — |

(Names: NF = NVMe Format, UDE = user data erase, CE = crypto erase, BE = block erase, OW = the drive overwrites itself,
SE/ESE = ATA (Enhanced) Secure Erase, TCG CE = self-encrypting drive key change.)

## Not goals (this part)
- eMMC: today's safety check refuses every `mmc` device, because SD card readers look the same. eMMC waits for a lab
  laptop with eMMC and its own way to tell internal eMMC from a card reader.
- GB46864, BSI, Firmware Based Erasure, IEEE/NIST r2 **Clear**, TCG Cryptographic Erasure as a standalone method:
  they reuse the same commands and come later.
- Running TCG CE at all (see "Checking the result"): it counts as "not supported" until an Opal lab drive proves it.
  Detection still shows the drive's self-encryption state (step 4.6).
- HMB/CMB clearing (plan "where data may remain") and the company's "untick commands" setting (needs the Prepare stick page).
- SCSI/SAS (Later).

## Anti-goals (would be a failure even if it works)
- Ever reporting Erased after a command that failed, timed out, was interrupted, or whose result was not verified.
- Claiming Purge when only Clear was reached, or not saying when Purge depends on the drive maker.
- Leaving a SATA drive locked with our temporary password without telling the technician what it is.
- Any of these commands reachable on the production image or from `nw_eraser/`.

## Approaches considered
1. **Call the standard tools (hdparm, nvme-cli, sedutil-cli) with exact, allow-listed shapes.** Chosen. These tools are
   already on the stick (read forms), their output is readable in the log, and the plan's commands are written in them.
2. Send the raw commands ourselves from Python (ioctls). More control over timeouts, but we would re-create years of
   tool fixes for odd drives. Kept only for small reads where the tool fails (as `nvme_pause_at` already does).
3. Run a ready-made wipe program (e.g. nwipe). Rejected: it decides the chain and wording itself, so the result could
   not match the plan's rules or levels.

## Design
### Support check (read-only, also on the production image) — step 4.2
`nw_eraser` adds a `firmware_support` block to each drive, from readings the scan already takes:
- NVMe (`nvme id-ctrl`): Format supported (OACS bit 1); crypto Format (FNA bit 2); whether Format hits all namespaces
  (FNA bit 0/1); Sanitize BE/CE/OW (SANICAP bits 1/0/2). Dell Inspiron 3585 today: OACS=7, FNA=1, SANICAP=0 → only
  NF(UDE).
- SATA (`hdparm -I`): Security supported / enabled / locked / frozen, Enhanced erase supported, both time estimates;
  Sanitize feature set with BLOCK_ERASE_EXT / CRYPTO_SCRAMBLE_EXT / OVERWRITE_EXT.
- TCG (step 4.6): Opal present and still on factory password.
Each value keeps the existing `v(value, source)` / `unknown(reason)` form. Unknown never counts as supported.

### Running the commands — `nw_erase/firmware.py` (lab image only) — steps 4.3, 4.4
- One table per interface: command name → support test → exact argv → how to wait → plain failure message (plan list,
  e.g. "Drive's sanitize block erase failed").
- Its own allow-list (shape-checked like `allowlist.py`), living in `nw_erase/` so the production image's
  `verify-image.sh` check that `nw_eraser/` holds no erase strings still holds.
- Chain walker: skip unsupported commands, run the first supported one, record which. If it fails, the step fails
  (no "try the next one after a failure": a half-run erase command can leave the drive in an unknown state; the plan's →
  means "not supported", plan §9.2). No supported command → the step fails → Not erased.
- Waiting: NVMe Sanitize and SATA Sanitize are polled (`nvme sanitize-log`, `hdparm --sanitize-status`) every few
  seconds for progress; NVMe Format and ATA Secure Erase block until done. Time limit = the drive's own estimate
  (hdparm minutes, sanitize-log estimate) × 2 + 10 min; NVMe Format has no estimate → 60 min (a tuning knob).
  Over the limit = fail.
- SATA Secure Erase: temporary password `NexWipe`. Afterwards re-read `hdparm -I`; if security is still enabled, run
  `--security-disable NexWipe` once. If that fails: Not erased, and the screen and result say "Drive is locked with
  password NexWipe".
- SATA "frozen": run part 2's sleep-wake once, then re-check; still frozen → those commands are "not supported now".
- NVMe Format and Sanitize act on the whole controller (and Format often on every namespace, FNA bit 0). Refuse unless
  every namespace on that controller is a drive the job was allowed to erase.
- During a firmware command: pause and cancel are off, the screen shows "Do not switch off or unplug — the drive is
  erasing itself". Start is refused when the laptop is on battery (`/sys/class/power_supply/*/online` shows no mains).
- Every command goes into the result's step list: name, exact command, start, end, exit code, first error line.

### Checking the result — step 4.5
- After a firmware step the drive must still answer with the same serial and size (R8); otherwise Not erased.
- Before every firmware step, write marker blocks (random data, at pseudo-random places, kept in memory) — plan 10 §10.5.
- After it: read samples (the method's minimum, ≥10% for the NIST/IEEE Purge family). Pass if every sample shows one
  repeated pattern (commonly all 0x00 or 0xFF, learned from the first sample) and no marker survived. If samples are not
  one pattern (some drives return random-looking data), pass only if every marker is gone. Unreadable sector → Not erased (R5).
- NexWipe SSD method: the aperiodic overwrite between the two firmware runs is regenerated from its seed, so verification
  also checks no sampled block still holds it.
- Level reached (R9), one table the code and tests follow (only when the step succeeded **and** verification passed;
  otherwise level "none"):

| Command that succeeded | Level | Note on the report |
|---|---|---|
| Sanitize BE / CE / OW, NF(CE), TCG CE | Purge | — |
| NF(UDE) (any method) | Purge (vendor-dependent) | "Purge used NVMe Format, whose strength is set by the drive maker; confirm with the maker" (plan §9.4, §9.5) |
| ESE or SE on a hard disk (NIST Purge HDD chain) | Purge | — |
| SE on an SSD (NIST Clear) | Clear | "Drive supports only Secure Erase" (plan §9.5) |
| Overwrite only (part 3 standards) | Clear | flash drives also get "Flash drive erased with a Clear-level standard" (plan §9.5) |
  NIST 800-88 (Purge + overwrite) gets the level of its firmware step. Our call: the vendor-dependent note applies to
  NF(UDE) under every method, not only IEEE 2883 — the plan's SSD-method rule, applied everywhere so we never overclaim.
  So step 4.8 on the Dell expects "Erased, Purge (vendor-dependent)".
- Hidden areas (SATA only; NVMe has none): under every method in this part, HPA/DCO removal is a **mandatory** step
  (plan §9.4 lists it as step 1; R2). If it fails, the drive is Not erased with the reason. (Part 3's overwrite standards
  keep it optional, as today.) AMA and depopulated storage elements are not handled yet: SATA results say "Newer hidden
  areas (AMA) and disabled storage areas were not checked" until part 2's lab work adds them.
- Power cut or engine crash during a firmware step: before sending the command, the job saves
  `inflight/<serial>.json` (command, time) on the stick. At start-up any such file is shown on the drive's card:
  "Power was lost while this drive was erasing itself. Result: Not erased. Start the erase again." plus, for SATA Secure
  Erase, "The drive may be locked with password NexWipe — starting the erase again unlocks it first", and for NVMe
  Sanitize the drive's own sanitize status (it restarts by itself; a failed sanitize is shown as such). The next job on
  that drive unlocks with `NexWipe` (SATA) or waits for the drive's own sanitize to finish (NVMe) before its chain.
  Nothing is unlocked automatically outside a job. The file is removed when that drive's next job ends.
- TCG CE: part 4 keeps it in the chains but always counts it as **not supported** — whether `sedutil-cli --revertTPer`
  on a never-activated drive really changes the key differs by maker, and no Opal lab drive exists to prove it. It is
  switched on later, once a lab drive shows markers gone after it.

### Screen and jobs — step 4.7
- Method picker lists the overwrite standards plus the methods above that this drive supports, each marked "includes
  the drive's own erase command". Default stays HMG IS5 Lower.
- `jobs.py` runs a method as a list of steps (`unlock`, `markers`, `firmware <chain>`, `write <pattern>`, `verify`),
  reusing `wipe.py` for writes and verification.
- Dry run shows the exact chain the drive would get and which command would run.
- CHANGELOG line, CI lab build.

### Two INFO notes from the Dell — step 4.6
- "Could not check NVMe boot partitions (blocked by the system)": Secure Boot locks direct register reads. Read the same
  answer another way the system allows (to confirm on the Dell: the Boot Partition log page through `nvme get-log`),
  and word the outcome plainly ("This drive has no boot partitions" / "… has boot partitions; they are not erased").
- "Could not read self-encrypting drive state: exit 136": exit 136 means `sedutil-cli` itself crashed. For NVMe, read
  the self-encryption feature list directly (`nvme security-recv`, Level 0 Discovery; Dell OACS bit 0 says it is
  supported) and keep `sedutil-cli` for SATA. Confirm on the Dell.

## Testing
- Unit tests with a fake command runner for every chain, skip, failure, timeout, password clean-up and level rule;
  real Dell readings in `tests/fixtures/real/` for the support check.
- CI: the existing loop-device kernel check can't run firmware commands; tests stay fake-runner there.
- Step 4.8 on the Dell: NIST 800-88 Purge on its own NVMe (runs NF(UDE)), expect Erased + Purge (vendor-dependent). SATA, Sanitize and
  TCG paths stay "built, not yet tested on hardware" until a lab drive with them exists — said so in STATUS and CHANGELOG.

## Builder's calls (not owner decisions)
Module layout, polling interval, how the step list is stored, exact wording of new notes (plain language, no jargon).
