#!/usr/bin/env bash
# Fails if the eraser image contains storage-destructive tools the engine never needs, or if the engine contains any
# erase/change command string. Usage: verify-image.sh <rootfs-dir> [production|vm-test|lab]
# Only the lab image may carry the erase engine (opt/nw-eraser/nw_erase); everything else stays free of erase code.
# Kept on purpose (read forms only, enforced by engine/nw_eraser/allowlist.py): hdparm nvme sedutil-cli mmc smartctl.
set -euo pipefail
fail=0
ROOT="${1:?rootfs directory}"
VARIANT="${2:-production}"
SKIP=()
if [[ "$VARIANT" == "lab" ]]; then
  SKIP=(--exclude-dir=nw_erase)
elif [[ -e "$ROOT/opt/nw-eraser/nw_erase" ]]; then
  echo "FORBIDDEN: erase engine (nw_erase) in a non-lab image"; fail=1
fi
for t in blkdiscard blkzone fstrim wipefs mkfs mke2fs mkswap fdisk sfdisk cfdisk sgdisk parted debugfs badblocks dd shred \
         cryptsetup sg_sanitize sg_format sg_raw sg_write_same; do
  for d in usr/bin usr/sbin bin sbin usr/local/bin usr/local/sbin; do
    if [[ -e "$ROOT/$d/$t" ]]; then echo "FORBIDDEN: /$d/$t"; fail=1; fi
  done
done
for d in usr/sbin sbin; do
  if compgen -G "$ROOT/$d/mkfs.*" >/dev/null; then echo "FORBIDDEN: /$d/mkfs.* present"; fail=1; fi
done
if grep -rEn ${SKIP[@]+"${SKIP[@]}"} -- '--security-(erase|set-pass|disable|unlock)|--sanitize-|--dco-(restore|freeze|setmax)|--yes-i-know|"format"|"sanitize"|create-ns|delete-ns|attach-ns|detach-ns|set-feature|write-zeroes|revertTPer|PSIDrevert|initialSetup|O_WRONLY|O_RDWR|O_DIRECT|BLKDISCARD|BLKSECDISCARD|shell=True' \
     "$ROOT/opt/nw-eraser"; then
  echo "FORBIDDEN: erase or change command strings in the eraser program"; fail=1
fi
[[ $fail -eq 0 ]] && echo "verify-image: OK ${VARIANT} (no erase tools beyond the read-only set; erase commands only in a lab image's nw_erase)"
exit $fail
