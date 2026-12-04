#README.md  ver 19
# POC Raspberry Pi deployment

The concise technician procedure is maintained in
`docs/raspberry_pi/POC_Raspberry_Pi_Technician_Guide.md`.

## Supported starting point

- Raspberry Pi 3B or later.
- Raspberry Pi OS 64-bit with Desktop (labwc/Wayland). Use a current fresh image
  or a previously verified working clone; do not unnecessarily upgrade it.
- Original official Raspberry Pi Touch Display (800 x 480 native), official
  7-inch Touch Display 2 (720 x 1280 native), or generic HDMI.

Both official DSI panels use firmware autodetection (`display_auto_detect=1`).
The common session helper chooses orientation from the detected native mode.
The former `--display` options, including the project-specific Waveshare
installation mode, are superseded. Generic HDMI is left unrotated. The helper
assumes one DSI panel; mixed DSI/HDMI layout and Plymouth behaviour are not
qualified. Previous Pi 3B+ Touch 2 warm-reboot detection failures were fixed
with an explicit overlay; extended qualification of the new common image on
that hardware is still required before production promotion.

## Install

For the initial full installation, copy or extract the complete tree directly
to the live runtime path:

```text
/home/poc/Runtime
```

After transfer, `/home/poc/Runtime/poc.py` must exist directly; do not leave an
extra `PlatformOperatorsConsole` directory level inside Runtime.

Keep the platform safely disabled and close POC and Visualizer. Back up the
working boot media. Before using a production console, ensure no other motion
controller or Visualizer autostart competes with POC.

Open a terminal and run:

```bash
cd /home/poc/Runtime
chmod u+x raspi/*.sh
sudo ./raspi/setup-console.sh --mode production
```

For a Visualizer or development Pi whose existing network configuration must
remain unchanged, instead run:

```bash
sudo ./raspi/setup-console.sh --mode test
```

The role must be explicit. Both modes install the same common display
configuration, runtime, and dependencies. Production mode configures permanent
platform/development Ethernet profiles, established PoE fan thresholds,
desktop autologin, POC autostart and the normal POC desktop launcher. Test mode
leaves the saved network profiles, Wi-Fi settings, existing PoE settings and
desktop login policy unchanged, disables the managed POC autostart, removes the
normal POC launcher and installs **Test Poc**. It does not reverse a previous
permanent production network setup or a previously installed Wi-Fi-off service.
Visualizer shortcuts/autostart are not modified in either mode. Production
removes the managed Test Poc shortcut and the exact managed sudoers permission
for the selected user if present.

The installer uses the desktop user that invoked `sudo`. If it is run directly
from a root shell, specify the existing desktop user with `--user NAME`.

By default apt update/install runs only if a required package is absent. To
configure an already qualified OS without any package changes, add
`--no-package-change`; dependencies are checked and missing ones abort setup.
For an intentional OS full upgrade, add `--full-upgrade` instead. These options
are mutually exclusive. Example on an existing verified clone:

```bash
sudo ./raspi/setup-console.sh --mode test --no-package-change
```

Version checking and the display/physical-control regression tests normally
must pass. `--allow-version-mismatch` is permitted only with `--mode test`.
It reports repository-wide version discrepancies and allows missing unrelated
test files (including an absent physical-controls regression file). Required
installer files, the declared POC runtime dependency inventory, dependency
imports, the common display tests and any present physical-controls test must
still pass. This is for installation/display testing on an older or partial
checkout, not approval to operate motion with incompatible application files.

`/home/poc/Runtime` is the authoritative live application directory from the
initial upload onward. The installer can still be run from another complete
source tree and will copy it into Runtime for compatibility, but a separate
staging directory is not part of the normal installation or update procedure.

Reboot after successful installation. In production POC starts full screen
after desktop login. When the platform is fully deactivated, press Escape to
close POC and return to the desktop for maintenance. Exit is refused while the
platform is active or transitioning. POC is started by the desktop autostart
entry; it is not installed as a system service. Both installation roles install
common desktop rotation, the fitted wallpaper, adaptive Plymouth theme and
portable initramfs. Production Ethernet profiles activate immediately in a
local session or are prepared for the next reboot over SSH, including any
requested Wi-Fi shutdown. SSH detection checks both the session environment
and process ancestry, so it remains effective when `sudo` removes SSH variables.
The installer never reboots automatically. Rerunning setup preserves the deployed
`poc_config_local.json`, `raspi/network-config.conf` and local telemetry INIs.
The tracked `poc_config.json` may update because it is the canonical template.

