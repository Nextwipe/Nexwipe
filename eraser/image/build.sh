#!/usr/bin/env bash
# NexWipe Eraser (preview, detection only - no erasing) USB image builder.
# A separate image from the read-only station (agent-handoff/usb-image/), never shared (root AGENTS.md).
#
# Produces build/nexwipe-eraser-preview-<version>-<variant>.img: a GPT disk image with
#   p1  NEXWIPE FAT32 (Microsoft basic data; UEFI boots \EFI\BOOT\BOOTX64.EFI): signed shim + signed GRUB + Debian
#       kernel/initrd + live/filesystem.squashfs; marker /.disk/nexwipe-eraser
#   p2  NW-ERASER ext4 (hidden, no drive letter; for reports in later parts)
# On start-up the system loads into memory, nw-engine reads the drives, and the laptop screen shows them full-screen
# (Chromium kiosk under cage), or a text screen if graphics fail.
#
# Requirements (Debian 13 / Ubuntu 24.04 host, run as root):
#   apt install debootstrap squashfs-tools gdisk dosfstools mtools e2fsprogs
# Usage:
#   sudo ./build.sh                     # production preview image
#   sudo ND_VARIANT=vm-test ./build.sh  # QEMU test: engine messages also on the serial port
#   sudo ND_VARIANT=lab ./build.sh      # LAB image: can erase, but only drives listed in lab-serials.txt
#   sudo ND_VARIANT=company ./build.sh  # company image: can erase, but only with a valid permit from the NexWipe app
#   sudo ND_VARIANT=company-test ND_TEST_KEYS=<public keys .json> ND_TEST_SERVER=http://10.0.2.2:8100 ./build.sh
#                                       # CI only, never released: company image with a test key and a test server
#   sudo ROOTFS_READY=1 ./build.sh      # reuse build/rootfs (skip debootstrap/apt); same variant only
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENGINE_SRC="$(cd "$HERE/../engine" && pwd)"
SCREEN_SRC="$(cd "$HERE/../screen" && pwd)"
SNAPSHOT="${SNAPSHOT:-20260913T000000Z}"
SUITE="${SUITE:-trixie}"
MIRROR="https://snapshot.debian.org/archive/debian/${SNAPSHOT}/"
SEC_MIRROR="https://snapshot.debian.org/archive/debian-security/${SNAPSHOT}/"
VERSION="$(python3 -c "import sys; sys.path.insert(0,'$ENGINE_SRC'); import nw_eraser; print(nw_eraser.VERSION)")"
VARIANT="${ND_VARIANT:-production}"
case "$VARIANT" in production|vm-test|lab|company|company-test) ;; *) echo "unknown ND_VARIANT: $VARIANT" >&2; exit 1 ;; esac
COMPANY=0; [[ "$VARIANT" == company* ]] && COMPANY=1
ERASES=0; [[ "$VARIANT" == "lab" || $COMPANY == 1 ]] && ERASES=1
PACKAGES=("$HERE/packages.txt"); [[ $COMPANY == 1 ]] && PACKAGES+=("$HERE/packages-company.txt")
OUT="${ND_OUT:-$HERE/build}"
ROOT="$OUT/rootfs"
IMG="$OUT/nexwipe-eraser-preview-${VERSION}-${VARIANT}.img"
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(date -d "${SNAPSHOT:0:8}" +%s)}"
ESP_SPARE_MB=256   # free room on NEXWIPE (test list, saved reports); the section is sized to its contents + this
STATE_MB=64

log() { printf '\n==> %s\n' "$*"; }
in_root() { chroot "$ROOT" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive "$@"; }

mkdir -p "$OUT"

if [[ "${ROOTFS_READY:-0}" == "1" && "$(cat "$OUT/rootfs.variant" 2>/dev/null)" != "$VARIANT" ]]; then
  echo "build/rootfs was made for another variant; build without ROOTFS_READY" >&2; exit 1
