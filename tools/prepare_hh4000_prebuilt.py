#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Prepare a redacted FAST5689 prebuild or personalize it with local inputs."""

import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from hh_firmware_update import uimage

PROJECT = Path(__file__).resolve().parents[1]
ABI = "4.1.52-5.02L.07"
ROOT_LIMIT = 24 * 1024 * 1024
RAM_LIMIT = 16 * 1024 * 1024
CALIBRATION = "etc/calib/kernel_nvram.setting"
SCRATCHPAD = "opt/conf/scratchpad"
BOOT_FILES = (
    "init", "rescue/busybox", "rescue/reset-data.sh", "rescue/hard_watchdog.ko",
    "rescue/loop-root", "rescue/hh-same-file", "lib/ld-linux.so.3",
    "lib/libcrypt.so.1", "lib/libm.so.6", "lib/libresolv.so.2", "lib/libc.so.6",
)
PRIVATE_PATHS = (
    CALIBRATION, SCRATCHPAD, "etc/passwd-", "etc/shadow-", "etc/ppp/chap-secrets",
    "etc/ppp/pap-secrets", "etc/uhttpd.crt", "etc/uhttpd.key",
    "etc/uci-defaults/50-root-passwd",
)
EMPTY_DIRS = (
    "etc/calib", "etc/dropbear", "etc/ssl/private", "home", "root",
    "overlay", "tmp", "mnt", "usr/share/hh-frontpanel/programs",
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cleanup_path(path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def clean_root(source, target):
    shutil.copytree(source, target, symlinks=True)
    for rel in (*PRIVATE_PATHS, *EMPTY_DIRS):
        path = target / rel
        if path.parent.resolve() != path.parent:
            raise ValueError(f"Unsafe path in the prepared root: {rel}")
        cleanup_path(path)
    for rel in EMPTY_DIRS:
        (target / rel).mkdir(parents=True, exist_ok=True)
    shutil.copy2(PROJECT / "src/openwrt-hh4000/files/etc/config/wireless",
                 target / "etc/config/wireless")
    shadow = target / "etc/shadow"
    accounts = [line.split(":", 1)[0] for line in shadow.read_text().splitlines()]
    shadow.write_text("".join(f"{name}:{'' if name == 'root' else '!'}:0:0:99999:7:::\\n"
                              for name in accounts))
    shadow.chmod(0o600)
    for path in target.rglob("*"):
        if path.is_dir() and not path.is_symlink():
            continue
        if path.name in {"authorized_keys", ".ash_history", ".bash_history",
                         "id_rsa", "id_ecdsa", "id_ed25519"} or path.suffix in {".key", ".p12", ".pfx"}:
            raise ValueError(f"Review leftover identity file: {path.relative_to(target)}")


def cpio(root, names):
    names = ("\0".join(names) + "\0").encode()
    return subprocess.run(
        ["cpio", "--quiet", "--null", "-o", "--format=newc", "--owner=0:0"],
        cwd=root, input=names, stdout=subprocess.PIPE, check=True,
    ).stdout


def boot_archive(source, stage):
    boot = stage / "bootstrap"
    for rel in ("rescue", "lib", "dev", "proc", "sys", "tmp", "rom", "overlay", "newroot"):
        (boot / rel).mkdir(parents=True, exist_ok=True)
    for rel in BOOT_FILES:
        src = source / rel
        if not src.is_file() or src.is_symlink():
            raise ValueError(f"Missing trusted bootstrap file: {rel}")
        shutil.copy2(src, boot / rel)
    return cpio(boot, [".", *(str(path.relative_to(boot)) for path in sorted(boot.rglob("*")))])


def write_uimage(path, archive, stage):
    compressed = stage / "archive.gz"
    compressed.write_bytes(gzip.compress(archive, mtime=0))
    subprocess.run(
        ["mkimage", "-A", "arm64", "-O", "linux", "-T", "ramdisk",
         "-C", "gzip", "-n", "HH4000 " + path.stem, "-d", compressed, path],
        check=True,
    )
    uimage(path.read_bytes())


def build_images(root, bootstrap, output, stage, portable):
    if output.exists():
        raise ValueError("Choose a new output directory")
    output.mkdir(mode=0o700, parents=True)
    squashfs = output / "root.squashfs"
    subprocess.run(
        ["mksquashfs", root, squashfs, "-noappend", "-all-root", "-no-xattrs",
         "-comp", "xz", "-b", "131072", "-processors", "2", "-no-progress"],
        check=True,
    )
    if not 0 < squashfs.stat().st_size <= ROOT_LIMIT:
        raise ValueError("Root image exceeds the supported capacity")
    write_uimage(output / "bootstrap.uImage", bootstrap, stage)
    if portable:
        # The template has no per-unit inputs and stays out of the trial uploader.
        names = ["root.squashfs", "bootstrap.uImage", "ramtest.uImage"]
    else:
        checksum = digest(squashfs)
        header = f"HH4000-ROOT-1 {ABI} {squashfs.stat().st_size} {checksum}\n"
        (output / "firmware.hh4000").write_bytes(
            header.encode("ascii").ljust(512, bytes(1)) + squashfs.read_bytes()
        )
        names = ["root.squashfs", "bootstrap.uImage", "ramtest.uImage", "firmware.hh4000"]
    # The kernel handles consecutive newc archives in an initramfs.
    write_uimage(output / "ramtest.uImage", bootstrap + cpio(output, ["root.squashfs"]), stage)
    if (output / "ramtest.uImage").stat().st_size >= RAM_LIMIT:
        raise ValueError("The maintenance image does not fit its RAM load window")
    manifest = {
        "board": "FAST5689", "abi": ABI, "requires_personalization": portable,
        "files": {name: {"bytes": (output / name).stat().st_size, "sha256": digest(output / name)}
                  for name in names},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (output / "SHA256SUMS").write_text(
        "".join(f"{digest(output / name)}  {name}\n" for name in names + ["manifest.json"])
    )


def verify_template(template):
    manifest = json.loads((template / "manifest.json").read_text())
    if (manifest["board"], manifest["abi"], manifest["requires_personalization"]) != ("FAST5689", ABI, True):
        raise ValueError("Expected a redacted FAST5689 prebuilt template")
    for name in ("root.squashfs", "bootstrap.uImage"):
        path = template / name
        if path.is_symlink() or not path.is_file() or manifest["files"][name] != {
            "bytes": path.stat().st_size, "sha256": digest(path)
        }:
            raise ValueError(f"Template verification failed: {name}")


def local_input(source, root, rel, limit):
    if source.is_symlink() or not source.is_file() or not 0 < source.stat().st_size <= limit:
        raise ValueError(f"Expected a regular private input for {rel}")
    destination = root / rel
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"The template already contains {rel}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.parent.resolve() != destination.parent:
        raise ValueError(f"Unsafe input destination: {rel}")
    shutil.copyfile(source, destination)
    destination.chmod(0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    clean = sub.add_parser("clean")
    clean.add_argument("--build", required=True, type=Path)
    personalize = sub.add_parser("personalize")
    for name in ("template", "calibration", "scratchpad"):
        personalize.add_argument("--" + name, required=True, type=Path)
    for mode in (clean, personalize):
        mode.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="hh4000-prebuild-") as directory:
        stage = Path(directory).resolve()
        root = stage / "root"
        if args.action == "clean":
            clean_root(args.build / "rootfs", root)
            boot = boot_archive(args.build / "bootstrap", stage)
        else:
            verify_template(args.template)
            blob = (args.template / "bootstrap.uImage").read_bytes()
            uimage(blob)
            boot = gzip.decompress(blob[64:])
            subprocess.run(["unsquashfs", "-no-progress", "-d", root,
                            args.template / "root.squashfs"], check=True)
            local_input(args.calibration, root, CALIBRATION, 1024 * 1024)
            local_input(args.scratchpad, root, SCRATCHPAD, 1024 * 1024)
        build_images(root, boot, args.output, stage, args.action == "clean")


if __name__ == "__main__":
    main()