## Updating with a delta ZIP

**One-time migration when moving an existing pre-v249 Pi to v249 or later:** before
overwriting or hard-resetting the old tracked `poc_config.json`, preserve its
machine-specific values as the new local runtime file:

```bash
cd /home/poc/Runtime
test -f poc_config_local.json || cp -a poc_config.json poc_config_local.json
```

Do this before the first v249 `git reset --hard`, pull workflow that replaces
tracked files, or manual upload of the new canonical `poc_config.json`.
Afterwards `poc_config_local.json` is gitignored and survives normal repository
updates. Fresh installations need no manual copy; first POC startup creates the
local file from canonical and shows an informational dialog.

**v254 motion convention candidate:** the selected Chair V3 or Ground-Loading
platform requires rider-right Festo valve 0; Chair V2 and Falcon are deferred.
Preserve the machine-local configuration. Do not change its valve-side value
merely to bypass validation; verify physical wiring and perform the separate
v254 commissioning checks before enabling motion. The v255 installer does not
change any v254 application code, qualification or safety policy. Visualizer
compatibility with Twin v2 also requires separate qualification.

Delta ZIP contents are relative to the runtime root so the directory structure
is easy to inspect and compare after extracting on Windows. Upload each changed
file with WinSCP to its matching path beneath `/home/poc/Runtime`. Transfer
shell scripts in binary mode so WinSCP does not change their LF line endings.

After uploading, run:

```bash
cd /home/poc/Runtime
chmod u+x raspi/*.sh
python3 version_check.py
```

The installer is not required for normal delta updates.

For the v255 system-facing update, apply the delta to a complete v254 checkout
and rerun setup for the intended role, e.g. on the qualified Visualizer clone:

```bash
cd /home/poc/Runtime
sudo ./raspi/setup-console.sh --mode test --no-package-change
```

Use `--mode production` instead for a dedicated production console. If only
existing display settings need updating, use `configure-display.sh` as described
below. Do not maintain a parallel staging copy as another application tree.

When changing an existing production installation from `/opt/poc` for the first
time, upload the complete current tree to `/home/poc/Runtime`, then run:

```bash
cd /home/poc/Runtime
chmod u+x raspi/*.sh
./raspi/switch-to-runtime.sh
python3 version_check.py
```

The switch changes only the desktop autostart entry. It does not delete or
modify `/opt/poc`, which can remain temporarily as a fallback.

Confirm the live launcher after switching:

```bash
grep '^Exec=' ~/.config/autostart/poc.desktop
```

It must point to `/home/poc/Runtime/raspi/start_console.sh` (the desktop entry
may quote the executable path). In test mode the managed POC entry is absent.

## Legacy physical-control panel

The current PCB GPIO mapping remains the default. On an original hand-wired
Raspberry Pi control panel, edit the deployed `/home/poc/Runtime/poc_config_local.json`
and set:

```json
"use_legacy_pi_pins": true
```

Restart POC after changing this value. The legacy BCM mapping is Dispatch 18,
Pause 17, VR Reset 23, Activate 22, encoder A/B 9/11 and encoder push 26.
The legacy panel has **no physical load switch**. POC therefore does not register
or read a load GPIO in legacy mode; load starts at Normal and the operator uses
the touchscreen **Normal** / **Full** load buttons. Current PCB systems must
leave `use_legacy_pi_pins` false (the default).

This is an application configuration change only; rerunning
`raspi/setup-console.sh` is not required.

`poc_config.json` is repository-owned and should not be edited for a specific
machine. POC requires `poc_config_local.json` to contain the same recursive
fields and JSON field types as canonical; values may differ. A discrepancy is
reported at startup and blocks operation until the local file is updated.

## Platform and development networks

POC uses two simultaneous NetworkManager Ethernet profiles:

- the built-in Ethernet port is `192.168.0.3/24` on the private platform
  network, with no gateway or DNS;
- the configured development interface (default `eth1`) uses DHCP and supplies
  the default route whenever it is connected.

The static profile is bound to the configured interface (normally `eth0`),
not its MAC address. The network utility clears legacy MAC bindings on the
managed profiles; the legacy `PLATFORM_MAC` setting is ignored.

