<!-- README.md ver 11 -->
# POC Sim Host Service — Windows setup

The Windows simulator PC runs SHS in the logged-in simulator-operator session. SHS must not run as a Windows service because it starts and controls interactive simulator applications.

## Addresses and ports

| Device or service | Address/port |
|---|---|
| POC Raspberry Pi | `192.168.0.3/24` |
| Windows simulator PC / SHS | `192.168.0.4/24` |
| Festo controller | `192.168.0.10` |
| SHS control | UDP `10040`, inbound from the POC |
| NoLimits telemetry | TCP `15151`, inbound from the POC |
| SpaceCoaster telemetry | UDP `10009`, outbound to the POC |

The isolated POC network has no gateway or DNS server. Leave those fields blank.
The POC machine-local `poc_config_local.json` normally uses `192.168.0.4`
as the SHS/simulator address; `poc_config.json` is the tracked canonical
configuration template.

## Configure the dedicated POC network adapter

Connect the Windows PC to the POC platform Ethernet network and disconnect all
other active network connections, including external Ethernet, Wi-Fi and VPNs.
Run locally, not over a remote network session. Open PowerShell as Administrator,
change to the permanent POC checkout and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\sim_host_service\windows\configure_shs_network.ps1
```

The script requires exactly one active network connection profile and displays
the adapter and current IPv4 settings. Confirm only if this is the dedicated
POC Ethernet adapter. It configures static IPv4 `192.168.0.4/24`, with DHCP
disabled and no IPv4 default gateway or DNS servers, and sets the connection
category to Private. Existing IPv4 addresses/gateways on that adapter are
replaced if necessary. It verifies the result, reports an already-correct
configuration without modifying it, and stops if multiple active profiles
or a domain-authenticated profile are found. If a change is declined, nothing
is modified. If an error occurs during a change, inspect the adapter and retry
locally with only the POC connection active.

The script does not enable Network Discovery or File Sharing and does not
change firewall rules or IPv6. Once the adapter has been verified, other
network connections may be restored as needed.

Windows may identify this isolated Ethernet network as Unidentified and
classify it as Public again after reboot. This does not prevent POC operation:
the firewall rules below support both Public and Private profiles. If the
static IPv4 settings are correct, there is no need to rerun the network
configuration script just to change the network category.

## Install Python 3.10 or later

Install 64-bit Python 3.10 or later. SHS does not require Python 2.7. Retain an
existing Python 2.7 installation only until any unrelated legacy tools that may
still depend on it have been identified and retired.

In the Python installer, include the Python Launcher (`py`). SHS invokes `py -3`, which selects an installed Python 3 runtime without requiring an exact minor version. Verify in Command Prompt:

```bat
py -3 --version
```

Install the serial package used by the USB fan controller:

```bat
py -3 -m pip install pyserial
```

## Install and test SHS

Copy the complete `PlatformOperatorsConsole` directory to a permanent local path on the Windows PC. Do not run SHS from a temporary ZIP/extraction directory.

Confirm these simulator launchers contain the correct local paths:

- `sim_host_service\sims\nolimits2.bat`
- `sim_host_service\sims\spacecoaster.bat` (invokes the Python launcher)
- `sim_host_service\sims\start_spacecoaster.py` (`EXE`, normally
  `C:\Spacecoaster\CoasterMSU.exe`)

Test SHS before changing Windows startup. Because SpaceCoaster restarts
Oculus `OVRService` before launch, open **Command Prompt as Administrator** for
a manual SpaceCoaster test:

```bat
cd /d C:\path\to\PlatformOperatorsConsole
sim_host_service\windows\start_shs.cmd
```

The larger SHS dashboard reports the Console connection, active simulator,
simulator process state, Windows address, SpaceCoaster relay, current speed/fan
power, fan serial status and the most recent errors. Its prominent status banner
is intended to remain visible while the simulator is idle. For initial fan
setup, select the controller in the COM-port list and click **Open Port**. A
successfully opened port is saved to `sim_host_service.ini` and reopened on
later SHS starts.

The fan is forced to zero when POC stops sending current fan commands. Closing
the SHS window also sends zero before closing the serial port.

The log is `%LOCALAPPDATA%\POC\logs\shs.log`. On startup, a log larger than
10 MiB is moved to `shs.log.1`; only the current log and one previous log are
retained. With POC running, confirm that SHS receives the connection and starts
the configured simulator. Stop the manual test with `Ctrl+C` before installing
autostart.

## SpaceCoaster preparation and pending launches

The SpaceCoaster batch calls `start_spacecoaster.py` using `py -3`. The
launcher opens the preparation screen, restarts `OVRService`, waits for the
service to report Running, then waits **10 additional seconds**. It closes
its window before launching Unity in the executable's directory. The same
sequence is used after Windows startup and subsequent simulator switches.
No Oculus event polling, extra packages or Unity application changes are
required. A failed restart prevents Unity from launching. Startup errors are
shown on the Windows monitor; dismiss the error dialog to allow SHS to see
its nonzero batch exit. For a screen-only preview:

```bat
py -3 sim_host_service\sims\start_spacecoaster.py --preview
```

Per-launch `spacecoaster_prepare_*.log`, `spacecoaster_oculus_*.log` and
`spacecoaster_unity_*.log` are written to `%LOCALAPPDATA%\POC\logs`.
Archive or remove old diagnostic logs as needed; they are not automatically
rotated by SHS. The screen closes before Unity startup; simulator READY
still depends on actual simulator telemetry, not the preparation screen or
Windows window detection.

SHS acknowledges duplicate requests for the pending simulator without
starting another batch, and rejects requests for a different simulator
while the batch or simulator-window detection is pending. It never queues
an automatic switch. Heartbeats, telemetry relay and fan servicing continue.
The Process/window field shows preparation, waiting for a simulator window,
or a launch error. A nonzero batch exit releases the guard for a new request.
If a successful batch exits but no simulator window appears within 60 seconds,
SHS reports a blocked launch and retains the guard until the window appears;
if the launcher itself remains active after 90 seconds, it also reports a
blocked launch. This avoids launching a second simulator over a potentially
live windowless process. Do not restart SHS while a launcher is pending.
If recovery requires restarting SHS, first confirm the preparation process
and any simulator processes have fully exited. A pending guard is in memory
only; it is not a persistent process supervisor. If POC has already changed
its local selection after a rejected request, wait for the original launch to
finish and explicitly reselect the intended simulator (switch back first if
needed). Check the SHS dashboard and POC Debug tab for the rejection.

## Optional SpaceCoaster restart/reboot qualification

The standalone `tools/spacecoaster_restart_test.py` uses the same formal
preparation function and never starts NoLimits or dispatches a ride. It
requires an Administrator command prompt on the Windows simulator PC.
Disable platform motion, close POC/SHS and both simulators, save other work,
and temporarily disable the normal SHS logon task:

```bat
schtasks /Change /TN "POC Sim Host Service" /Disable
py -3 tools\spacecoaster_restart_test.py --per-boot 2 --reboots 1
```

Enter `START` to explicitly authorize the test and its reboots. With no
options, the test runs four launches per boot and up to ten reboots (44
launches, including the initial boot and the group after the tenth reboot).
It uses a temporary elevated interactive logon task and resumes only on a
new boot; sign in as the same user if Windows does not autologon. Hold Escape
or run `py -3 tools\spacecoaster_restart_test.py --stop` under the same
Windows account to persist a stop request. It stops on the first failure;
it does not force-close a failed simulator. Check the test logs under
`%LOCALAPPDATA%\POC\logs\spacecoaster_restart_test`. The normal SHS task is
not automatically reenabled; restore it explicitly once the test is finished
and all test processes are closed:

```bat
schtasks /Change /TN "POC Sim Host Service" /Enable
```

The older `tools/shs_local_sim_cycle.py` also supports the new Python
launcher path and uses the same default 10-second Oculus settling delay.
Both test utilities require SHS to remain stopped while testing. UDP READY
and window detection do not independently prove that the headset is showing
SpaceCoaster; visually verify headset presentation during commissioning.

## Configure Windows Firewall

Open PowerShell as Administrator, change to the copied project directory, and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\sim_host_service\windows\configure_shs_firewall.ps1
```

