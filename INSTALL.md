# Install HH4000-OpenWrt on a prepared FAST5689

The tested board is the Bell Home Hub 4000 **Sagemcom FAST5689 (BCM6858)**.
This port uses OpenWrt 24.10.4 ARM64 userspace with the matching vendor
4.1.52 kernel and drivers. The FAST5689E (Giga Hub) requires its own
compatibility and recovery testing.

| Starting point | Supported route |
| --- | --- |
| Factory Bell firmware and boot chain | Record the exact model and firmware revision, set up UART, and preserve the unit's backup. The public project has no validated conversion installer for this starting point. |
| Prepared FAST5689 with the project-compatible U-Boot, retained kernel and DTB, and the documented NAND layout | [First OpenWrt installation](#4-first-openwrt-installation-on-a-prepared-fast5689). |
| HH4000-OpenWrt is already installed | [Update an existing installation](#5-update-an-existing-installation). |

The lab conversion was done in stages. The development unit received a
compatible boot environment, booted an OpenWrt RAM system over Ethernet
TFTP, and wrote the OpenWrt system from Linux. A later maintenance boot
established the separate firmware and writable data layout. The files in
this guide assume that preparation is complete. See the
[installation record](docs/30-installed-openwrt.md) and
[separate storage layout](docs/32-separated-firmware-data.md).

## 1. Set up the serial console

Use a **3.3 V TTL UART** adapter at **115200 baud, 8 data bits, no parity,
1 stop bit (8N1), no flow control**. The
[HH4000 UART jig](https://github.com/up-n-atom/hubrxtx) connects without
soldering to the board. For direct wiring, unplug the router before opening
it. A fastener is hidden behind the display assembly. Avoid prying on the
display glass to reach it.

| Board pad | Signal at the router | Connect to |
| --- | --- | --- |
| T9 | RX, router input | Adapter TX at 3.3 V |
| T10 | TX, router output | Adapter RX |
| T13 | GND | Adapter GND |
| T11 | PWR | Leave disconnected |

Leave adapter VCC disconnected and power the router from its normal supply.
A 5 V microcontroller needs level conversion on its TX line. Check that you
can capture readable boot logs before relying on the console for recovery.
UART carries commands and logs. Use Ethernet or a verified file transfer
from the installed OS for firmware images.

The [Arduino Mega bridge](Arduino/hh4000_bridge) defaults to 115200 on both
links. For a different target, send the bridge a line such as
`@HH BAUD 9600`, or pass `--target-baud 9600` to the Python client. The
USB link stays at 115200. Resetting the Arduino restores the target default.

### UART reference photos

The microscope views show the signal leads and ground pad. Match your
board's pad labels to the table before connecting the adapter.

<a href="assets/uart-signal-pads.jpg"><img src="assets/uart-signal-pads.jpg" width="340" alt="Microscope view of the soldered UART signal leads and the unused T11 pad"></a>
<a href="assets/uart-ground-pad.jpg"><img src="assets/uart-ground-pad.jpg" width="340" alt="Microscope view of the black ground lead soldered to T13"></a>

<details>
<summary>Rear connector, cable routing, and Arduino shield</summary>

The development router routes the three UART leads through an opening in
the rear case to a detachable connector.

<a href="assets/uart-rear-overview.jpg"><img src="assets/uart-rear-overview.jpg" width="320" alt="Back of the HH4000 with the added UART harness routed around the recessed panel"></a>

- [Rear UART connector close-up](assets/uart-rear-connector.jpg)
- [Where the UART leads exit the case](assets/uart-cable-exit.jpg)
- [Arduino Mega UART prototype shield](assets/arduino-uart-shield.jpg)

The Arduino build is optional. During installation and updates, power
the router directly from its normal power adapter.

</details>

## 2. Obtain images for your own unit

Keep a verified off-device backup of your firmware, calibration, board
configuration and boot environment. Use the kernel and device tree from
that unit's matching firmware. Keep the retained recovery image accessible
throughout the installation.

| File | Purpose |
| --- | --- |
| `root.squashfs` | Read-only OpenWrt userspace installed in `owrt-root`. |
| `bootstrap.uImage` | Boot initramfs installed in `owrt-init`. It mounts the root and writable data volumes. |
| `ramtest.uImage` | Maintenance initramfs with an embedded root for the pre-installation RAM test. |
| `firmware.hh4000` | Root-only upgrade for a router with the firmware trial bootstrap already installed. |
| `manifest.json` / `SHA256SUMS` | Artifact integrity checks. |

The complete prebuild contains vendor runtime code and is a private review
artifact pending redistribution review. The repository supplies no
public binary download for these images. If you have a trusted redacted prebuilt
template, assemble a private copy on Linux with this repository's
[image preparation tool](tools/prepare_hh4000_prebuilt.py). It uses your own
`kernel_nvram.setting` and `scratchpad` extracted from your backup.
Keep the resulting personalized images private.

Both inputs come from the same FAST5689 you plan to install on.

| Private input | Where it came from in the original backup |
| --- | --- |
| `kernel_nvram.setting` | The `calib` UBI volume. |
| `scratchpad` | `conf/scratchpad` in the stock `filesystem1` UBIFS volume. |

    (cd /path/to/template && sha256sum -c SHA256SUMS)
    python3 tools/prepare_hh4000_prebuilt.py personalize \
      --template /path/to/template \
      --calibration /path/to/your/kernel_nvram.setting \
      --scratchpad /path/to/your/scratchpad \
      --output work/my-candidate

Run the Python command from the checkout root. The tool needs
`cpio`, `mkimage`, `mksquashfs` and `unsquashfs` on Linux.

### Build locally instead

The repo supplies the platform source and assembly scripts. For a full
candidate, prepare these inputs using the
[platform build notes](src/openwrt-hh4000/README.md#local-build-inputs)
and [research index](docs/README.md):

| Local input | Expected path or version |
| --- | --- |
| Prepared OpenWrt root tree | `work/openwrt-integrate/rootfs` or `work/openwrt-install/rootfs`; OpenWrt 24.10.4 `armsr/armv8` base, HH4000 runtime, LuCI and rescue files |
| Board-specific runtime and calibration | Your own compatible vendor filesystem at `work/rootfs` and extracted calibration/configuration under `work/ubi`; see `tools/build_openwrt_net.py` |
| Additional runtime executables and libraries | [Local binary list](src/openwrt-hh4000/local-binaries.txt); provide them in the prepared root or ignored overlay paths, with the ABI indicated in the platform notes |
| AArch64 musl cross-compiler | Official OpenWrt 24.10.4 SDK unpacked under `work/lan-fix/sdk` |
| ARM32 vendor-glibc build configuration | `work/display/live/build-settings.json` with `compiler`, `base_arguments`, and `tail_arguments`; see the platform notes |
| Package metadata inputs | `work/wan-firewall/package-manifest.json`, `work/wan-firewall/packages`, `work/wan-firewall/stock-module-order.json`, and `work/security-audit/source-manifest.json` |
| SKIPLOG build inputs | Matching vendor `xt_SKIPLOG.ko` in the prepared root's `lib/modules/4.1.52-5.02L.07`, OpenWrt libxtables 1.8.10 ABI 12, and the verified source archive below |

You also need Python 3, host GCC, ARM32 binutils (`arm-linux-gnueabi-strip`),
`cpio`, `mkimage` and SquashFS tools. For SKIPLOG, place the official
[iptables 1.8.10 source archive](https://netfilter.org/projects/iptables/files/iptables-1.8.10.tar.xz)
at `work/wan-firewall/iptables-1.8.10.tar.xz`. Verify this SHA-256 from the [OpenWrt iptables package recipe](https://github.com/openwrt/openwrt/blob/v24.10.4/package/network/utils/iptables/Makefile).

```text
5cc255c189356e317d070755ce9371eb63a1b783c34498fb8c30264f3cc59c9c
```

Some inputs require a prepared local environment from the lab workflow.
The public checkout alone cannot reconstruct that environment.

To build the images from source and private inputs, choose a fresh output directory:

```sh
python3 tools/build_openwrt_persistent.py --output work/my-candidate
```

The build or personalization step should produce all of the listed images
and the manifest. A clean build leaves Wi-Fi disabled until configured.

## 3. Validate the candidate in RAM

From the checkout root, prepare the exact files you plan to install:

```sh
python3 tools/hh_firmware_update.py prepare \
  --build work/my-candidate \
  --managed-paths src/openwrt-hh4000/persistent/managed-platform-paths.txt \
  --output work/hh-update-stage
python3 tools/hh_firmware_update.py check work/hh-update-stage
tar -czf work/hh-update-stage.tgz -C work hh-update-stage
```

Use the [maintenance RAM boot instructions](docs/43-data-preserving-firmware-updates.md#boot-maintenance-ram).
For a prepared unit without an installed OS, use the Ethernet TFTP option
with the matching retained kernel and DTB. UART carries commands and logs.
Check the TFTP byte counts against the staged files. Use the verified board
boot arguments from your backup with `hh.persist=0` and without
`hh.repartition=1`. Keep the boot settings temporary. Confirm
`HH_SWITCH_ROOT=RAM` on UART and `RAM` in `/tmp/hh-storage-mode`.
The mounted `/rom` must come from `/dev/loop0`. The RAM configuration is
temporary and the NAND data volume stays unmounted during the smoke test.

Check wired LAN and LuCI at `192.168.1.1` with a directly connected client,
then set a root password and configure the WAN before attaching upstream
networks. Confirm DHCP, DNS and management access. Configure Wi-Fi
credentials locally and check all intended radios and ports. If the panel
is disabled, expect the boot greeting to clear once Linux initializes the
panel.

## 4. First OpenWrt installation on a prepared FAST5689

1. Confirm the board can boot the retained kernel and DTB from NAND and has
   a working UART recovery prompt. The saved boot configuration must
   already select the project's persistent layout and the named OpenWrt
   firmware volumes. Stop if the board uses the factory Bell layout.
2. Match the firmware container (UBI 0 on MTD 3), the retained boot
   container (UBI 1 on MTD 2), and the separate writable `owrt-data`
   container (UBI 2 on MTD 4) against the
   [storage layout](docs/32-separated-firmware-data.md). This procedure
   requires existing `owrt-root`, `owrt-init`, `owrt-kernel` and `owrt-dtb`
   volumes and an initialized `owrt-data` with its `upper` directory.
   Provisioning blank NAND or changing the partition table is outside
   this procedure.
3. After the RAM smoke test, transfer the verified update stage into RAM
   as described in the [preflight procedure](docs/43-data-preserving-firmware-updates.md#preflight-and-optional-installation).
   Run `sh /tmp/hh-update-stage/update.sh --preflight`. Keep the verified
   backup off-device. Proceed only after `HH_UPDATE_PREFLIGHT_OK` and a
   check that the target names, hashes and volumes agree with your plan.
4. With direct power and the maintenance console still connected, run
   `sh /tmp/hh-update-stage/update.sh --install`. Wait for
   `HH_UPDATE_READBACK_OK_DATA_PRESERVED` before rebooting normally.
   The retained kernel and DTB should load the new bootstrap and root.
5. Confirm `HH_SWITCH_ROOT=persistent` on the console and `persistent`
   in `/tmp/hh-storage-mode`. Set your root password on the isolated
   LAN and configure Ethernet WAN, Wi-Fi and LuCI. Test a reboot with
   the TFTP server stopped. Keep the working RAM image and off-device
   backups available for recovery.

## 5. Update an existing installation

If your installed bootstrap supports firmware trials, use [System ? HH4000 Firmware](docs/43-data-preserving-firmware-updates.md#root-image-uploads) for root-only uploads. For bootstrap changes or earlier builds, use the [data-preserving procedure](docs/43-data-preserving-firmware-updates.md)
from the tested RAM image. Complete `--preflight`, copy its verified backups off the device, and run the install stage only
after confirming the board, ABI, volume names and recovery route. The
preflight backup is visible under /overlay/.hh-updates after normal boot.
The updater refreshes the OpenWrt root and bootstrap and only the listed
managed files in the writable overlay. The separate data volume keeps
configuration, user panel scripts, SSH keys and installed packages.

After returning to the installed system, verify that management, routing
and your saved configuration work. Test a normal reboot and retain the
backups and previous known-good image. If the new image fails to boot, use
UART and the same maintenance RAM route to recover the saved system volumes.