fi
if [[ "${ROOTFS_READY:-0}" != "1" ]]; then
  log "Bootstrapping Debian ${SUITE} from snapshot ${SNAPSHOT}"
  rm -rf "$ROOT"
  debootstrap --variant=minbase --include=ca-certificates "$SUITE" "$ROOT" "$MIRROR"
  cat > "$ROOT/etc/apt/sources.list" <<SRC
deb [check-valid-until=no] ${MIRROR} ${SUITE} main contrib non-free-firmware
deb [check-valid-until=no] ${SEC_MIRROR} ${SUITE}-security main contrib non-free-firmware
SRC
  mount -t proc proc "$ROOT/proc" 2>/dev/null || true
  mount -t sysfs sys "$ROOT/sys" 2>/dev/null || true
  trap 'umount "$ROOT/proc" "$ROOT/sys" 2>/dev/null || true' EXIT
  log "Installing packages (${PACKAGES[*]##*/})"
  in_root apt-get update
  # "pkg ver" -> pkg=ver ; bare "pkg" -> snapshot version
  # shellcheck disable=SC2046
  in_root apt-get install -y --no-install-recommends $(grep -hvE '^\s*(#|$)' "${PACKAGES[@]}" | awk '{print ($2 ? $1"="$2 : $1)}')
  in_root apt-get clean
  echo "$VARIANT" > "$OUT/rootfs.variant"
fi

log "Recording installed package versions"
in_root dpkg-query -W -f='${Package}\t${Version}\n' | LC_ALL=C sort > "$OUT/installed-packages.txt"

