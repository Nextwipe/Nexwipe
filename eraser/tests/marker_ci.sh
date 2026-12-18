#!/usr/bin/env bash
# CI only (GitHub Linux machine, as root): runs the marker test for real on a 1 GiB file posing as a disk (loop device).
# fill -> check must FAIL (proves the checker and PhotoRec see the markers) -> zero the disk -> check must PASS.
# The loop-only test switch (NWMARK_ALLOW_LOOP) is set here and nowhere else; it never accepts a real disk.
set -euo pipefail
TOOL="$(cd "$(dirname "$0")/../tools/marker-test" && pwd)/marker_test.py"
IMG="$(mktemp -d)/disk.img"
truncate -s 1G "$IMG"
DEV="$(losetup -fP --show "$IMG")"
trap 'losetup -d "$DEV" 2>/dev/null || true; rm -f "$IMG"' EXIT
export NWMARK_ALLOW_LOOP=1 NWMARK_SERIAL="$(basename "$DEV")" HOME=/root

python3 "$TOOL" fill | tail -3

# PhotoRec is forced here (test switch) to prove its command line; on a real filled drive it is skipped.
set +e; NWMARK_FORCE_PHOTOREC=1 python3 "$TOOL" check | tee /tmp/check1.txt; rc=$?; set -e
[[ $rc -eq 1 ]] || { echo "MARKER CI: check after fill should FAIL (exit 1), got $rc"; exit 1; }
grep -Eq "markers found on the drive: [1-9]" /tmp/check1.txt || { echo "MARKER CI: no markers seen after fill"; exit 1; }
grep -Eq "files PhotoRec brought back that hold markers: [1-9]" /tmp/check1.txt \
  || { echo "MARKER CI: PhotoRec recovered no marked file after fill (command line wrong?)"; exit 1; }

dd if=/dev/zero of="$DEV" bs=4M oflag=direct status=none || true   # stands in for the erase; ends at the device end
python3 "$TOOL" check | tee /tmp/check2.txt
grep -q "RESULT: PASS" /tmp/check2.txt
echo "MARKER CI: OK (FAIL before the wipe, PASS after)"
