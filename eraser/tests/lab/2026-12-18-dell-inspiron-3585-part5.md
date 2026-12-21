# Part 5 Dell session — Dell Inspiron 3585 (NVMe 128 GB, serial TESTSN…4950), 2026-12-18 / 2026-12-21

Lab image `964af44` (0.1.0-preview-lab), HP 31 GB stick. Photos IMG_3753–3770 kept by the owner (not in git: serials).

| Step | What | Result |
|---|---|---|
| A | Logo start-up, drive card notes, erase window, dry run, battery refusal | PASS (all five) |
| B | Marker fill from Ubuntu 24.04.5 "Try" (run `c153ecbe`: 1428 files, 100.3 GB + 1001 raw spots) | Done |
| B | Marker check before erasing | FAIL as expected: markers on the drive; PhotoRec recovered ~1,500 files before /tmp (RAM) filled and Ubuntu froze → fixed (PhotoRec skipped when markers found, 2d5339f) |
| C | NIST 800-88 Purge, check 10%, charger in | **Erased**, level **Purge (vendor-dependent)**; NVMe Format 08:49:22→08:53:18, read-back 330 s, 0 write / 0 read errors |
| C | Report saved to the stick | HTML + JSON in `reports/` on NEXWIPE; copied off byte-identical on the Mac (kept privately) |
| D | Independent marker check after erasing | **Not done (pending).** Whole-drive read through the page cache froze live Ubuntu (2026-12-21) → fixed (cache dropped per read + progress, 2e6501e). Owner decision 2026-12-21: close milestone 1 now; run this check in the next Dell session |
