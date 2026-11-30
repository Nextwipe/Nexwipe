#!/usr/bin/env bash
# Fails if the eraser image contains storage-destructive tools the engine never needs, or if the engine contains any
# erase/change command string. Part 1 has no erase code at all. Usage: verify-image.sh <rootfs-dir>
# Kept on purpose (read forms only, enforced by engine/nw_eraser/allowlist.py): hdparm nvme sedutil-cli mmc smartctl.
set -euo pipefail
ROOT="${1:?rootfs directory}"
fail=0
for t in blkdiscard blkzone fstrim wipefs mkfs mke2fs mkswap fdisk sfdisk cfdisk sgdisk parted debugfs badblocks dd shred \
         cryptsetup sg_sanitize sg_format sg_raw sg_write_same; do
  for d in usr/bin usr/sbin bin sbin usr/local/bin usr/local/sbin; do
    if [[ -e "$ROOT/$d/$t" ]]; then echo "FORBIDDEN: /$d/$t"; fail=1; fi
  done
done
for d in usr/sbin sbin; do
  if compgen -G "$ROOT/$d/mkfs.*" >/dev/null; then echo "FORBIDDEN: /$d/mkfs.* present"; fail=1; fi
done
if grep -rEn -- '--security-(erase|set-pass|disable|unlock)|--sanitize-|--dco-(restore|freeze|setmax)|--yes-i-know|"format"|"sanitize"|create-ns|delete-ns|attach-ns|detach-ns|set-feature|write-zeroes|revertTPer|PSIDrevert|initialSetup|O_WRONLY|O_RDWR|O_DIRECT|BLKDISCARD|BLKSECDISCARD|shell=True' \
     "$ROOT/opt/nw-eraser"; then
  echo "FORBIDDEN: erase or change command strings in the eraser program"; fail=1
fi
[[ $fail -eq 0 ]] && echo "verify-image: OK (no erase tools beyond the read-only set; eraser program has no erase commands)"
exit $fail