The DHCP profile is bound to the `DEVELOPMENT_INTERFACE` in
`raspi/network-config.conf` (default `eth1`) but deliberately has no MAC
restriction. A replacement USB Ethernet adapter can therefore use it whenever
Linux presents it under that configured interface name. The private and
development networks must use different IPv4 subnets.

`setup-console.sh --mode production` invokes network configuration automatically.
A local setup activates the profiles immediately. When setup detects SSH, it
uses deferred activation: the profile definitions are written without disturbing
the current connection and take effect on reboot. The standalone maintenance command is:

```bash
cd /home/poc/Runtime
chmod u+x raspi/configure-network.sh
sudo ./raspi/configure-network.sh
```

The script disables autoconnect on the superseded NetworkManager profiles but
does not delete them. If `eth1` is absent, the static platform profile is still
activated and the unrestricted DHCP profile is retained for the next USB
Ethernet adapter. If Wi-Fi is enabled, the script asks whether to disable it;
pressing Enter accepts the recommended appliance setting. Choosing no leaves
Wi-Fi unchanged. In deferred mode, accepting the prompt installs a root-owned
one-shot service that switches the Wi-Fi radio off at the next boot. Wi-Fi
remains active until that reboot. If `eth1` is absent, the script prints a
warning to connect the USB Ethernet adapter before rebooting and disabling
Wi-Fi.

To prepare changes manually without interrupting an SSH connection:

```bash
sudo ./raspi/configure-network.sh --defer-activation
```

At desktop startup, `network_check.py` verifies that the configured platform
interface exists and has the expected IPv4 address. On a mismatch, POC does not
start and a graphical **Platform network needs configuring** message is shown.
The absence of `eth1` is not an error.

Check the result with:

```bash
nmcli -f DEVICE,TYPE,STATE,CONNECTION device
ip -br address
ip route
```

The SHS address is configured in `poc_config_local.json`; the canonical
deployment default is `192.168.0.4`. The Festo controller remains
`192.168.0.10`.

### Visualizer and test mode

Use `--mode test` to preserve the working Visualizer network and install the
existing **Test Poc** launcher. It uses the temporary in-memory NetworkManager
profile for the address from `raspi/network-config.conf`, and restores the
previously active connection on normal exit; reboot also removes the temporary
profile. It never changes the saved Visualizer connection. Do not run Test Poc
while another console is using the same platform IP on the same network.
See the technician guide for the standalone launcher installation and recovery.

## Original 800 x 480 Touch Display

POC automatically loads the compact layout when the physical
screen geometry is 800 x 480 or smaller. The normal layout remains in use at
1280 x 720 and 1280 x 800. The compact interface provides Ride Control, Input
Control, Platform Output, Platform Selection and Debug. Transform Viewer is
not available on the compact screen because its plots are not useful at that
resolution.

For development, selection can be forced independently of screen size:

```bash
POC_COMPACT_UI=1 python3 poc.py --fullscreen
```

Use `POC_COMPACT_UI=0` to force the standard layout.

The original 800 x 480 official Touch Display uses automatic detection and
normal orientation. If it shows the firmware rainbow screen and then goes dark,
check detection before forcing an overlay:

```bash
kmsprint -m
grep -nE '^\[|display_auto_detect|dtoverlay|ignore_lcd|disable_touchscreen' /boot/firmware/config.txt
for connector in /sys/class/drm/card*-DSI-*; do
    echo "$connector: $(cat "$connector/status" 2>/dev/null)"
done
sudo dmesg | grep -iE 'dsi|touch|panel|drm|vc4'
```

No Waveshare overlay should be enabled when using an official Touch Display.

## Logs and manual launch

The runtime log is:

```text
~/.local/state/poc/poc.log
```

At startup, a log larger than 10 MiB is moved to `poc.log.1`; only the current
log and one previous log are retained.

To start the appliance manually (with the platform network already configured):

```bash
~/Runtime/raspi/start_console.sh
```

For a normal development window:

```bash
cd ~/Runtime
python3 poc.py
```

## Display notes

