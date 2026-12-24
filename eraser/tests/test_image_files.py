"""Stick image recipe checks that run without Linux. Run from eraser/: python3 -m unittest discover -s tests"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ERASER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
IMAGE = os.path.join(ERASER, "image")
ERASING = "if [[ $ERASES == 1 ]]; then   # lab and company images"


def verify(root, *variant):
    return subprocess.run(["bash", os.path.join(IMAGE, "verify-image.sh"), root, *variant], capture_output=True, text=True)


def read(name):
    with open(os.path.join(IMAGE, name)) as f:
        return f.read()


class VerifyImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        shutil.copytree(os.path.join(ERASER, "engine", "nw_eraser"), os.path.join(self.root, "opt/nw-eraser/nw_eraser"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(os.path.join(ERASER, "screen"), os.path.join(self.root, "opt/nw-eraser/screen"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_verify_passes_real_engine(self):
        p = verify(self.root)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_verify_passes_network_service(self):
        self.company()
        p = verify(self.root, "company")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def company(self):
        """The parts build.sh puts into a company image."""
        self.add_erase_engine()
        shutil.copytree(os.path.join(ERASER, "engine", "nw_link"), os.path.join(self.root, "opt/nw-eraser/nw_link"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(os.path.join(IMAGE, "rootfs-company"), self.root, dirs_exist_ok=True)
        os.makedirs(os.path.join(self.root, "etc/nw-eraser"))
        with open(os.path.join(self.root, "etc/nw-eraser/servers.json"), "w") as f:
            subprocess.run([sys.executable, os.path.join(IMAGE, "servers.py")], stdout=f, check=True)

    def put(self, path, text):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def test_company_image_refuses_lab_and_test_parts(self):
        eng = "etc/systemd/system/nw-engine.service.d/"
        keys, servers = "opt/nw-eraser/nw_eraser/permit_keys.json", "etc/nw-eraser/servers.json"
        for path, text, why in (("etc/nw-eraser/lab-serials.txt", "", "lab list"), (eng + "lab.conf", "", "lab list"),
                                (keys, '{"test-ci": "x"}', "test key"), (keys, '{"other": "x"}', "differ from the repository"),
                                (servers, '{"test": true, "servers": ["http://10.0.2.2:8100"]}', "production addresses"),
                                (servers, '{"servers": ["https://nexwipe.co", "https://evil.example"]}', "production addresses"),
                                ("opt/nw-eraser/guest_check.py", "", "CI test program"), (eng + "company.conf", "", "company mode"),
                                ("opt/nw-eraser/nw_link/x.py", 'a = "--sanitize-block-erase"', "erase or change command")):
            with self.subTest(path=path, text=text):
                self.tearDown()
                self.setUp()
                self.company()
                self.put(path, text)
                p = verify(self.root, "company")
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(why, p.stdout)

    def test_other_images_carry_no_company_part(self):
        self.company()
        for variant in ("production", "lab"):
            with self.subTest(variant=variant):
                p = verify(self.root, variant)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("company part", p.stdout)

    def add_erase_engine(self):
        shutil.copytree(os.path.join(ERASER, "engine", "nw_erase"), os.path.join(self.root, "opt/nw-eraser/nw_erase"),
                        ignore=shutil.ignore_patterns("__pycache__"))

    def test_erase_engine_only_in_lab_image(self):
        self.add_erase_engine()
        for variant in ((), ("production",), ("vm-test",)):
            with self.subTest(variant=variant):
                p = verify(self.root, *variant)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("erase engine (nw_erase) in an image that may not erase", p.stdout)
        p = verify(self.root, "lab")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_lab_image_still_keeps_erase_code_out_of_the_detection_program(self):
        self.add_erase_engine()
        with open(os.path.join(self.root, "opt/nw-eraser/nw_eraser/x.py"), "w") as f:
            f.write("flags = os.O_RDWR\n")
        self.assertNotEqual(verify(self.root, "lab").returncode, 0)

    def test_screen_has_report_button(self):
        page = open(os.path.join(IMAGE, "..", "screen", "index.html")).read()
        js = open(os.path.join(IMAGE, "..", "screen", "app.js")).read()
        self.assertIn('id="report-btn"', page)
        self.assertIn('id="report-back"', page)
        self.assertIn('"/report"', js)
        self.assertIn('"/api/report"', js)

    def test_report_button_follows_saved_report(self):
        js = open(os.path.join(IMAGE, "..", "screen", "app.js")).read()
        self.assertIn("reportExists", js)  # after a restart the button still opens the kept report
        self.assertIn("not changed since the stick started", js)

    def test_lab_build_bits(self):
        b = read("build.sh")
        self.assertIn('ERASES=0; [[ "$VARIANT" == "lab" || $COMPANY == 1 ]] && ERASES=1', b)
        self.assertIn('cp -r "$ENGINE_SRC/nw_erase"', b)
        self.assertIn('rm -rf "$ROOT/etc/nw-eraser/lab-serials.txt"', b)  # never left behind for a later image
        self.assertIn('verify-image.sh" "$ROOT" "$VARIANT"', b)
        self.assertIn("ReadWritePaths=-/var/lib/nweraser", b)    # engine still starts if the stick section is late
        self.assertIn("ProtectKernelTunables=no", b)              # rtcwake + size rescan write to /sys (lab only)
        self.assertIn("What=/dev/disk/by-partuuid/4e574552-0000-4000-8000-0000000000e1", b)  # this stick only
        self.assertIn("Options=rw,", b)    # lab only: the report goes to NEXWIPE/reports (part 5)
        self.assertIn('"$ROOT/etc/systemd/system/run-nwstick.mount"', b.split(ERASING)[0])
        self.assertEqual([l for l in read("lab-serials.txt").splitlines() if l.strip() and not l.startswith("#")], [])

    def test_verify_catches_erase_string(self):
        for bad in ('"--security-erase"', '["nvme", "format"]', '"--sanitize-block-erase"', 'os.O_RDWR', 'shell=True',
                    '"--PSIDrevert"', '"create-ns"', '"--dco-restore"'):
            with self.subTest(bad=bad):
                with open(os.path.join(self.root, "opt/nw-eraser/nw_eraser/x.py"), "w") as f:
                    f.write(f"cmd = {bad}\n")
                self.assertEqual(verify(self.root).returncode, 1)

    def test_verify_catches_erase_tool(self):
        for tool in ("usr/bin/dd", "usr/sbin/wipefs", "usr/sbin/blkdiscard", "usr/sbin/mkfs.ext4", "usr/bin/shred"):
            with self.subTest(tool=tool):
                p = os.path.join(self.root, tool)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "w").close()
                self.assertEqual(verify(self.root).returncode, 1)
                os.remove(p)

    def test_read_tools_allowed(self):
        for tool in ("usr/sbin/hdparm", "usr/sbin/nvme", "usr/sbin/sedutil-cli", "usr/bin/mmc", "usr/sbin/smartctl"):
            p = os.path.join(self.root, tool)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()
        self.assertEqual(verify(self.root).returncode, 0)


class RecipeTest(unittest.TestCase):
    def test_grub_entries(self):
        g = read("grub.cfg")
        entries = re.findall(r'menuentry "([^"]+)"', g)
        self.assertEqual(entries, ["Start NexWipe Eraser", "Start NexWipe Eraser - safe graphics",
                                   "Start NexWipe Eraser - show startup messages",
                                   "Start NexWipe Eraser - save diagnostic log"])
        self.assertIn("set timeout=2", g)
        self.assertIn("set timeout_style=hidden", g)
        self.assertIn("search --no-floppy --set=root --file /.disk/nexwipe-eraser", g)
        blocks = g.split("menuentry")[1:]
        self.assertIn("toram", blocks[0])
        self.assertIn("nomodeset", blocks[1])
        self.assertNotIn("quiet", blocks[2])
        self.assertNotIn("quiet", blocks[3])
        self.assertIn("nw.diag", blocks[3])
        self.assertNotIn("nw.diag", "".join(blocks[:3]))

    def test_startup_screen(self):
        """NexWipe logo instead of a black screen; only the main entry uses it, so the fallbacks stay plain."""
        g = read("grub.cfg")
        blocks = g.split("menuentry")[1:]
        self.assertIn("splash", blocks[0])
        self.assertNotIn("splash", "".join(blocks[1:]))
        self.assertIn("background_image /boot/grub/nexwipe.png", g)
        self.assertIn("loadfont unicode", g)            # built-in font: a font file from the stick is refused under
        self.assertNotIn("loadfont /", g)               # Secure Boot (Dell, 2026-12-16)
        b = read("build.sh")
        self.assertIn("themes/spinner/*.png", b)         # lock/entry/bullet too, or Plymouth shows three squares
        self.assertIn("missing from the initrd", b)
        for f in ("splash/nexwipe-grub.png", "splash/watermark.png"):
            with open(os.path.join(IMAGE, f), "rb") as fh:
                self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
        self.assertIn("ModuleName=two-step", read("splash/nexwipe.plymouth"))
        self.assertIn("plymouth-set-default-theme -R nexwipe", read("build.sh"))
        u = read("rootfs/etc/systemd/system/nw-screen.service")
        self.assertIn("plymouth quit --retain-splash", u)   # no black gap before the drive screen
        self.assertIn("Conflicts=plymouth-quit.service", u)
        self.assertIn("plymouth quit", read("rootfs/etc/systemd/system/nw-text.service"))

    def test_lab_mount_rw_flush(self):
        lab = read("build.sh").split(ERASING)[1].split("\nfi\n")[0]
        mount = next(l for l in lab.splitlines() if "Where=/run/nwstick" in l and "Options=" in l)
        self.assertIn("Options=rw,nosuid,nodev,noexec,noatime,nofail,flush,umask=0022,", mount)

    def test_lab_reports_writable_path(self):
        b = read("build.sh")
        self.assertIn("ReadWritePaths=-/var/lib/nweraser -/run/nwstick/reports", b)
        self.assertIn('"$STAGE/reports/README.txt"', b)
        self.assertIn("Copy them off before writing a new image onto the stick", b)

    def test_normal_image_mount_untouched(self):
        b = read("build.sh")
        before_lab = b.split(ERASING)[0]
        self.assertNotIn("Options=rw", before_lab)                       # only the lab/company branch makes anything writable
        self.assertEqual(b.count("> \"$ROOT/etc/systemd/system/run-nwstick.mount\""), 1)
        self.assertNotIn("run-nwstick", read("rootfs/etc/systemd/system/nw-engine.service"))

    def test_nw_diag_lists_reports(self):
        d = read("rootfs/usr/local/sbin/nw-diag")
        self.assertIn("ls -la /var/lib/nweraser/reports $M/reports", d)  # its own mount of the stick

    def test_stick_section_mounted_read_only(self):
        u = read("rootfs/etc/systemd/system/var-lib-nweraser.mount")
        self.assertIn("What=/dev/disk/by-partuuid/4e574552-0000-4000-8000-0000000000e2", u)
        self.assertIn("Where=/var/lib/nweraser", u)
        self.assertRegex(u, r"Options=ro,noload,")
        self.assertIn("var-lib-nweraser.mount", read("rootfs/etc/systemd/system/nw-engine.service"))
        self.assertIn("var-lib-nweraser.mount", read("build.sh"))

    def test_chromium_has_writable_home(self):
        # Dell 3585 log: HOME=/nonexistent -> "chrome_crashpad_handler: --database is required" -> chromium trap.
        u = read("rootfs/etc/systemd/system/nw-screen.service")
        self.assertIn("Environment=HOME=/tmp/nw-chromium", u)

    def test_browser_only_reaches_this_laptop(self):
        # a company stick is online: without these Chromium contacted Google by itself (seen on CI, 2026-12-24)
        line = next(l for l in read("rootfs/etc/systemd/system/nw-screen.service").splitlines() if l.startswith("ExecStart="))
        for flag in ('"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"', "--no-proxy-server", "--disable-background-networking",
                     "--disable-component-update", "--disable-sync"):
            self.assertIn(flag, line)

    def test_text_screen_never_gives_up(self):
        # each graphical retry hangs up tty1; the text screen must keep coming back afterwards
        self.assertIn("StartLimitIntervalSec=0", read("rootfs/etc/systemd/system/nw-text.service"))

    def test_diag_log_only_from_its_menu_entry(self):
        u = read("rootfs/etc/systemd/system/nw-diag.service")
        self.assertIn("ConditionKernelCommandLine=nw.diag", u)
        s = read("rootfs/usr/local/sbin/nw-diag")
        # writes only to the stick's own visible section, found by its fixed partition id
        self.assertIn("/dev/disk/by-partuuid/4e574552-0000-4000-8000-0000000000e1", s)
        self.assertEqual(re.findall(r"/dev/(?:sd|nvme|mmcblk)\w*", s), [])
        self.assertIn("nw-diag.service", read("build.sh"))

    def test_hdparm_nvme_kept(self):
        removed = read("remove-destructive.txt")
        for t in ("/usr/sbin/hdparm", "/usr/sbin/nvme", "/usr/sbin/sedutil-cli"):
            self.assertNotIn(t + "\n", removed)
        for t in ("/usr/bin/dd", "/usr/sbin/wipefs", "/usr/sbin/blkdiscard", "/usr/bin/shred"):
            self.assertIn(t + "\n", removed)

    def test_packages_have_read_tools_and_screen(self):
        pk = {l.split()[0] for l in read("packages.txt").splitlines() if l.strip() and not l.startswith("#")}
        for p in ("hdparm", "nvme-cli", "smartmontools", "mmc-utils", "sedutil", "chromium", "cage", "python3"):
            self.assertIn(p, pk)
        self.assertNotIn("network-manager", pk)   # the normal image is fully offline
        company = {l.split()[0] for l in read("packages-company.txt").splitlines() if l.strip() and not l.startswith("#")}
        for p in ("network-manager", "wpasupplicant", "systemd-timesyncd", "python3-cryptography", "firmware-iwlwifi"):
            self.assertIn(p, company)

    def test_company_image_talks_only_to_the_production_app(self):
        out = subprocess.run([sys.executable, os.path.join(IMAGE, "servers.py")], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), {"servers": ["https://nexwipe.co", "https://www.nexwipe.co", "https://nexwipe.lovable.app"]})

    def test_build_runs_safety_checks(self):
        b = read("build.sh")
        self.assertIn('verify-image.sh" "$ROOT"', b)
        self.assertIn('check-layout.sh" "$IMG"', b)
        self.assertIn(".disk/nexwipe-eraser", b)


if __name__ == "__main__":
    unittest.main()
