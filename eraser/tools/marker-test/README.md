# Marker test — independent proof that an erase left nothing behind

Runs from an **Ubuntu "Try Ubuntu" stick**, never from a NexWipe stick, and uses none of NexWipe's erase code.
Only on **DISPOSABLE lab drives**: `fill` destroys everything on the chosen drive.

1. **Fill** (≈ 25 min on the Dell's 128 GB): boot the laptop from the Ubuntu stick → "Try Ubuntu" → connect to
   Wi-Fi → open Terminal and run:
   ```
   wget https://raw.githubusercontent.com/Nextwipe/Nexwipe/main/eraser/tools/marker-test/marker_test.py
   sudo python3 marker_test.py fill
   ```
   Type the drive's serial number exactly as listed. Photograph the "FILL DONE" screen.
2. **Check that the checker sees them** (≈ 25 min, then PhotoRec): `sudo apt install -y testdisk`, then
   `sudo python3 marker_test.py check` → must say **FAIL** (markers are there). Photograph it.
3. **Erase** with the NexWipe lab stick (the method being tested). Open the Report on screen; later copy
   `reports/` off the stick.
4. **Check again** from the Ubuntu stick (steps 1's `wget` and `apt install` again — Ubuntu forgets them at restart):
   `sudo python3 marker_test.py check` → **PASS** = no marker found on the drive and PhotoRec brought back no file
   holding a marker. Any hit = FAIL, whatever the NexWipe report said. Photograph it.

What it writes: marker blocks (`NWMARK-<run>-…`, 4 KiB each) at the start, the end and 1,000 points across the
drive, then a new partition with files filling 80% of it, every 4 KiB block starting with a marker; next to each
file sit a small real PDF, PNG picture and Word-style (ZIP) file holding markers, so recovery tools have real files
to find. `check` counts any `NWMARK-` from
any run. Only internal drives are offered: USB sticks, removable drives and anything mounted (the Ubuntu stick) never.