The Raspberry Pi Touch Display 2 has a portrait-native panel. The common
session helper detects the preferred native mode (720 x 1280) and applies
Wayland `transform 90`, presenting a 1280 x 720 landscape desktop and mapping
touch input to the rotated display. The original 800 x 480 panel uses normal
transform; both use scale 1. Do not add a `video=...rotate=...` argument to
`/boot/firmware/cmdline.txt`: testing showed it did not rotate the KMS/Plymouth
canvas and is unnecessary for the desktop. The POC UI requires at least
1100 x 700 pixels for its standard layout, so 1280 x 720 meets its minimum.

To configure displays independently of packages, networking and POC autostart:

```bash
cd ~/Runtime
sudo ./raspi/configure-display.sh
sudo reboot
```

The helper enables firmware auto-detection, removing inherited explicit
project DSI overlays. The original boot config is backed up as
`config.txt.before-poc-common` when first changed. The login entry
`~/.config/autostart/poc-display.desktop` applies rotation and fitted wallpaper.
To prevent a competing transform it backs up and clears the previous Kanshi
configuration, including custom HDMI layouts, under
`~/.config/poc/installer-backups/`. The old standalone display-test autostart
is removed; other applications are not changed. POC applies and verifies the
display again before checking networking and launching Qt.

Required assets are the normal 1280 x 720 wallpaper and the 720 x 1280
`poc_splash_touch2_boot.png`, which contains the complete landscape artwork
rotated 90 degrees counter-clockwise. Plymouth continues to see the native
720 x 1280 boot canvas, so the `poc-common` theme draws that image at `(0,0)`
without scaling. On other canvases it uses the stock Pi script/artwork.
`/etc/plymouth/plymouthd.conf` sets `DeviceScale=1` to prevent DPI scaling and
cropping. `/etc/initramfs-tools/conf.d/99-poc-portable` sets `MODULES=most` so
boot display drivers are available when the image moves between Pi models.
The original stock and previous custom themes are left intact.

After an OS update, the active Plymouth theme may revert to `pix`. Report
configuration as the desktop user (without sudo):

```bash
python3 ~/Runtime/raspi/display_config.py --report
```

The report includes detected mode, actual/expected rotation, Plymouth theme,
scale, override and artwork checks. It does not verify the actual boot image
contents or physical appearance. To refresh/repair the splash and rebuild all
existing initramfs images, without changing packages or networking:

```bash
cd ~/Runtime
sudo ./raspi/install-display-assets.sh --repair
sudo reboot
```

An explicit repair refreshes the theme from the currently installed `pix`
script and repository artwork, including if only theme selection was reset.
Do not interrupt initramfs rebuilding. There is no automatic repair at boot.
The splash installer saves the previous theme/configuration/override under
`/var/lib/poc-common-display`; to restore those settings:

```bash
sudo ./raspi/install-display-assets.sh --restore
sudo reboot
```

This restores splash settings only, not desktop rotation or networking.

Use `wlr-randr` in the desktop session to check output mode and transform.
The common display log is `~/.local/state/poc-display/display.log`. If the
on-screen keyboard remains enabled after using Control Centre, disable it
with `sudo raspi-config` under **Display Options > Onscreen Keyboard > Always
Off**, then reboot. Do not introduce a panel-specific overlay without
investigating display hardware, cable, firmware and kernel detection first.

## Maintenance desktop launcher

Production setup creates or refreshes the desktop shortcut automatically. It
uses absolute runtime paths:

```ini
Exec=/home/poc/Runtime/raspi/start_console.sh
Path=/home/poc/Runtime
Icon=/home/poc/Runtime/images/POC.png
```

The launcher is executable and can be used to restart POC after exiting while
the platform is fully deactivated. Its normal location for the `poc` user is
`/home/poc/Desktop/POC.desktop`; the installer honours a different Desktop
directory configured through `xdg-user-dir`.

To create or repair only the production launcher without rerunning the full installer:

```bash
cd /home/poc/Runtime
chmod u+x raspi/install-desktop-launcher.sh raspi/start_console.sh
sudo ./raspi/install-desktop-launcher.sh --user poc
```

## Safe GPIO bring-up

Keep motion output disabled or otherwise made safe for initial testing. Run:

```bash
cd ~/Runtime
python3 version_check.py
python3 -m pytest -q tests/test_physical_controls.py tests/test_common_display.py
```

Then verify each BCM input and its idle/active level using the pin map in the
physical-controls handoff. Confirm LOAD startup state and encoder direction
before enabling platform output. The new installer does not qualify v254 motion.