This installs or replaces the POC-specific rules for both Public and Private
network profiles without changing the current firewall state, network
category, IP configuration, Network Discovery or File Sharing. Each rule is
restricted to the interface carrying the SHS address, the configured SHS
and POC IPv4 addresses, and the required protocol/port. Other interfaces
(such as an Internet connection temporarily enabled for software updates)
are not opened by these rules.

After testing, enable Windows Firewall and install/verify the same rules with:

```powershell
.\sim_host_service\windows\configure_shs_firewall.ps1 -EnableFirewall
```

## Install SHS at logon with the required privileges

SpaceCoaster startup now restarts Oculus `OVRService` before launching Unity.
SHS therefore needs an elevated interactive logon task; a normal Startup-folder
shortcut does not have sufficient service-control rights.

While logged in as the simulator-operator account, open **PowerShell as
Administrator**, change to the copied project directory, and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\sim_host_service\windows\install_shs_startup.ps1
```

The installer confirms the checkout location, registers/updates the scheduled
task **POC Sim Host Service** for the current user with **Run with highest
privileges**, and removes the superseded `POC Sim Host Service.lnk` Startup
shortcut if it exists. The task runs in the logged-in interactive session so
SHS can still open and control simulator windows. It has no execution time
limit.

After the manual SHS test succeeds, disable the old Python 2.7/heartbeat startup
entry. Do not leave both startup systems enabled. Reboot and confirm:

1. Windows signs into the simulator-operator account.
2. Task Scheduler shows **POC Sim Host Service** running.
3. `shs.log` records a new SHS start.
4. POC reports the PC connection.
5. Selecting NoLimits or SpaceCoaster starts the correct simulator. SpaceCoaster
   will take longer to launch because Oculus is restarted first.

For an immediate test without rebooting, stop any manually started SHS and run
from an elevated PowerShell window:

```powershell
Start-ScheduledTask -TaskName 'POC Sim Host Service'
```

To roll back the new autostart task:

```powershell
Unregister-ScheduledTask -TaskName 'POC Sim Host Service' -Confirm:$false
```

Then restore the previous startup mechanism if required.
