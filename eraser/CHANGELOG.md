# NexWipe Eraser — update log

Plain-language record of what changed, for sharing with the client. Newest first. One line per change; technical
detail is in the git history and in `eraser/tests/lab/`. Add a line here with every eraser change.

**Where it stands:** the eraser stick starts a laptop and shows its drives with health and warnings. The wiping
engine is built and tested on test disks, but it is **not on the stick yet** — the stick cannot erase anything until
the safety locks, the report and real-drive tests are done.

## 2026-12-01
- Wiping engine can wipe several drives at the same time (for desktops with 2–4 drives); a problem on one drive never
  affects another drive's result.
- Wiping pauses when a drive gets too hot (65 °C) and continues once it cools (55 °C); a drive that stays hot for
  30 minutes is reported "Not erased" instead of waiting forever.
- A wipe interrupted by a power cut can continue from the step it was on instead of starting again; problems found
  before the power cut are never forgotten.
- New wiping engine (on test disks only): writes over every part of a drive with 17 recognised erasure standards
  (from 1-pass HMG Lower to 35-pass Gutmann), skips and reports damaged spots, then reads the drive back to check the
  old data is gone. Result is only ever "Erased" or "Not erased". Tested on real Linux disks with damaged spots.
- Fixed: the stick did not recognise itself after start-up ("Could not tell which stick NexWipe started from").
  Confirmed fixed on the Dell Inspiron 3585 test laptop.
- Unlocking (freeze lock, hidden areas) paused: it applies only to SATA drives and no SATA test laptop is available yet.

## 2026-11-30
- First real start-up test on a Dell Inspiron 3585: the stick starts the laptop (Secure Boot on), shows a full-screen
  page with the laptop's details and its drive (model, size, health, wear, temperature) and hides the USB stick.
- Fixed: the full-screen page did not appear on the Dell (a plain-text screen showed instead).
- Fixed: a false "hidden area" warning on drives read through USB adapters.
- Added: "save diagnostic log" start-up option, so problems on a laptop can be investigated.
- Drive detection covers SATA, NVMe and eMMC drives, self-encrypting drives, and SD cards (hidden like USB sticks).

## 2026-11-27
- Research of Blancco Drive Eraser (manuals and knowledge base) and an item-by-item plan to match it (steps 00–18).
- Eraser project started with its safety rules (never the boot stick, two-key start, nothing reported "Erased"
  unless fully done and checked).
