#POC_Raspberry_Pi_Technician_Guide.md  ver 16

# POC Raspberry Pi Technician Guide
## 1. Raspberry Pi environment

POC is supported on Raspberry Pi 3B or later using the current 64-bit Raspberry
Pi OS with Desktop. The standard desktop user is `poc` and the live application
is installed at:

```text
/home/poc/Runtime
```

After transfer, `/home/poc/Runtime/poc.py` must exist directly; do not leave an
extra `PlatformOperatorsConsole` directory level inside Runtime.
In production mode POC starts full screen after desktop login. When the platform is fully
deactivated, press **Escape** to close it and return to the desktop. Exit is
refused while the platform is active or transitioning. The startup entry calls
`raspi/start_console.sh`; the runtime log is:

```text
/home/poc/.local/state/poc/poc.log
```

POC is a desktop-autostart application, not a system service. Application code,
configuration and normal updates remain under `/home/poc/Runtime`; `/opt/poc`
is not the live runtime.
Both official Raspberry Pi Touch Displays (800 x 480 and 720 x 1280 native)
and generic HDMI use firmware auto-detection. The common display helper applies
normal orientation to the original Touch and transform 90 to the 7-inch Touch 2.
The former Waveshare-specific and explicit Touch 2 installer modes are retired.
Single-display operation is the target; mixed DSI/HDMI is not qualified.
Extended Touch 2 warm-reboot qualification on Pi 3B/3B+ remains required.
At 800 x 480 or below, the compact interface provides Ride Control, Input Control,
Platform Output, Platform Selection and Debug; Transform Viewer is not
available at compact resolution. The standard interface is used at 1280 x 720
and 1280 x 800.
Relevant configuration files are:

- `poc_config.json`: Git-tracked canonical configuration/template; do not use
  it for machine-specific values.
- `poc_config_local.json`: complete machine-local runtime configuration; ignored by Git.
- `raspi/network-config.conf`: Pi Ethernet interface roles and static platform IP.
- `file_versions.txt`: expected versions of all tracked runtime files.

GPIO controls are serviced by POC on the Pi. Keep the motion platform disabled
or otherwise made safe during installation and control testing.

Current PCB wiring is the default. For the original hand-wired panel, set
`"use_legacy_pi_pins": true` in `/home/poc/Runtime/poc_config_local.json` and restart
POC. Legacy BCM pins are Dispatch 18, Pause 17, VR Reset 23, Activate 22,
encoder A/B 9/11 and encoder push 26. There is no legacy load switch: load
starts at Normal and must be selected with the touchscreen **Normal** / **Full**
buttons. Leave the flag false on current PCB hardware. No installer rerun is
required for this setting.
## 2. Software installation and updating
### Fresh installation

Start with a current or qualified working Raspberry Pi OS 64-bit Desktop
(labwc/Wayland) image. Back up the boot media and keep motion safely disabled.
Close POC and Visualizer before installation. Extract the
complete package on the maintenance PC and upload its complete contents to:

```text
/home/poc/Runtime
```

Select the installation role explicitly. For a production console:

```bash
cd /home/poc/Runtime
chmod u+x raspi/*.sh
sudo ./raspi/setup-console.sh --mode production
```

For a Visualizer/development console that must retain its networking:

```bash
sudo ./raspi/setup-console.sh --mode test
```

Both roles install the same runtime and common display configuration. Production
sets permanent Ethernet roles, established PoE cooling thresholds, desktop
autologin, POC autostart and the normal desktop launcher. It removes the managed
Test Poc shortcut and its exact managed passwordless rule for this user if
present. Test mode preserves saved networking, Wi-Fi, PoE settings and login
policy, removes the managed POC autostart/normal launcher and installs **Test
Poc**. It does not reverse permanent production networking or an earlier Wi-Fi-off
service. Visualizer shortcuts/autostart are preserved in both modes; disable
any competing Visualizer autostart manually before production commissioning.

The default package policy checks installed dependencies and runs apt only when
required packages are missing. On an already qualified OS, add the exact
`--no-package-change` option to guarantee no apt operations:

```bash
sudo ./raspi/setup-console.sh --mode test --no-package-change
```

Missing dependencies abort setup with this option. `--full-upgrade` explicitly
requests an OS upgrade and is mutually exclusive with `--no-package-change`.
If invoking from a root shell, specify the existing desktop user with `--user poc`.

