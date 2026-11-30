"""Fake laptop sysfs trees for tests (helpers adapted from agent-handoff/station/tests/test_discovery.py)."""
import os


def w(root, path, content=""):
    full = os.path.join(root, path.lstrip("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb" if isinstance(content, bytes) else "w") as f:
        f.write(content)


def link(root, linkpath, target):
    full = os.path.join(root, linkpath.lstrip("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    os.symlink(os.path.join(root, target.lstrip("/")), full)


def disk(root, devdir, name, dev, size, removable="0", rotational="0", device_files=None, device_dir=None):
    base = f"{devdir}/block/{name}"
    w(root, f"{base}/dev", dev)
    w(root, f"{base}/size", str(size))
    w(root, f"{base}/removable", removable)
    w(root, f"{base}/queue/rotational", rotational)
    dd = device_dir or devdir
    for k, v in (device_files or {}).items():
        w(root, f"{dd}/{k}", v)
    link(root, f"{base}/device", dd)
    link(root, f"/sys/block/{name}", base)
    link(root, f"/sys/dev/block/{dev}", base)
    return base


def build(root, *, nvme=True, sata=True, boot_usb=True, other_usb=False, mem_kb=16127236, raid=False,
          nvme_model="SAMSUNG MZVLB512HBJQ-000L7", sata_model="Samsung SSD 860 EVO 500GB", tpm=True, battery=True, boot_mount="/run/live/medium"):
    w(root, "/sys/class/dmi/id/sys_vendor", "Dell Inc.")
    w(root, "/sys/class/dmi/id/product_name", "Latitude 5420")
    w(root, "/sys/class/dmi/id/product_serial", "7XK2Q93")
    w(root, "/proc/cpuinfo", "processor\t: 0\nmodel name\t: 11th Gen Intel(R) Core(TM) i5-1145G7 @ 2.60GHz\n")
    w(root, "/proc/meminfo", f"MemTotal:       {mem_kb} kB\n")
    os.makedirs(os.path.join(root, "sys/firmware/efi"), exist_ok=True)
    if nvme:
        nv = "/sys/devices/pci0000:00/0000:00:1d.0/0000:02:00.0/nvme/nvme0"
        w(root, f"{nv}/model", nvme_model + "   ")
        w(root, f"{nv}/serial", "S5H9NX0R123456  ")
        w(root, f"{nv}/firmware_rev", "5M2QEXF7")
        disk(root, nv, "nvme0n1", "259:0", 1000215216, device_dir=nv)
    if sata:
        s = "/sys/devices/pci0000:00/0000:00:17.0/ata1/host0/target0:0:0/0:0:0:0"
        disk(root, s, "sda", "8:0", 976773168, device_files={"model": sata_model[:16], "rev": "4B6Q"})
        w(root, "/run/udev/data/b8:0", f"E:ID_MODEL={sata_model.replace(' ', '_')}\nE:ID_SERIAL_SHORT=S3Z9NB0K000001\nE:ID_PATH=pci-0000:00:17.0-ata-1\n")
    mi = "22 1 0:21 / / rw - overlay overlay rw\n"
    if boot_usb:
        usb = "/sys/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host6/target6:0:0/6:0:0:0"
        b = disk(root, usb, "sdb", "8:16", 60063744, removable="1")
        w(root, f"{b}/sdb1/partition", "1")
        w(root, f"{b}/sdb1/dev", "8:17")
        link(root, "/sys/dev/block/8:17", f"{b}/sdb1")
        w(root, "/run/udev/data/b8:16", "E:ID_SERIAL_SHORT=4C530001234567\nE:ID_MODEL=NexWipe_Stick\n")
        mi += f"30 22 8:17 / {boot_mount} ro,noatime - vfat /dev/sdb1 ro\n"
    if other_usb:
        o = "/sys/devices/pci0000:00/0000:00:14.0/usb2/2-2/2-2:1.0/host7/target7:0:0/7:0:0:0"
        disk(root, o, "sdd", "8:48", 15000000, removable="1")
        w(root, "/run/udev/data/b8:48", "E:ID_SERIAL_SHORT=OTHERSTICK01\nE:ID_MODEL=Cruzer_Blade\n")
    w(root, "/proc/self/mountinfo", mi)
    if raid:
        w(root, "/sys/bus/pci/devices/0000:00:17.0/class", "0x010400")
    if tpm:
        w(root, "/sys/class/tpm/tpm0/tpm_version_major", "2")
    if battery:
        b = "/sys/class/power_supply/BAT1"
        w(root, f"{b}/type", "Battery")
        w(root, f"{b}/capacity", "68")
        w(root, f"{b}/status", "Discharging")
        w(root, f"{b}/charge_full", "1589000")
        w(root, f"{b}/charge_full_design", "3684000")
        w(root, "/sys/class/power_supply/ACAD/type", "Mains")
        w(root, "/sys/class/power_supply/ACAD/online", "0")
