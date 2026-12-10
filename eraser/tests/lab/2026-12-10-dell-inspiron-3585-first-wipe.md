# 2026-12-10 — first real wipe, Dell Inspiron 3585 (owner's spare test laptop)

Image: LAB, commit dd3ee0d (CI run 48496542559), flashed with balenaEtcher (the .img; Etcher's .xz path failed with
"Error starting flasher sidecar process" on the Mac — an Etcher problem, checksum was correct).
Drive: SSD 128GB, NVMe, serial TESTSN00002 (masked), firmware U1006A3, health passed, 1% worn. Windows on it was
disposable (OEM key in firmware, owner reinstalls later).

## Steps
1. Boot with empty test list: looks exactly like the normal stick (no LAB badge) — by design, but confusing. To improve.
2. Owner added the serial to `nexwipe-lab-serials.txt` on the stick (TextEdit on the Mac). Next boot: LAB BUILD badge
   and Erase… button on the SSD. The stick read the file correctly.
3. Erase: HMG IS5 Lower, check 100%, typed ERASE.

## Result: PASS (wipe) — "Erased · HMG IS5 Lower"
- Heat pause worked on real hardware: "Paused 19.0 min to let the drive cool down" (65 °C limit).
- FAIL (saving): "Resume after interruption is off: progress could not be saved (No such file or directory)" and
  "Result could not be saved to the stick (Read-only file system)". The NW-ERASER section stayed read-only even though
  the lab image mounts it rw. Cause unknown yet.
- FAIL (diagnostic log): screen said "Log saved", but no file on the stick. Cause: the new lab-only read-only mount of
  the NEXWIPE section (run-nwstick.mount) made nw-diag's second mount read-only too, and nw-diag did not check the write.
  Fixed in 66e3360 (unmounts it first, checks the write, also logs findmnt/lsblk/dmesg for the read-only question).

## Still open
- Why NW-ERASER is read-only on the lab stick — read the next diagnostic log.
- 65 °C pause limit may be too cautious for NVMe (they run hotter); consider the drive's own warning temperature.
- Show "LAB · list empty" when the lab stick's list is empty.