Repository version validation is strict by default. Only on a test console,
`--allow-version-mismatch` makes repository-wide version discrepancies advisory
and permits absent unrelated tests. Required installer/runtime files, Python
imports, common-display regressions and any present physical-control tests
remain mandatory. This does not authorize operation of incompatible motion code.

Production setup configures both Ethernet roles using the configured interface
names; no Ethernet MAC address is stored or matched. If Wi-Fi is enabled, the
technician is prompted to disable it. Local setup activates the profiles
immediately; setup over SSH defers activation and any requested Wi-Fi shutdown
until reboot. SSH detection checks process ancestry as well as the environment.
The installer never reboots automatically. Rerunning setup preserves the
machine-local POC configuration, local telemetry INIs and network-config.conf.
Reboot when installation completes.
`/home/poc/Runtime` is the authoritative live tree from the initial upload
onward. Although the installer retains compatibility with being run from a
different complete source tree, a separate staging directory is not required.
Apply subsequent delta ZIPs beneath Runtime. If a system-facing update
explicitly requires the installer, run
`/home/poc/Runtime/raspi/setup-console.sh` from the Runtime root with the
intended `--mode`.
### Applying a delta update

When upgrading an existing pre-v249 installation for the first time, preserve
its current machine-specific config **before** replacing the tracked canonical
file:

```bash
cd /home/poc/Runtime
test -f poc_config_local.json || cp -a poc_config.json poc_config_local.json
```

After v249, `poc_config_local.json` is the only runtime configuration and is
ignored by Git. Fresh installations create it automatically from canonical on
first POC startup. At every startup, canonical and local must have identical
recursive field names and JSON field types; values may differ. A mismatch
blocks startup and lists missing, extra or type-mismatched fields. There is no
automatic merge.

**v254 motion candidate:** Chair V3 and Ground-Loading require rider-right
Festo valve 0; Chair V2 and Falcon are deferred. Do not automatically change
local valve mapping to satisfy validation. Verify the physical wiring and
complete the separate commissioning checks before enabling motion. Twin v2
compatibility must be separately verified with the Visualizer. v255 changes
installation only, not v254 application behaviour.

Delta ZIP paths are relative to `/home/poc/Runtime`. The normal Windows/WinSCP
procedure is:

1. Extract the ZIP on Windows and review differences if required.
2. Upload every supplied file to the matching path below
   `/home/poc/Runtime`, preserving the directory structure.
3. Do not overwrite `poc_config_local.json`; it is machine-local and untracked.
4. On the Pi, restore permissions and validate the complete runtime:
```bash
cd /home/poc/Runtime
chmod u+x raspi/*.sh
find raspi/assets -type d -exec chmod 755 {} \; 2>/dev/null || true
find raspi/assets -type f -exec chmod 644 {} \; 2>/dev/null || true
python3 version_check.py
```
`VERSION CHECK OK` is required for normal installation and production use.
An explicit test-mode version override is for display/installer testing only. Do not rerun the installer
for a normal delta update. Exit and restart POC after Python-only changes.
Reboot only when the release changes display, networking, OS/session settings,
or another system-facing component that explicitly requires it.

Only releases that explicitly change Pi system configuration require setup to
be rerun. In that case:

```bash
cd /home/poc/Runtime
sudo ./raspi/setup-console.sh --mode production --no-package-change
```
Use `--mode test` instead on the Visualizer clone. For display-only maintenance
use `sudo ./raspi/configure-display.sh` (see section 4).
After an older production installation has been switched from `/opt/poc`, confirm the
desktop autostart entry with:

```bash
grep '^Exec=' /home/poc/.config/autostart/poc.desktop
```

It must report `/home/poc/Runtime/raspi/start_console.sh`.

For a manual application test:

```bash
cd /home/poc/Runtime
python3 poc.py
```

Production setup creates the maintenance desktop launcher automatically, normally
at `/home/poc/Desktop/POC.desktop`. Its important entries are:
```ini
Exec=/home/poc/Runtime/raspi/start_console.sh
Path=/home/poc/Runtime
Icon=/home/poc/Runtime/images/POC.png
```

If repairing it manually, make both the launcher and target executable:

```bash
cd /home/poc/Runtime
chmod u+x raspi/install-desktop-launcher.sh raspi/start_console.sh
sudo ./raspi/install-desktop-launcher.sh --user poc
```
## 3. Connecting and configuring the network

POC uses two separate Ethernet networks. They must use different IP subnets.

