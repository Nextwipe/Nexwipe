# NexWipe Eraser — update log

Plain-language record of what changed, for sharing with the client. Newest first. One line per change; technical
detail is in the git history and in `eraser/tests/lab/`. Add a line here with every eraser change.

**Where it stands:** the normal eraser stick starts a laptop and shows its drives with health and warnings; it cannot
erase. A separate **lab stick** erases from the laptop screen, but only test drives whose serial is on its list; it has
wiped a real laptop SSD three times (Erased each time). The full report (part 5), the
drive's own erase commands (part 4) and approval from the NexWipe app (milestone 2) come later.

## 2026-12-29
- **Fixes from the full check (step 1.10):** a company stick now refuses an NVMe drive that is known to have hidden sections, instead of overwriting only the visible part; if the drive does not say, the result carries a note. A new setup file no longer removes a stick's approval before NexWipe has accepted it, and one failed read of the stick no longer costs the approval. Two setup files on one stick are never guessed between. In the app, a wipe that ended is called "Stopped erasing", not "Finished", because it can also be a power cut, and "Erasing" no longer stays on the page after a stick goes silent. The guide says to copy the reports off before a stick is written again.
- **Training guide (step 1.9):** a new page **NexWipe Eraser → Training guide**, printable or saved as PDF: five safety rules, how to make and approve a stick, how to erase a laptop with pictures of the screen, every message and what to do, a 30-minute training plan with ten questions, and a one-page bench card for admins and for technicians. The pictures show example data; real photos follow after the test on a real laptop. Not live yet.
- **Sticks are written with balenaEtcher (client's decision):** no NexWipe program of our own for this.
- **Company stick, image download (step 1.8):** owners and administrators will download the company image from **Prepare stick**; every piece is checked before it is saved. The page says "Not released yet" until an image is released by hand, after the test on a real laptop. The eraser image and the read-only image are kept in separate places and cannot be swapped. Not live yet.

## 2026-12-24
- **Company stick, erasing (step 1.7):** a company stick now erases only with a valid permit: signed by NexWipe, made for that USB stick, not ended, laptop clock right, stick plugged in. It is checked again at every start; a running wipe always finishes. The laptop screen shows the stick's state and what to do next, has a Wi-Fi window and a practice button that erases nothing. SATA drives with a hidden area, or one that cannot be read, are refused. The screen's browser cannot contact anyone on the internet. First company image, tested only in virtual laptops on GitHub; not released.

## 2026-12-23
- **Company sticks, the stick's side (step 1.6):** the stick can now go online by cable or Wi-Fi, register itself, wait for approval, receive and keep its permit, and tell the app when a wipe starts and ends. A copied stick starts again as a new, unapproved one; a blocked stick deletes its permit; a bad network changes nothing. Tested as a program against the test app; not in a stick image yet.
- **Company sticks, app pages (step 1.5):** new pages **Prepare stick** (make a setup file; the Wi-Fi password stays in the browser) and **Sticks** (approve, block, see which laptop is being erased). Marked Preview; the stick image itself is not released yet, so the pages say so. Not live yet.
- **Company sticks, app server part (step 1.4):** the NexWipe app can now register a stick, answer its regular check-ins and sign the 30-day permit. The signing key is a server secret; without it sticks only wait and nothing can erase. Not live yet, and no stick uses it yet.
- **Company sticks, database part (milestone 2, step 1.3):** the database can now keep a company's eraser sticks: registering, approving, blocking, the 30-day permit and the per-company switch (off for everyone). Tested on a local throwaway database only; not yet applied to the live one, and nothing uses it yet.

## 2026-12-21
- Milestone 1 closed. On the test laptop: erase done (Purge, vendor-dependent), report saved to the stick and read
  back on another computer. Still to do on the next visit: the independent check that no planted data survived.
- Marker test: the check now frees memory as it reads the drive and shows "X of Y GB read" every 5 GB; reading
  the whole drive had frozen Ubuntu on the Dell with no sign of progress.

## 2026-12-18
- Marker test: the check no longer runs the recovery tool when markers are already found (the result is FAIL
  anyway); on the Dell it had filled the memory with ~1,500 recovered files and frozen Ubuntu.
- Review fixes: after a restart the report on the stick is rewritten at once to say "Interrupted — not erased";
  laptops without a readable serial number never share a report; the Report button still works after a restart.
  Marker test: never offers a drive that is in use (LVM, encryption, swap) and never says PASS if PhotoRec did not finish.
- New marker test tool (runs from an Ubuntu stick, not part of any NexWipe stick): fills a test drive with
  secret marker words and photo/document-like files, and afterwards reads every byte to prove none survived the erase.
- Lab stick: the visible NEXWIPE part now has a "reports" folder the stick can write its reports into (with a note
  to copy them off before reflashing). The normal stick stays read-only. The diagnostic log lists the reports.
- The lab stick now writes the report automatically when each drive starts and finishes, and the laptop screen
  has a Report button showing it, with where it was saved (or why it could not be). A report problem never stops
  an erase; it is noted on the drive's result.
- The report is saved twice: first to the stick's hidden part (safe if the power is cut), then to a "reports"
  folder you can open on any computer. If the visible copy cannot be saved, the reason is shown instead.
- New erasure report (not on the stick yet): one report per laptop with every drive, its method, result, level
  reached and steps; a drive cut off by a restart or power cut shows "Interrupted — not erased"; lab reports are
  stamped "TEST REPORT — lab stick, not for customers".

## 2026-12-16
- Each erase result now records the clock time it started and finished, and when every step ended (for the
  report coming in part 5).
- Fixed the stick build, which had stopped since the start-up screen fix: its check asked for a picture the
  standard Debian loader does not have (and does not need).
- Smaller stick image: the visible NEXWIPE section is now sized to its contents (about 0.8 GB instead of a fixed
  2 GB that was mostly empty), so writing and checking a stick takes less time. A lab build now builds only the
  lab image.
- **NexWipe SSD method ran on the Dell for the first time: wipe successful.** It took much longer than expected (the
  full random overwrite on this cheap drive), to be measured and improved.
- Fixed the start-up screen, which did not work on the Dell: Secure Boot refused the font the stick loaded ("prohibited
  by secure boot policy"), so the logo was skipped, and the loader showed three squares because some of its standard
  pictures were missing. The build now stops if any of them is missing.
- Fixed the erase window being wider than the screen (the method name was cut off); the check is now set to at
  least 10% automatically for methods where the drive erases itself.

## 2026-12-14
- **Start-up screen instead of a black screen:** right after choosing the USB stick the laptop shows the NexWipe logo
  and "Starting…", then the logo with a spinning loader and "this takes 1–3 minutes, do not remove the stick" until
  the drive screen appears. The hidden start-up menu wait is 2 seconds instead of 5. The backup start-up options
  (safe graphics, start-up messages, diagnostic log) stay plain, in case a laptop cannot show the logo screen.
- Fixed the three screen problems from the Dell test: the step number is right on NVMe drives (it said "step 2 of 2:
  verification" while still writing test marks), the bar now moves while test marks are written and checked, and the
  battery line refreshes every 10 seconds instead of keeping the start-up reading.
- **First real self-erase on the Dell: Erased, level Purge (vendor-dependent).** NIST 800-88 Purge made the Dell's
  NVMe drive erase itself (NVMe Format); every test mark was gone and the drive read back as all zeros. Three small
  screen problems found, to be fixed next: the step number was one too high, the bar did not move while test marks
  were written, and the battery line showed an old reading.

## 2026-12-11
- When a SATA drive cannot be erased (hidden area stuck, drive frozen, temporary password left), the result now lists
  **what to try next** in plain words: restart and erase again, turn on deeper sleep in BIOS, erase it on its own, try
  another computer, and finally set it aside for the company's decision (for example physical destruction).
- Safety review of part 4 before the Dell test; ten problems found and fixed. The important ones: a drive whose hidden
  area could not be removed could still have been called Erased; the laptop could have been put to sleep while
  another drive was erasing itself; an SSD that does not report its spin speed could have been rated Purge instead of
  Clear; NVMe Format now keeps the drive's sector size; the temporary password is always named if it may still be set.
- Lab stick screen: the **Purge methods and the NexWipe SSD method** can now be chosen for a test drive. Only methods
  the drive can actually run are offered. While the drive erases itself a red "Do not switch off" banner shows and
  Pause/Cancel are switched off; the laptop must be plugged in. A "Show what would happen" button lists the exact steps
  and command without erasing anything. The result shows the level reached. After a power cut the drive's card says so
  and the next erase first cleans up (for SATA drives: removes the temporary password).
- Clearer drive notes: the eraser now checks NVMe **boot partitions** and **self-encrypting drive** state in a way
  that works with Secure Boot on (the Dell showed "blocked by the system" and "exit 136" before). If a check still
  fails, the note says so in plain words. To be confirmed on the Dell.
- Lab stick: the **Purge methods** (NIST 800-88 Purge, NIST 800-88, NIST Clear, NIST r2 Purge, IEEE 2883 Purge,
  Sanitize Crypto) and the **NexWipe SSD method** are built. Before the drive erases itself, the stick hides test marks
  on at least 10% of it; afterwards every mark must be gone and the drive must still have the same serial number and
  size. The result states the level actually reached, e.g. "Purge (vendor-dependent)" when only NVMe Format was
  available. Tested on a pretend drive; not yet on the screen.
- Lab stick: the commands that make a **SATA drive erase itself** (Secure Erase, Enhanced Secure Erase, Sanitize) are
  written and tested on a pretend drive. Secure Erase uses a temporary password, `NexWipe`, which is always removed
  afterwards; if it ever cannot be removed, the result says so and names it. **Not yet tested on a real SATA drive.**
- Lab stick: the commands that make an **NVMe drive erase itself** (Format and Sanitize) are written and tested on a
  pretend drive. They refuse a drive with extra sections nobody asked to erase, and stop with a plain reason if the drive
  takes too long. They cannot be started from the screen yet.
- Each drive's card now shows which **built-in erase commands** the drive has (for example "NVMe Format (user data)").
  This only reads the drive; it is the first step of part 4 (the drive erasing itself).
- **Third real wipe on the Dell: Erased**, result saved, and the heat pause
  dropped from 15–19 minutes to 1 minute. The overwrite wiping (part 3) is finished and proven on a real laptop.

## 2026-12-10
- **Second real wipe on the Dell: Erased, and the result and progress were saved to the stick this time.**
- Lab stick start-up made more reliable: it waits longer for its own stick at start-up and keeps re-reading the test
  list, so a slow start no longer leaves it unable to erase (once it needed a restart). When the list is empty or
  unreadable it now says so ("LAB BUILD · test list empty") instead of looking like the normal stick.
- Heat pause for NVMe drives now uses the drive's own warning temperature (just under it) instead of a fixed 65 °C,
  so wipes no longer stop for heat the drive itself considers normal (the Dell's drive paused 15–19 minutes per wipe).
- The diagnostic log now also lists the results saved on the stick.
- **First real wipe on the Dell Inspiron 3585 test laptop (128 GB NVMe SSD): Erased.** HMG IS5 Lower with the whole
  drive read back afterwards. The drive got hot, so the wipe paused itself for 19 minutes and then finished.
- Found in that test, being fixed: the lab stick could not save its progress (for resuming after a power cut) or
  its result to the stick. The wipe itself was not affected.
- Fixed: on the lab stick the "save diagnostic log" option said the log was saved when it was not.
- Lab stick: the list of test drives it may erase is now a text file on the stick itself
  (`nexwipe-lab-serials.txt`, visible on a Mac or Windows PC). The technician adds a drive's serial there; serial
  numbers are never stored in the code. The stick only reads this file, it never changes it.

## 2026-12-01
- Unlocking for SATA drives (built, **not yet tested on a real SATA laptop**): before wiping, the lab stick finds hidden
  areas (HPA, DCO) and removes them so the whole drive gets wiped; if the laptop has "frozen" the drive, it first puts
  the laptop to sleep for about 5 seconds and wakes it (the screen goes black briefly). If unlocking fails the wipe
  still runs and the result says data may remain in the hidden area. Not done through USB adapters.
- Safety fixes from an independent review of the lab stick: the drive is re-identified by its exact serial number just
  before wiping (a different drive in the same slot is refused), USB/removable devices are refused again at start,
  two drives with the same serial are refused, the drive is opened exclusively, and the lab image download has its
  own name so it cannot be confused with the normal one.
- New lab stick (built only on request): erase from the laptop screen — choose a standard, see every step, type ERASE
  to confirm, watch progress, pause, resume or cancel (cancel = "Not erased"), see Erased / Not erased. It erases only
  drives on its test list, re-checks the drive's serial just before starting, and never offers the stick itself or
  USB/SD devices. Results and resume progress are saved on the stick. The normal stick is unchanged and cannot erase.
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
