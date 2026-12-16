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

## Diagnostic log (image 66e3360, boot with "save diagnostic log")
- The log was saved this time (the nw-diag fix works).
- NW-ERASER is mounted rw for the system (`findmnt`: ext4 rw; kernel "mounted filesystem … r/w"), the stick is not
  write-protected (`lsblk` RO 0), and the lab drop-in (ReadWritePaths=-/var/lib/nweraser) is loaded.
- So the "Read-only file system" error happens inside nw-engine's systemd sandbox (ProtectSystem=strict), not on the
  stick. 978c892 adds a start-up line "results folder …: writable / NOT writable (reason; mount as the engine sees it)"
  to find out exactly why.

## Diagnostic log 2 (image 978c892, empty list, no wipe)
- Start-up check: "results folder /var/lib/nweraser: writable". So the sandbox is fine at start; on the first wipe the
  folder was already unwritable when the job began (progress folder not made). Not reproduced by a plain boot.
- Next build shows, in the wipe's notes, how the folder looks at the moment saving fails (mount options as the engine
  sees them: an "ro" in the filesystem's own options means Linux switched the stick read-only after an error).

## Run 2 wipe (image 714115e)
- First start: "preview · no erasing" (list not read) although the file on the stick was correct; a restart fixed it.
- Wipe: HMG IS5 Lower, 1% check: **Erased**, paused 15.0 min for heat, **no save errors** (progress + result saved).
- Likely common cause of both start-up problems: the stick's sections not mounted in time (10 s device wait,
  mounted once). Fix in next build: 30 s wait, list re-read on every request, "LAB BUILD · test list empty" banner,
  NVMe pause limit = drive's WCTEMP − 3 °C, diagnostic log lists saved results.

## Run 3 wipe (image 23c68dc, 2026-12-11) — PASS, part 3 closed
- Start-up: owner did not report needing a restart (to confirm).
- HMG IS5 Lower, 1% check: **Erased**. "Paused 1.0 min to let the drive cool down" (was 15–19 min with the fixed 65 °C
  limit; the drive's own warning temperature is now used). No "could not be saved" notes: progress + result saved.
- Laptop ran on battery (97%, not on charger) — the wipe was unaffected.

## Run 4: part 4 firmware erase (image ffaa4a9, 2026-12-14) — PASS, part 4 proven on NVMe
- Drive card: "Own erase commands: NVMe Format (user data)" (FNA all-namespaces, no Sanitize, no crypto Format).
- NIST 800-88 Purge, 10% test marks, on charger: red "DO NOT SWITCH OFF" banner during the drive's own erase,
  Pause/Cancel hidden. Result **Erased**, level **Purge (vendor-dependent)** with the maker note; "After NVMe Format
  (user data) the drive reads back as all 0x00". Serial TESTSN00002 unchanged. Drive 75 °C at the end.
- Whole run a few minutes (owner reported; most of it writing the test marks).
- Found, to fix next: (1) step label off by one on NVMe — showed "step 2 of 2: verification" while writing test
  marks (the skipped hidden-area step is counted); (2) no moving bar while test marks are written/checked;
  (3) battery line read once at start-up — showed "4%, not on charger" though the charger was in (the erase start
  check reads power live and was correct; line updated after the scan).

## Run 5: build 30a5eef (2026-12-16) — NexWipe SSD method successful; start-up screen failed
- NexWipe SSD method (Format → full aperiodic random overwrite → Format → check), 10%: owner reports wipe successful
  (result photo with level still to see). Random overwrite very slow: ~35% after ~50 min (~15 MB/s; zeros ran
  ~100 MB/s) — backlog.
- Confirmed: "step 1 of 4" label, moving bar, battery line updates. Not tried: battery refusal. Dry run: "no"
  (erase window wider than the screen; fixed in 568aa13).
- Start-up: GRUB "prohibited by secure boot policy" (font loaded from the stick; Debian's signed GRUB accepts only its
  built-in font) and Plymouth three squares (theme lacked lock/box/entry/bullet pictures → text fallback). Both fixed
  in 568aa13 with a build check; to re-check in the first part 5 Dell session.

## For part 4 (from this test)
- INFO "Could not check NVMe boot partitions (blocked by the system)" and "Could not read self-encrypting drive state:
  exit 136: NVME Security Command Error:16386": make both checks work (firmware erase needs them) and word the notes
  plainly ("this drive does not report self-encryption") instead of raw error codes.
