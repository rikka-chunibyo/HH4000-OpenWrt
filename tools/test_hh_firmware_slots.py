#!/usr/bin/env python3
"""Exercise trial firmware transitions on disposable storage."""
import hashlib
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

SOURCE = Path(__file__).resolve().parents[1] / "src/openwrt-hh4000"
ABI = "4.1.52-5.02L.07"
IMAGE = b"hsqs" + b"test root image" * 128
DIGEST = hashlib.sha256(IMAGE).hexdigest()
paths = ("/overlay", "/rom", "/tmp", "/proc/mounts", "/proc/device-tree",
         "/sys/class", "/dev/", "/rescue")
pattern = re.compile("|".join(re.escape(path) for path in paths))

with TemporaryDirectory(prefix="hh-slot-test-") as directory:
    root = Path(directory)

    def translate(source):
        return pattern.sub(lambda match: str(root) + match[0], source)

    def put(name, data, executable=False):
        path = root / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
        if executable:
            path.chmod(0o700)
        return path

    put("/tmp/hh-storage-mode", "persistent\n")
    put("/tmp/hh-firmware-slot-abi", "HH4000-ROOT-1\n")
    put("/proc/device-tree/compatible", b"brcm,brcm-v8A\0")
    active = translate("/dev/mtdblock6 /rom squashfs ro 0 0\nubi2:owrt-data /overlay ubifs rw 0 0\n")
    put("/proc/mounts", active)
    for location, value in {
        "ubi0/mtd_num": "3", "ubi0/avail_eraseblocks": "192", "ubi0/eraseblock_size": "126976",
        "ubi2/mtd_num": "4", "ubi2_0/name": "owrt-data", "ubi0_6/name": "owrt-root",
        "ubi0_6/type": "static",
    }.items():
        put("/sys/class/ubi/" + location, value + "\n")
    put("/dev/null", "")
    put("/dev/ubi0_6", b"installed root")
    put("/rom/usr/share/hh-firmware/managed-paths", "usr/sbin/wifi\n")
    put("/rom/usr/sbin/wifi", "current wifi backend\n")
    copy = put("/overlay/upper/usr/sbin/wifi", "current wifi backend\n")
    config = put("/overlay/upper/etc/config/network", "saved network configuration\n")
    library = SOURCE / "files/usr/libexec/hh-firmware-overlay"
    put("/rom/usr/libexec/hh-firmware-overlay", translate(library.read_text()))
    put("/bin/uname", "#!/bin/sh\necho " + ABI + "\n", True)
    put("/bin/sync", "#!/bin/sh\nexit 0\n", True)
    env = dict(os.environ, HH_SLOT_TEST=str(root), PATH=str(root / "bin") + ":" + os.environ["PATH"])

    put("/rescue/busybox", """#!/usr/bin/env python3
import os, shutil, subprocess, sys
from pathlib import Path
r = Path(os.environ["HH_SLOT_TEST"])
cmd, *args = sys.argv[1:]
def set_name(index, name):
    p = r / "sys/class/ubi" / index
    p.mkdir(exist_ok=True)
    (p / "name").write_text(name + "\\n")
    (p / "type").write_text("static\\n")
    (p / "reserved_ebs").write_text("1\\n")
with (r / "operations").open("a") as f:
    f.write(cmd + "\\n")
if cmd == "ubimkvol":
    assert args[2] == "owrt-root-next"
    set_name("ubi0_10", "owrt-root-next")
elif cmd == "ubiupdatevol":
    shutil.copyfile(args[1], args[0])
elif cmd == "ubirename":
    assert args[1:] == ["owrt-root", "owrt-root-prev", "owrt-root-next", "owrt-root"]
    set_name("ubi0_6", "owrt-root-prev")
    set_name("ubi0_10", "owrt-root")
elif cmd not in ("sleep", "reboot", "umount"):
    sys.exit(subprocess.run([cmd, *args]).returncode)
""", True)
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", SOURCE / "persistent/same-file.c",
                    "-o", root / "rescue/hh-same-file"], check=True)
    controller = put("/controller", translate((SOURCE / "files/usr/sbin/hh-firmware-update").read_text()))

    def run(action, succeeds=True):
        result = subprocess.run(["sh", controller, action], env=env, capture_output=True, text=True)
        assert (result.returncode == 0) == succeeds, (action, result.stdout, result.stderr)
        return result.stdout.strip()

    header = f"HH4000-ROOT-1 {ABI} {len(IMAGE)} {DIGEST}\n".encode().ljust(512, b"\0")
    upload = put("/tmp/hh-firmware-upload.bin", header + IMAGE[:-1] + b"!")
    pending = root / "overlay/.hh-firmware-update/pending"
    marker = root / "tmp/hh-firmware-trial"
    assert run("status") == "idle"
    run("confirm", succeeds=False)
    run("stage", succeeds=False)
    assert not (root / "operations").exists()

    upload.write_bytes(header + IMAGE)
    copy.write_text("local edit\n")
    run("stage", succeeds=False)
    assert not (root / "dev/ubi0_10").exists()
    copy.write_text("current wifi backend\n")
    assert run("stage").endswith(DIGEST)
    spare = root / "dev/ubi0_10"
    assert spare.read_bytes() == IMAGE
    assert (root / "dev/ubi0_6").read_bytes() == b"installed root"
    spare.write_bytes(b"corrupt")
    run("trial", succeeds=False)
    assert not pending.exists()
    spare.write_bytes(IMAGE)
    run("trial")
    assert run("status").splitlines()[0] == "pending"
    run("stage", succeeds=False)
    run("confirm", succeeds=False)

    bootstrap = (SOURCE / "persistent/bootstrap-init").read_text()
    trial = bootstrap[bootstrap.index("trial_dir="):
                      bootstrap.index('"$BB" mkdir -p /overlay/upper /overlay/work')]
    preamble = """set -e
BB=/rescue/busybox
persist=1
mount_root() {
 if [ "$1" = owrt-root-next ] && [ ! -e /tmp/bootable ]; then return 1; fi
 printf '%s\\n' "$1"
 rootdev=/dev/mtdblock10
}
"""
    test_boot = put("/test-boot", translate(preamble + trial))
    result = subprocess.check_output(["sh", test_boot], env=env, text=True)
    assert result.strip() == "owrt-root"
    assert not copy.exists() and not pending.exists() and not marker.exists()
    assert subprocess.check_output(["sh", test_boot], env=env, text=True) == ""
    assert run("status").splitlines()[0] == "staged"

    put("/tmp/bootable", "")
    run("trial")
    assert "HH_BOOT_TRIAL=1" in subprocess.check_output(["sh", test_boot], env=env, text=True)
    assert run("status").splitlines()[0] == "trial"
    put("/sys/class/mtd/mtd10/name", "owrt-root-next\n")
    run("confirm", succeeds=False)
    put("/proc/mounts", active.replace("mtdblock6", "mtdblock10"))
    run("confirm")
    assert run("status") == "idle"
    assert (root / "sys/class/ubi/ubi0_10/name").read_text() == "owrt-root\n"
    assert (root / "sys/class/ubi/ubi0_6/name").read_text() == "owrt-root-prev\n"
    assert config.read_text() == "saved network configuration\n"
    assert not (root / "tmp/hh-firmware-update-lock").exists()

print("Passed upload rejection, overlay preservation, readback, one-boot fallback and confirmation.")