| Interface | Purpose | Configuration |
| --- | --- | --- |
| `eth0` | Private platform network | `192.168.0.3/24`, no gateway or DNS |
| `eth1` | Development/maintenance network | DHCP, supplies the default route |

The private network normally contains:

- POC Raspberry Pi: `192.168.0.3`
- SHS simulator PC: `192.168.0.4`
- Festo controller: `192.168.0.10`
The SHS address is configurable in `poc_config_local.json`. The platform interface,
static address and development interface are configured in
`raspi/network-config.conf`. `PLATFORM_INTERFACE=eth0` is authoritative; POC no
longer identifies the platform Ethernet adapter by MAC address. A legacy
`PLATFORM_MAC=` line left by an older installation is ignored.
Before installation, connect the USB Ethernet adapter if it is available.
Production setup runs network configuration automatically; test mode does not. From a local session it
activates the profiles immediately. From an SSH session it writes the profiles
without interrupting the live connection and they activate on the next boot.
The standalone maintenance command remains:

```bash
cd /home/poc/Runtime
chmod u+x raspi/configure-network.sh
sudo ./raspi/configure-network.sh
```
The script verifies that the configured platform interface (normally `eth0`) is
Ethernet, assigns the configured static address and clears any MAC binding left
on the managed **POC Platform Static** profile by older POC releases. It assigns
an unrestricted DHCP profile to `eth1`. The DHCP profile also has no MAC
restriction, so a replacement USB Ethernet adapter can use it whenever Linux
presents it under the configured development interface name. Absence of `eth1`
is allowed; its DHCP profile activates when an adapter is connected later.
If NetworkManager reports Wi-Fi enabled, the script asks whether to disable it
for appliance operation. Pressing Enter accepts the recommended setting;
answering no leaves Wi-Fi enabled. During an SSH/deferred installation,
accepting the prompt installs a root-owned one-shot service that disables the
Wi-Fi radio at the next boot instead of terminating the current session. Wi-Fi
therefore remains available until the technician manually reboots. If `eth1`
is absent, connect the USB Ethernet adapter before rebooting or choose to leave
Wi-Fi enabled.
For a standalone deferred update over SSH, use:

```bash
sudo ./raspi/configure-network.sh --defer-activation
```

Verify the result:

```bash
nmcli -f DEVICE,TYPE,STATE,CONNECTION device
ip -br address
ip route
```

There should be a `192.168.0.0/24` route through `eth0` and only one default
route, through `eth1`. Test the private devices as appropriate:

```bash
ping -c 3 192.168.0.4
ping -c 3 192.168.0.10
```
At POC startup, `network_check.py` verifies that the configured platform
interface exists and has the IPv4 address from `raspi/network-config.conf`. It
waits briefly for NetworkManager during desktop startup. A missing interface or
wrong address prevents POC starting and displays **Platform network needs
configuring**. The check does not inspect or compare the Ethernet MAC address.

The previous NetworkManager profiles are retained but their autoconnect is
disabled. List all profiles for diagnosis or recovery with:

```bash
nmcli connection show
```

### Temporary Test Poc launcher

A development/visualizer Pi can use the normal platform IP temporarily without
changing its saved NetworkManager configuration. This launcher is installed by `setup-console.sh --mode test` and is not
installed in production mode. To install or refresh it independently on a test Pi:

```bash
cd /home/poc/Runtime
chmod u+x raspi/start-test-poc.sh raspi/install-test-poc-launcher.sh raspi/test-poc-network-helper.sh
sudo ./raspi/install-test-poc-launcher.sh --user poc
```

Rerun this installer after an update that changes the Test Poc privileged
helper or its permission model; copying the Runtime files alone does not update
the root-owned helper under `/usr/local/libexec`.

The installer does not download or install packages and therefore does not
require internet access. It also installs a root-owned fixed-function network
helper at `/usr/local/libexec/poc-test-network-helper` and a validated
`/etc/sudoers.d/poc-test-poc-network` rule for the selected desktop user. The
rule grants passwordless execution of that helper only; it does not grant
passwordless `nmcli`, `arping`, a shell, or the user-writable Runtime script.
The installer itself must therefore be run once with `sudo`, but normal **Test
Poc** launches do not request an administrator password.

If Zenity is already installed, **Test Poc** uses a touch/mouse **Continue /
Cancel** confirmation dialog. If Zenity is unavailable, it falls back to the
terminal `y`/`yes` prompt. Closing the Zenity dialog or selecting **Cancel**
leaves the network unchanged.

