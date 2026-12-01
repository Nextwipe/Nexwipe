# NexWipe Eraser — Milestone 1, part 3: overwrite engine (design)

Date: 2026-12-01 · Status: approved by Claude under the owner's free hand (owner away); owner to review on return.
Plan rows: [overwrite-engine.md](../../plans/blancco-replica/09-erasure-standards/overwrite-engine.md),
[10-verification](../../plans/blancco-replica/10-verification/README.md), [11-errors-and-result](../../plans/blancco-replica/11-errors-and-result/README.md) §11.1–11.2.

## Why part 3 before part 2
Part 2 (freeze lock, HPA/DCO) only matters on SATA drives and no SATA laptop is available (owner, 2026-12-01). Overwriting
works the same on NVMe and SATA and needs no unlocking. Part 2 resumes when a SATA laptop turns up.

## What part 3 builds
A Python package `eraser/engine/nw_overwrite/` that, given a disk (or a file standing in for one), runs a standard's pass
list over **every** block, verifies, and returns **Erased** or **Not erased** with the reason.

| Piece | Does | Plan rows |
|---|---|---|
| `standards.py` | Patterns: 1/3/4-byte fixed, random byte (value recorded), aperiodic random (regenerable from a seed); pass lists for the overwrite-only standards (below), as data | overwrite-engine "Patterns", "Pass list" |
| `wipe.py` | One pass over the whole disk; on a write error halve the block down to one sector, 3 tries at the smallest, count 1 error, keep going; stop at the error limit (default 5). Verification by NIST sampling: disk split into equal sections, 2 pseudo-random blocks read per section to reach the chosen % (default 1%, 100% possible); mismatch or unreadable = read error; final verification can never be removed. `run()` applies result rules R1, R3, R5, R6, R7 | overwrite-engine "How one pass runs", §11.1, 10.1, 10.2, 10.4, 11.2 |

Standards in part 3 (pure overwrite, no firmware step, no hidden-area step): HMG IS5 Lower, HMG IS5 Higher, CESG CPA Higher,
DoD 5220.22-M, DoD 5220.22-M ECE, Bruce Schneier, NAVSOP-5239-26, NCSC-TG-025, AFSSI 5020, U.S. Army AR380-19,
OPNAVINST 5239.1A, NSA 130-1, Peter Gutmann, Aperiodic random, RCMP TSSIT OPS-II, Random byte 3x, BSI-GSK.
Left for later: GB46864 and BSI-2011-VS (pattern definitions unconfirmed), NIST/IEEE/BSI-GS(E)/NexWipe SSD method and
Extended Firmware (need firmware commands or hidden-area removal → part 4).

## Choices (ours, not Blancco's)
- **Python stdlib, not Rust/Go** (the plan's guess). The engine is already Python and overwriting is limited by the drive,
  not the language. Ceiling: if the lab speed test (plan) shows Python well below a drive's rated write speed, move the
  inner loop to a small compiled helper.
- **Block = 1 MiB**, one constant (a tuning knob for the lab). Disk opened with `O_DIRECT` on Linux (bypasses the cache)
  and written with page-aligned buffers; plain files in tests.
- **Aperiodic random** = Python's `random.Random` seeded per block from (run seed, block number). Never repeats across the
  disk, and any block can be regenerated for verification without storing data. Not secret-strength randomness; the
  standards ask for non-repeating data, not encryption. Upgrade path: a stdlib-free cipher stream if a standard's text demands it.
- **Last partial block** (disk size not a multiple of 1 MiB) is written and verified like any other.

## Safety (unchanged rules, plus)
- `nw_overwrite` is **not copied onto the stick** (`build.sh` copies only `engine/nw_eraser`) and `verify-image.sh` keeps
  refusing write-mode opens there. Nothing in part 3 can erase on a laptop. Switching erasing on is a later, separate step
  with the two-key start, boot-stick refusal, lab-list mode and dry run (safety rules 1–7).
- `wipe.py` refuses a path that is not a regular file unless the caller passes `allow_block_device=True`; only the CI test
  uses it, on a loop device it created itself.

## Not in part 3 (planned later)
Pause/cancel buttons, screen and report wiring, SQL re-check of the result (M2, migration), remapped-sector threshold.

## Sub-steps
| # | What | Check |
|---|---|---|
| 3.1 | This design | — |
| 3.2 | `standards.py` | unit tests: every pattern byte-exact, every pass list matches the plan table |
| 3.3 | `wipe.py` writing | unit tests on temp files; fake disk that fails chosen sectors → halving, 3 tries, 1 error each, stop at 5 |
| 3.4 | `wipe.py` verification | an un-erased block is caught at 100%; sampling spreads over every section; mismatch counts as read error |
| 3.5 | `wipe.run` + result rules | every standard runs on a temp file; an independent checker (not the engine) confirms the last pattern |
| 3.6 | CI on real Linux kernel | GitHub Actions: loop device + `dm-error` bad sectors; runs 3.5 against them as root |
| 3.7 | Review + docs (`build-order.md`, plan memory) | — |
| 3.8 | Resume after a power cut (`run(state_path=…)`): progress file saved atomically before each step; the interrupted step restarts; earlier errors carried over; other standard/size starts afresh; BSI-GSK never resumes; if progress can't be saved, resume is off with a note | unit tests simulate a power cut mid-run |
| 3.9 | Heat pause (`run(heat=Heat(temperature))`): temperature read about once a minute while writing; pause at 65 °C, continue at 55 °C (lab knobs); stuck hot 30 min → Not erased; unreadable temperature → keep wiping, noted in the result | fake clock tests |
| 3.10 | Several drives at once (`run_many(jobs, max_parallel=4)`): one worker per drive, own result each, an error on one never changes another, the same disk listed twice is refused | three test disks at once (one with bad sectors); CI: clean + bad real disk at once |
