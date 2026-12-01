# NexWipe Eraser — Milestone 1, part 3b: erasing on a lab stick (design)

Date: 2026-12-01 · Status: owner said "complete MS1 part 3, then part 2" (2026-12-01); owner to review.
Builds on [part 3 engine design](2026-12-01-eraser-m1-part3-overwrite-engine-design.md). Safety rules:
[safety-rules.md](../../plans/blancco-replica/before-we-start/safety-rules.md), `eraser/AGENTS.md`.

## Goal
Put the overwrite engine on a stick so a technician can wipe a **lab** drive from the laptop screen: pick a standard,
confirm, watch progress, pause/cancel, see Erased / Not erased. This is how part 3 gets its first real-drive test.

## Two images, one code base
| | Production image (today's) | Lab image (new, `ND_VARIANT=lab`) |
|---|---|---|
| Erase code (`engine/nw_erase/`) | **not copied** — stick cannot erase | copied |
| Header | "preview · no erasing" | "LAB BUILD · erases only listed test drives" |
| Stick's NW-ERASER section | read-only | read-write (progress files `resume/`, results `results/`) |
| `verify-image.sh` | no erase strings anywhere (unchanged) | erase strings allowed **only** in `nw_erase/`; `nw_eraser/` still clean |
| Built by CI | every push | only on manual run ("Run workflow" → lab) |

The server is the same in both. It offers erasing only when `nw_erase` is importable **and** the lab list is not empty.

## Safety (the two keys for milestone 1)
App approval and signed stick setups do not exist yet (milestone 2). Until then the second key is **test-lab mode**
(safety rule 7): the lab image erases only drives whose serial is in `eraser/image/lab-serials.txt` (one per line).
The file ships empty, so a fresh lab image erases nothing.

A wipe starts only if all of these hold, checked on the engine side (never trusted from the page):
1. The drive is in the latest scan (so never the boot stick, USB sticks or SD cards — the scan already leaves them out).
2. Its serial is on the lab list.
3. Just before opening, the serial is read again through `/dev/disk/by-id/` and still points to the same device.
4. The request carries the typed word `ERASE` (plan 06: confirmation window lists model, serial, size; type ERASE; Yes).
5. The request has the `X-NexWipe: 1` header and JSON body (a plain web form cannot send it) and comes to 127.0.0.1.
6. No other job is running on that drive.
Dry run (rule 6): the same request with `dry_run: true` returns the exact step list and does nothing.

## Pieces
- `engine/nw_erase/` (renamed from `nw_overwrite`; it will also hold part 2 unlocking and part 4 firmware commands):
  `wipe.py` gains a `control` hook — pause waits, cancel stops the job as **Not erased** ("Cancelled by technician").
  `jobs.py`: starts one worker per drive, keeps progress for the screen, heat pause from the drive's smartctl reading,
  progress files in `resume/<serial>.json`, result saved to `results/<serial>-<time>.json`.
- `nw_eraser/server.py`: `GET /api/erase` (enabled?, standards, jobs, interrupted runs) and `POST /api/erase`,
  `POST /api/jobs/<id>/pause|resume|cancel`. Refuses everything when erasing is off.
- Screen: "Erase…" button on lab-listed drives, confirmation window, progress bar, pause/cancel, result.
  Default standard: HMG IS5 Lower (1 pass) until the Prepare stick page sets one (plan 08); verification default 1%.

## Not in 3b
Report file format and signing (part 5), firmware commands (part 4), unlocking (part 2), app approval (milestone 2).

## Added after review (2026-12-01)
- Re-check at start: an `ata-`/`nvme-` by-id link must end in exactly `_<serial>` and point to the device, the device
  must not be removable, USB or MMC, the page must send the serial it showed, and duplicate serials are refused.
  Block devices are opened with `O_EXCL`. Lab image downloads are a separate CI artifact.

## Part 2 (unlocking) on the lab image
`nw_erase/unlock.py`, run by the job before overwriting when "remove hidden areas" is on (default): SATA only; freeze
lock → one shared `rtcwake -m mem -s 5` per start-up (never while another drive is being written); HPA first
(`hdparm -Np<native>`), then DCO (`hdparm --yes-i-know-what-i-am-doing --dco-restore`), because hdparm refuses DCO
restore while an HPA limit is set; then `/sys/class/block/<sd>/device/rescan` so the wipe covers the new size. Every
command is shape-checked and logged into the result. Failure = optional-step note (plan 07 §7.2 #7, plan 11 R4).
Lab image drop-in sets `ProtectKernelTunables=no` (rtcwake and rescan write to /sys).
