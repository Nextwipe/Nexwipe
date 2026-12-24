#!/usr/bin/env bash
# Fails if the eraser image contains storage-destructive tools the engine never needs, or if the engine contains any
# erase/change command string. Usage: verify-image.sh <rootfs-dir> [production|vm-test|lab|company|company-test]
# Only the lab and company images may carry the erase engine (opt/nw-eraser/nw_erase); everything else stays free of erase code.
# Kept on purpose (read forms only, enforced by engine/nw_eraser/allowlist.py): hdparm nvme sedutil-cli mmc smartctl.
set -euo pipefail
fail=0
ROOT="${1:?rootfs directory}"
VARIANT="${2:-production}"
SKIP=()
HERE="$(cd "$(dirname "$0")" && pwd)"
bad() { echo "FORBIDDEN: $*"; fail=1; }
if [[ "$VARIANT" == "lab" || "$VARIANT" == company* ]]; then
  SKIP=(--exclude-dir=nw_erase)
elif [[ -e "$ROOT/opt/nw-eraser/nw_erase" ]]; then
  bad "erase engine (nw_erase) in an image that may not erase"
fi
APP="$ROOT/opt/nw-eraser"; ETC="$ROOT/etc/nw-eraser"; ENGINE_D="$ROOT/etc/systemd/system/nw-engine.service.d"
if [[ "$VARIANT" == company* ]]; then
  # A company image erases only with a permit: company mode on, never a lab list beside it.
  grep -qx 'Environment=NW_MODE=company' "$ENGINE_D/company.conf" 2>/dev/null || bad "company image without company mode"
  [[ -d "$APP/nw_link" ]] || bad "company image without the network service"
  [[ -e "$ETC/lab-serials.txt" || -e "$ENGINE_D/lab.conf" ]] && bad "lab list in a company image"
  if [[ "$VARIANT" == "company" ]]; then   # test parts never leave CI
    python3 "$HERE/servers.py" | cmp -s - "$ETC/servers.json" || bad "servers are not exactly the production addresses"
    cmp -s "$HERE/../engine/nw_eraser/permit_keys.json" "$APP/nw_eraser/permit_keys.json" || bad "permit keys differ from the repository"
    grep -qi 'test' "$APP/nw_eraser/permit_keys.json" && bad "test key in a company image"
    [[ -e "$APP/guest_check.py" || -e "$ROOT/etc/systemd/system/nw-guest-check.service" ]] && bad "CI test program in a company image"
  fi
else
  for f in "$APP/nw_link" "$ETC/servers.json" "$ENGINE_D/company.conf" "$ROOT/etc/systemd/system/nw-link.service"; do
    [[ -e "$f" ]] && bad "company part ${f#"$ROOT"} in a $VARIANT image"
  done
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
[[ $fail -eq 0 ]] && echo "verify-image: OK ${VARIANT} (no erase tools beyond the read-only set; erase commands only in the nw_erase of a lab or company image)"
exit $fail