The desktop then contains **Test Poc**. Clicking it opens a terminal and shows
the current `eth0` profile/address and the POC test address read from
`raspi/network-config.conf`. After confirmation, the root-owned helper performs
only the temporary NetworkManager operations needed by Test Poc, without a
password prompt.

The launcher creates an in-memory NetworkManager connection named **POC Test
Temporary** using `nmcli connection add save no`. The saved visualizer profile
is not edited. POC starts through the normal `start_console.sh` with no display
override: the same automatic display/layout selection as normal POC startup is
used. An 800 x 480 display therefore selects the compact interface, while Touch
Display 2 (1280 x 720) and supported HDMI resolutions use their normal POC
layouts.

When POC exits normally, the temporary profile is deleted and the previously
active `eth0` profile is reactivated. If the test is interrupted, rebooting the
Pi removes the in-memory profile and restores normal saved NetworkManager
configuration.

If `arping` is installed, Test Poc performs duplicate-IP detection before
activating the POC address. Whether or not that utility is available, never run
the test Pi on the same platform LAN while another POC is using the same IP
address (normally `192.168.0.3`).

If POC does not see SHS but a diagnostic client does, first verify that the
running console and the test both use the live runtime:

```bash
pid="$(pgrep -f 'python3 .*poc.py' | head -n 1)"
readlink -f "/proc/$pid/cwd"
grep -A6 '"sim_host_service"' /home/poc/Runtime/poc_config_local.json
```

The working directory must be `/home/poc/Runtime` and the normal SHS address is
`192.168.0.4` on UDP port `10040`.
## 4. Common Touch Display maintenance

The original Touch Display is native 800 x 480 and uses normal orientation.
Touch Display 2 is portrait-native (720 x 1280) and uses transform 90 to present
1280 x 720 landscape. Both use scale 1 and firmware automatic detection.
The session helper applies rotation at graphical login; `start_console.sh`
verifies it again before POC starts. Do not add a kernel `video=...rotate=...`
argument. The installer backs up and clears the existing Kanshi configuration
(including custom HDMI layouts) to avoid competing transforms, and replaces the
old standalone test-display autostart. Backups are under
`~/.config/poc/installer-backups/`; boot config is backed up as
`config.txt.before-poc-common` if changed. Other application launchers are not
changed.

To configure the display independently of packages, networking or POC autostart:

```bash
cd /home/poc/Runtime
sudo ./raspi/configure-display.sh
sudo reboot
```

The wallpaper is a normal 1280 x 720 landscape PNG fitted at login. The
Touch 2 Plymouth PNG is 720 x 1280, made by rotating the complete landscape
artwork 90 degrees counter-clockwise. The `poc-common` theme draws the custom
image at native size on a 720 x 1280 canvas and uses the original Pi script
on other canvases. `DeviceScale=1` prevents cropping; the
`/etc/initramfs-tools/conf.d/99-poc-portable` override sets `MODULES=most`.
This allows the same image to carry the early display drivers for both panels.
The original stock and previous custom themes are left intact.

After an OS update the selected theme may revert to `pix`. Run the report as
`poc` in the graphical session:

```bash
python3 ~/Runtime/raspi/display_config.py --report
```

If Plymouth reports a mismatch or the boot splash is wrong, repair it:

```bash
cd /home/poc/Runtime
sudo ./raspi/install-display-assets.sh --repair
sudo reboot
```

The repair refreshes the custom theme from the current stock Pi theme and
repository artwork, restores the configuration, and rebuilds existing initramfs
images. It does not change packages or networking. To restore the previous
splash settings, use `sudo ./raspi/install-display-assets.sh --restore` and
reboot. This does not restore desktop rotation. Do not interrupt an initramfs
rebuild. See `raspi/README.md` for more diagnostics.

To disable the on-screen keyboard, run `sudo raspi-config`, then select
**Display Options > Onscreen Keyboard > Always Off** and reboot.

If Touch Display input produces repeated Goodix-TS or edt_ft5x06 I/O errors in
`dmesg`, the kernel may have detected the controller but cannot communicate
reliably. Treat that as a display cable, connector, power or kernel/driver
investigation; it is not fixed by changing POC UI code. Test both panels and
network restoration on the Visualizer clone before testing production mode.

## 5. Platform operation

General POC and motion-platform operating instructions will be added after
platform commissioning and are outside the Raspberry Pi installation scope of
this revision.
