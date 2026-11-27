# eraser/ rules (NexWipe Eraser)

This folder is the only place in the repository allowed to hold erasure code (root `AGENTS.md`). It builds a separate
stick image; the read-only station in `agent-handoff/` never shares code or image with it.

**Part 1 (current, preview) contains no erase code at all.** Every command the engine runs must be on
`engine/nw_eraser/allowlist.py`, and every shape there is read-only. `image/verify-image.sh` fails the build if erase
strings appear anywhere in the engine.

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