log "Removing tools that can erase, trim, format or partition storage (read-only drive tools are kept)"
while read -r p; do
  [[ -z "$p" || "$p" == \#* ]] && continue
  rm -f "$ROOT$p"
done < "$HERE/remove-destructive.txt"
find "$ROOT/usr/sbin" "$ROOT/sbin" -maxdepth 1 \( -name 'mkfs*' -o -name 'mke2fs' -o -name 'mkdosfs' \) -exec rm -f {} + 2>/dev/null || true

log "Installing the NexWipe Eraser engine ${VERSION} and screen"
rm -rf "$ROOT/opt/nw-eraser"
mkdir -p "$ROOT/opt/nw-eraser"
cp -r "$ENGINE_SRC/nw_eraser" "$ROOT/opt/nw-eraser/"
cp -r "$SCREEN_SRC" "$ROOT/opt/nw-eraser/screen"
find "$ROOT/opt/nw-eraser" -name '__pycache__' -prune -exec rm -rf {} +
cp -r "$HERE/rootfs/." "$ROOT/"
mkdir -p "$ROOT/etc/nw-eraser"
# Lab and company files are removed first, so an image built again in the same rootfs never keeps old ones.
rm -rf "$ROOT/etc/nw-eraser/lab-serials.txt" "$ROOT/etc/systemd/system/nw-engine.service.d" "$ROOT/etc/systemd/system/run-nwstick.mount" "$ROOT/etc/nw-eraser/servers.json"
if [[ $ERASES == 1 ]]; then   # lab and company images
  log "$VARIANT image: adding the erase engine"
  cp -r "$ENGINE_SRC/nw_erase" "$ROOT/opt/nw-eraser/"
  find "$ROOT/opt/nw-eraser" -name '__pycache__' -prune -exec rm -rf {} +
  # Progress files (resume) and results are kept on the stick's own NW-ERASER section, so it is mounted writable.
  sed -i 's/^Options=ro,noload,/Options=rw,/' "$ROOT/etc/systemd/system/var-lib-nweraser.mount"
  mkdir -p "$ROOT/etc/systemd/system/nw-engine.service.d"
  # The stick's visible NEXWIPE section: nexwipe-lab-serials.txt (lab: the owner adds test serials there), the company's
  # setup file, and the erasure reports. Writable, but the engine's sandbox may write only to reports/ (erase.conf); "flush" sends each
  # report to the stick at once. Boot files are never opened for writing; the system runs from memory (toram).
  printf '[Unit]\nDescription=NexWipe stick NEXWIPE section (test-drive list or setup file; erasure reports)\nDefaultDependencies=no\n[Mount]\nWhat=/dev/disk/by-partuuid/4e574552-0000-4000-8000-0000000000e1\nWhere=/run/nwstick\nType=vfat\nOptions=rw,nosuid,nodev,noexec,noatime,nofail,flush,umask=0022,x-systemd.device-timeout=30s\n' \
    > "$ROOT/etc/systemd/system/run-nwstick.mount"
  printf '[Unit]\nAfter=run-nwstick.mount\nWants=run-nwstick.mount\n[Service]\nReadWritePaths=-/var/lib/nweraser -/run/nwstick/reports\n' \
    > "$ROOT/etc/systemd/system/nw-engine.service.d/erase.conf"
fi
if [[ "$VARIANT" == "lab" ]]; then
  log "LAB image: it erases only drives in lab-serials.txt"
  cp "$HERE/lab-serials.txt" "$ROOT/etc/nw-eraser/lab-serials.txt"
  printf '[Unit]\nDescription=NexWipe Eraser engine - LAB image (erases only listed test drives)\n[Service]\n# sleep-wake (rtcwake) and the drive-size rescan write to /sys\nProtectKernelTunables=no\n' \
    > "$ROOT/etc/systemd/system/nw-engine.service.d/lab.conf"
fi
if [[ $COMPANY == 1 ]]; then
  log "Company image: network service, permit check, production servers"
  cp -r "$ENGINE_SRC/nw_link" "$ROOT/opt/nw-eraser/"
  find "$ROOT/opt/nw-eraser" -name '__pycache__' -prune -exec rm -rf {} +
  cp -r "$HERE/rootfs-company/." "$ROOT/"
  python3 "$HERE/servers.py" > "$ROOT/etc/nw-eraser/servers.json"
  if [[ "$VARIANT" == "company-test" ]]; then   # verify-image.sh refuses each of these in a company image
    cp "${ND_TEST_KEYS:?public test keys}" "$ROOT/opt/nw-eraser/nw_eraser/permit_keys.json"
    printf '{"test": true, "servers": ["%s"]}\n' "${ND_TEST_SERVER:?test server address}" > "$ROOT/etc/nw-eraser/servers.json"
    cp "$HERE/../tests/vm/guest_check.py" "$ROOT/opt/nw-eraser/guest_check.py"
    printf '[Unit]\nDescription=CI test only: the test computer drives this stick over a serial port\nAfter=nw-engine.service\n[Service]\nExecStart=/usr/bin/python3 /opt/nw-eraser/guest_check.py\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' \
      > "$ROOT/etc/systemd/system/nw-guest-check.service"
  fi
fi
log "Start-up screen: NexWipe logo and spinner (Plymouth), rebuilt into the initrd"
rm -rf "$ROOT/usr/share/plymouth/themes/nexwipe"; mkdir -p "$ROOT/usr/share/plymouth/themes/nexwipe"
# every spinner picture: the two-step loader also needs lock/entry/bullet, else it falls back to text
# (Debian's own spinner theme, copied here, has no box.png - it is not needed)
cp "$ROOT"/usr/share/plymouth/themes/spinner/*.png "$ROOT/usr/share/plymouth/themes/nexwipe/"
cp "$HERE/splash/nexwipe.plymouth" "$HERE/splash/watermark.png" "$ROOT/usr/share/plymouth/themes/nexwipe/"
mount -t proc proc "$ROOT/proc" 2>/dev/null || true
mount -t sysfs sys "$ROOT/sys" 2>/dev/null || true
in_root plymouth-set-default-theme -R nexwipe
umount "$ROOT/proc" "$ROOT/sys" 2>/dev/null || true
KV="$(ls "$ROOT/boot" | sed -n 's/^vmlinuz-//p' | sort -V | tail -1)"
INITRD_FILES="$(in_root lsinitramfs "/boot/initrd.img-$KV")"
for f in nexwipe.plymouth watermark.png lock.png entry.png bullet.png throbber-0001.png; do
  grep -q "themes/nexwipe/$f\$" <<<"$INITRD_FILES" || { echo "start-up screen: $f missing from the initrd" >&2; exit 1; }
done
echo "NW_ERASER_IMAGE=${VERSION}-${VARIANT} SNAPSHOT=${SNAPSHOT}" > "$ROOT/etc/nw-eraser/image-release"
echo "nexwipe-eraser" > "$ROOT/etc/hostname"
in_root useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --groups video,render,input nwscreen 2>/dev/null \
  || in_root usermod -aG video,render,input nwscreen
chmod 755 "$ROOT/usr/local/sbin/nw-diag"
in_root systemctl enable nw-engine.service nw-screen.service var-lib-nweraser.mount nw-diag.service >/dev/null
[[ $COMPANY == 1 ]] && in_root systemctl enable nw-link.service NetworkManager.service systemd-timesyncd.service >/dev/null
[[ "$VARIANT" == "company-test" ]] && in_root systemctl enable nw-guest-check.service >/dev/null
in_root systemctl mask getty@tty1.service serial-getty@ttyS0.service autovt@.service >/dev/null 2>&1 || true
in_root passwd -l root >/dev/null
rm -f "$ROOT/etc/machine-id"; : > "$ROOT/etc/machine-id"
rm -rf "$ROOT/var/lib/apt/lists/"* "$ROOT/var/cache/apt/"*.bin "$ROOT/tmp/"*

log "Verifying: no erase tools beyond the read-only set, no erase commands in the eraser program"
"$HERE/verify-image.sh" "$ROOT" "$VARIANT"

log "Building squashfs"
STAGE="$OUT/esp"
rm -rf "$STAGE"; mkdir -p "$STAGE/live" "$STAGE/EFI/BOOT" "$STAGE/EFI/debian" "$STAGE/boot/grub"
KVER="$(ls "$ROOT/boot" | sed -n 's/^vmlinuz-//p' | sort -V | tail -1)"
cp "$ROOT/boot/vmlinuz-$KVER" "$STAGE/live/vmlinuz"
cp "$ROOT/boot/initrd.img-$KVER" "$STAGE/live/initrd.img"
mksquashfs "$ROOT" "$STAGE/live/filesystem.squashfs" -comp xz -noappend -no-progress -wildcards \
  -e 'proc/*' 'sys/*' 'dev/*' 'run/*' 'tmp/*' 'boot/*' 'var/cache/apt/archives/*.deb' \
  -mkfs-time "$SOURCE_DATE_EPOCH" -all-time "$SOURCE_DATE_EPOCH" >/dev/null

log "Installing signed boot chain (shim -> GRUB -> kernel)"
cp "$ROOT/usr/lib/shim/shimx64.efi.signed" "$STAGE/EFI/BOOT/BOOTX64.EFI"
cp "$ROOT/usr/lib/shim/mmx64.efi.signed" "$STAGE/EFI/BOOT/mmx64.efi"
cp "$ROOT/usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed" "$STAGE/EFI/BOOT/grubx64.efi"
EXTRA=""
[[ "$VARIANT" == "vm-test" || "$VARIANT" == "company-test" ]] && EXTRA="console=ttyS0,115200 systemd.journald.forward_to_console=1"
for d in EFI/BOOT EFI/debian boot/grub; do sed "s#@EXTRA@#${EXTRA}#" "$HERE/grub.cfg" > "$STAGE/$d/grub.cfg"; done
cp "$HERE/splash/nexwipe-grub.png" "$STAGE/boot/grub/nexwipe.png"
mkdir -p "$STAGE/.disk"; : > "$STAGE/.disk/nexwipe-eraser"   # grub.cfg finds the stick by this file
case "$VARIANT" in
  lab) INFO="LAB image: erases only drives listed in lab-serials.txt" ;;
  company) INFO="company image: erases only with a permit from the NexWipe app" ;;
  company-test) INFO="CI TEST image, never use it on a laptop" ;;
  *) INFO="detection only, no erasing" ;;
esac
echo "NexWipe Eraser preview ${VERSION}-${VARIANT} (${INFO})" > "$STAGE/.disk/info"
if [[ "$VARIANT" == "lab" ]]; then
  printf '%s\r\n' "# NexWipe LAB stick: serial numbers of DISPOSABLE test drives it may erase, one per line." \
    "# Lines starting with # are ignored. Empty list = this stick erases nothing." > "$STAGE/nexwipe-lab-serials.txt"
fi
if [[ $ERASES == 1 ]]; then
  mkdir -p "$STAGE/reports"
  printf '%s\r\n' "Erasure reports from this NexWipe stick (one .html to read and one .json data file per laptop)." \
    "Copy them off before writing a new image onto the stick - that erases them." > "$STAGE/reports/README.txt"
fi
( cd "$STAGE" && find . -type f ! -name SHA256SUMS ! -name nexwipe-lab-serials.txt -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS )

log "Assembling GPT disk image"
rm -f "$IMG" "$OUT/esp.fat" "$OUT/state.ext4"
# Sized to what is in it (was a fixed 2000 MB, ~1.4 GB empty): smaller image = faster flashing and checking.
ESP_MB=$(( $(du -sm "$STAGE" | cut -f1) + ESP_SPARE_MB ))
log "NEXWIPE section: ${ESP_MB} MB"
TOTAL_MB=$((ESP_MB + STATE_MB + 2))
truncate -s "${TOTAL_MB}M" "$IMG"
sgdisk --clear --disk-guid=4E574552-0000-4000-8000-000000000001 \
  -n 1:2048:+${ESP_MB}M -t 1:0700 -c 1:"NEXWIPE" -u 1:4E574552-0000-4000-8000-0000000000E1 \
  -n 2:0:+${STATE_MB}M -t 2:8300 -c 2:"NW-ERASER" -u 2:4E574552-0000-4000-8000-0000000000E2 -A 2:set:62 -A 2:set:63 "$IMG" >/dev/null
truncate -s "${ESP_MB}M" "$OUT/esp.fat"
mkfs.vfat -F 32 -n NEXWIPE -i 4E574552 "$OUT/esp.fat" >/dev/null
( cd "$STAGE" && mcopy -s -i "$OUT/esp.fat" -m ./* ./.disk ::/ )
truncate -s "${STATE_MB}M" "$OUT/state.ext4"
E2FSPROGS_FAKE_TIME="$SOURCE_DATE_EPOCH" mke2fs -q -t ext4 -L NW-ERASER -U 4e574552-0000-4000-8000-0000000057a7 -E root_owner=0:0 "$OUT/state.ext4"
ESP_START=$((2048 * 512))
STATE_START=$(sgdisk -i 2 "$IMG" | awk '/First sector/ {print $3 * 512}')
dd if="$OUT/esp.fat" of="$IMG" bs=1M seek=$((ESP_START / 1048576)) conv=notrunc status=none
dd if="$OUT/state.ext4" of="$IMG" bs=512 seek=$((STATE_START / 512)) conv=notrunc status=none
rm -f "$OUT/esp.fat" "$OUT/state.ext4"

log "Checksums"
( cd "$OUT" && sha256sum "$(basename "$IMG")" > "$(basename "$IMG").sha256" && cat "$(basename "$IMG").sha256" )
sha256sum "$STAGE/live/filesystem.squashfs" "$STAGE/live/vmlinuz" "$STAGE/live/initrd.img" | sed "s#$STAGE/##" > "$OUT/components.sha256"
cat "$OUT/components.sha256"
"$HERE/check-layout.sh" "$IMG"
log "Done: $IMG"
