# eraser/ rules (NexWipe Eraser)

This folder is the only place in the repository allowed to hold erasure code (root `AGENTS.md`). It builds a separate
stick image; the read-only station in `agent-handoff/` never shares code or image with it.

**Erase code lives only in `engine/nw_erase/`, and only the LAB image carries it** (`ND_VARIANT=lab`, built by hand in
CI). The normal image has no erase code at all: `image/verify-image.sh` fails it if `nw_erase` is present or erase
strings appear anywhere in the program; in a lab image it still fails on erase strings outside `nw_erase/`.
`engine/nw_eraser/` (detection, screen server) stays read-only: every command it runs is on `allowlist.py`, all read-only.
A lab image erases only drives whose serial is in `image/lab-serials.txt` (ships empty) — test-lab mode, rule 7 below —
until app approval and signed stick setups exist (milestone 2). Design:
`docs/superpowers/specs/2026-12-01-eraser-m1-part3b-lab-erasing-design.md`.

## Safety rules (from `docs/plans/blancco-replica/before-we-start/safety-rules.md`)
1. **Never the boot stick.** Found by device ancestry and the marker file `/.disk/nexwipe-eraser`; never selectable.
   Any stick labelled `NEXWIPE` is excluded.
2. **Removable media hidden by default** (USB sticks, SD cards); showing them is a company setting.
3. **Two-key start:** technician confirms on the laptop (drive model + serial shown) **and** the app has an authorised
   job for that drive, or the company's signed stick setup explicitly allows offline erasure.
4. **Allow-list of commands**, each bound to a drive the server authorised; anything else is refused and logged.
5. **No pause/cancel during firmware commands**; "Do not power off" on screen; firmware erase refused on low battery.
6. **Dry-run mode** for every operation: prints exactly what it would do, does nothing.
7. **Test-lab mode** in development builds: only drives whose serial is on the lab list can be erased.
8. **Interrupted = not erased.** Power loss, crash or missing heartbeat is never reported as success.
9. **Audit everything:** every command sent to a drive, with time and result, goes into the report's detail log.

## Code rules
- `engine/nw_eraser/vendored/` is a frozen copy of the station's discovery code. Never edit it. To update, re-copy
  deliberately and update `VENDORED.sha256` (`tests/test_vendored.py` enforces this).
- Unknown is never guessed: a value that cannot be read is `{"value": null, "unknown": "<reason>"}`.
- Screen text never says "verified" and never shows unbuilt work as working ("Planned (part N)").
- Tests: `cd eraser && python3 -m unittest discover -s tests`.
