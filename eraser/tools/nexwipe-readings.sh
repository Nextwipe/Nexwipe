#!/usr/bin/env bash
# NexWipe readings collector — READ-ONLY.
# Records what the NexWipe Eraser's detection tools report about this laptop's drives, so the eraser's tests can use
# real outputs instead of examples written from documentation. Run it from an Ubuntu "Try Ubuntu" (live) session:
#     sudo bash nexwipe-readings.sh
# It only runs commands that READ information (the same read-only shapes as eraser/engine/nw_eraser/allowlist.py).
# It never writes to, erases, unlocks, mounts or changes any drive. Output: ~/nexwipe-readings-<time>.tar.gz
# The file contains drive serial numbers and the laptop model; NexWipe replaces serials before storing samples.
set -u
[[ $EUID -eq 0 ]] || { echo "Please run with sudo:  sudo bash $0"; exit 1; }

OUT="/home/${SUDO_USER:-ubuntu}/nexwipe-readings-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
echo "Saving readings to $OUT"

echo "==> Installing the read-only tools (needs internet; nothing is installed on the laptop's own drive)"
apt-get update -qq >/dev/null 2>&1
for p in hdparm nvme-cli smartmontools mmc-utils sedutil pciutils; do
  if apt-get install -y -qq --no-install-recommends "$p" >/dev/null 2>&1; then echo "   $p: installed"; else echo "   $p: not available"; fi
done | tee "$OUT/tools.txt"

# rec <file> <command...>: run one read-only command, keep its output, error text and exit code
rec() { local f="$OUT/$1"; shift; echo "   $*"; { "$@" >"$f" 2>"$f.err"; echo $? >"$f.exit"; } || true; }

echo "==> Machine"
rec lsblk.json lsblk -J -o NAME,SIZE,TYPE,TRAN,MODEL,ROTA,RM,HOTPLUG,LABEL,PARTTYPE,MOUNTPOINT
rec lspci.txt lspci -nnk
rec meminfo.txt head -3 /proc/meminfo
rec dmidecode-17.txt dmidecode -t 17
for k in sys_vendor product_name product_version bios_vendor bios_version; do
  echo "$k: $(cat /sys/class/dmi/id/$k 2>/dev/null)"; done > "$OUT/machine.txt"
ls -l /sys/class/tpm/ > "$OUT/tpm.txt" 2>&1; cat /sys/class/tpm/tpm*/tpm_version_major >> "$OUT/tpm.txt" 2>&1
for b in /sys/class/power_supply/*; do echo "== $b"; cat "$b/uevent"; done > "$OUT/power.txt" 2>&1
cat /proc/cmdline > "$OUT/cmdline.txt"
findmnt -no SOURCE /cdrom > "$OUT/boot-medium.txt" 2>&1

echo "==> ATA identify data the kernel already read at start-up (sysfs)"
find /sys/devices -path '*ata_device*/id' 2>/dev/null | while read -r f; do echo "== $f"; cat "$f"; done > "$OUT/ata-identify-sysfs.txt"

echo "==> Drives"
for d in /sys/block/*; do
  n="$(basename "$d")"
  case "$n" in
    sd*)
      rec "$n-smart-i.json" smartctl -i -j "/dev/$n"
      rec "$n-smart-a.json" smartctl -a -j "/dev/$n"
      rec "$n-hdparm-I.txt" hdparm -I "/dev/$n"
      rec "$n-hdparm-N.txt" hdparm -N "/dev/$n"
      rec "$n-hdparm-dco.txt" hdparm --dco-identify "/dev/$n"
      rec "$n-sedutil-query.txt" sedutil-cli --query "/dev/$n" ;;
    nvme*n*)
      rec "$n-smart-i.json" smartctl -i -j "/dev/$n"
      rec "$n-smart-a.json" smartctl -a -j "/dev/$n"
      rec "$n-id-ns.json" nvme id-ns "/dev/$n" -o json
      rec "$n-wp.json" nvme get-feature "/dev/$n" -f 0x84 -o json
      rec "$n-sedutil-query.txt" sedutil-cli --query "/dev/$n" ;;
    mmcblk[0-9]|mmcblk[0-9][0-9])
      cat "$d/device/type" > "$OUT/$n-type.txt" 2>&1
      rec "$n-extcsd.txt" mmc extcsd read "/dev/$n" ;;
  esac
done
for c in /dev/nvme[0-9]*; do
  [[ "$c" =~ ^/dev/nvme[0-9]+$ ]] || continue
  n="$(basename "$c")"
  rec "$n-id-ctrl.json" nvme id-ctrl "$c" -o json
  rec "$n-id-ctrl.bin" nvme id-ctrl "$c" -b
  rec "$n-list-ns.json" nvme list-ns "$c" -o json
  rec "$n-list-ns-all.json" nvme list-ns "$c" -a -o json
  rec "$n-show-regs.json" nvme show-regs "$c" -o json
done

tar -czf "$OUT.tar.gz" -C "$(dirname "$OUT")" "$(basename "$OUT")"
chown "${SUDO_USER:-ubuntu}" "$OUT.tar.gz" 2>/dev/null || true
echo
echo "Done. Send this file:  $OUT.tar.gz"
