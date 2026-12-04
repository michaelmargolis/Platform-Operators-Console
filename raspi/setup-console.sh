#!/bin/bash
# setup-console.sh  ver 16
set -euo pipefail
APP_USER="${SUDO_USER:-}"
MODE=""
DO_FULL_UPGRADE=0
NO_PACKAGE_CHANGE=0
ALLOW_VERSION_MISMATCH=0

is_ssh_session() {
    if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_CLIENT:-}" || -n "${SSH_TTY:-}" ]]; then
        return 0
    fi
    # sudo may discard the SSH environment. Check the process ancestry too.
    local pid="${PPID:-0}" command_name parent_pid
    while [[ "$pid" =~ ^[0-9]+$ ]] && ((pid > 1)); do
        command_name="$(cat "/proc/$pid/comm" 2>/dev/null || true)"
        if [[ "$command_name" == "sshd" || "$command_name" == sshd:* ]]; then return 0; fi
        parent_pid="$(awk '/^PPid:/ {print $2}' "/proc/$pid/status" 2>/dev/null || true)"
        [[ "$parent_pid" =~ ^[0-9]+$ && "$parent_pid" != "$pid" ]] || break
        pid="$parent_pid"
    done
    return 1
}
usage() {
    cat <<'USAGE'
POC common-display installer (repository release v255).
Usage: sudo ./raspi/setup-console.sh --mode production|test [options]

  --mode production  configure persistent platform Ethernet and POC autostart
  --mode test        preserve existing networking; install only Test Poc launcher
  --user NAME        desktop user (default: invoking sudo user)
  --no-package-change  verify dependencies; fail if missing; never invoke apt
  --allow-version-mismatch  test mode only: warn on version discrepancies
  --full-upgrade     explicitly request OS full upgrade (not recommended for test)
  -h, --help         show this help

Both modes support the original Touch Display and 7-inch Touch Display 2 with
firmware auto-detection. HDMI is left unrotated. No Waveshare-specific mode.
Run from a complete POC tree, normally /home/poc/Runtime, with the platform
made safe and POC and Visualizer closed. This script does not reboot.
USAGE
}
while (($#)); do
    case "$1" in
        --mode) [[ $# -ge 2 ]] || { usage >&2; exit 2; }; MODE="$2"; shift 2 ;;
        --user) [[ $# -ge 2 ]] || { usage >&2; exit 2; }; APP_USER="$2"; shift 2 ;;
        --no-package-change) NO_PACKAGE_CHANGE=1; shift ;;
        --allow-version-mismatch) ALLOW_VERSION_MISMATCH=1; shift ;;
        --full-upgrade) DO_FULL_UPGRADE=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done
if [[ "$MODE" != production && "$MODE" != test ]]; then
    echo 'ERROR: explicitly select --mode production or --mode test.' >&2; exit 2
fi
if ((NO_PACKAGE_CHANGE && DO_FULL_UPGRADE)); then
    echo 'ERROR: --no-package-change and --full-upgrade are mutually exclusive.' >&2; exit 2
fi
if ((ALLOW_VERSION_MISMATCH)) && [[ "$MODE" != test ]]; then
    echo 'ERROR: --allow-version-mismatch is permitted only with --mode test.' >&2; exit 2
fi
if [[ $EUID -ne 0 ]]; then echo 'ERROR: run with sudo.' >&2; exit 1; fi
if [[ ! -r /proc/device-tree/model ]] || ! tr -d '\0' </proc/device-tree/model | grep -q 'Raspberry Pi'; then
    echo 'ERROR: this installer must run on a Raspberry Pi.' >&2; exit 1
fi
. /etc/os-release
if [[ "${ID:-}" != raspbian && "${ID:-}" != debian ]]; then echo 'ERROR: Raspberry Pi OS required.' >&2; exit 1; fi
if [[ "$(dpkg --print-architecture)" != arm64 ]]; then echo 'ERROR: use Raspberry Pi OS 64-bit.' >&2; exit 1; fi
if [[ -z "$APP_USER" || "$APP_USER" == root ]] || ! id "$APP_USER" >/dev/null 2>&1; then
    echo 'ERROR: specify the desktop user with --user NAME.' >&2; exit 1
fi
APP_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)"
[[ -d "$APP_HOME" && "$APP_HOME" != / ]] || { echo 'ERROR: invalid user home.' >&2; exit 1; }
APP_DIR="$APP_HOME/Runtime"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
for file in poc.py version_check.py app_versions.py file_versions.txt runtime_dependencies.txt \
    poc_config.json raspi/network-config.conf \
    raspi/configure-network.sh raspi/network_check.py raspi/install-desktop-launcher.sh \
    raspi/install-test-poc-launcher.sh raspi/start-test-poc.sh raspi/test-poc-network-helper.sh \
    raspi/configure-display.sh raspi/display_config.py raspi/install-display-assets.sh \
    raspi/assets/splash/poc_splash_touch2_boot.png raspi/assets/wallpaper/poc_wallpaper_1280x720.png \
    tests/test_common_display.py; do
    [[ -f "$SOURCE_DIR/$file" ]] || { echo "ERROR: incomplete source tree: missing $file" >&2; exit 1; }
done

echo "Installing POC configuration: $MODE, user $APP_USER"
if [[ "$MODE" == test ]]; then
    echo 'Saved NetworkManager profiles and Wi-Fi settings will not be modified.'
    echo 'Test mode does not undo any earlier permanent production networking.'
fi

installed() {
    [[ "$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null || true)" == 'install ok installed' ]]
}
PACKAGES=(kanshi wlr-randr plymouth plymouth-themes python3 python3-numpy python3-pyqt5
          python3-pyqtgraph python3-serial python3-pytest raspi-config)
MISSING=()
for package in "${PACKAGES[@]}"; do
    if ! installed "$package"; then MISSING+=("$package"); fi
done
NEED_GPIO=0
if ! installed python3-rpi-lgpio && ! installed python3-rpi.gpio; then NEED_GPIO=1; fi
if ((NO_PACKAGE_CHANGE)) && ((${#MISSING[@]} || NEED_GPIO)); then
    printf 'ERROR: missing packages: %s\n' "${MISSING[*]}"
    ((NEED_GPIO == 0)) || echo 'Missing either python3-rpi-lgpio or python3-rpi.gpio.'
    echo 'No apt operations performed. Re-run without --no-package-change only if dependency installation is approved.'
    exit 1
fi
if ((DO_FULL_UPGRADE || NEED_GPIO || ${#MISSING[@]})); then
    apt-get update
    if ((DO_FULL_UPGRADE)); then
        DEBIAN_FRONTEND=noninteractive apt-get full-upgrade -y
        MISSING=()
        for package in "${PACKAGES[@]}"; do
            if ! installed "$package"; then MISSING+=("$package"); fi
        done
        NEED_GPIO=0
        if ! installed python3-rpi-lgpio && ! installed python3-rpi.gpio; then NEED_GPIO=1; fi
    fi
    if ((NEED_GPIO)); then
        if apt-cache show python3-rpi-lgpio >/dev/null 2>&1; then MISSING+=(python3-rpi-lgpio)
        elif apt-cache show python3-rpi.gpio >/dev/null 2>&1; then MISSING+=(python3-rpi.gpio)
        else echo 'ERROR: no Raspberry Pi GPIO compatibility package available.' >&2; exit 1; fi
    fi
    if ((${#MISSING[@]})); then DEBIAN_FRONTEND=noninteractive apt-get install -y "${MISSING[@]}"; fi
else
    echo 'All required packages already installed; apt update/install skipped.'
fi

install -d -o "$APP_USER" -g "$APP_USER" "$APP_DIR"
if [[ "$SOURCE_DIR" != "$APP_DIR" ]]; then
    # Preserve local configuration and telemetry exactly as the existing installer.
    # Run from Runtime normally; this branch retains staging-tree compatibility.
    SAVED="$(mktemp -d)"
    trap 'echo "Installation interrupted; saved local files retained in $SAVED" >&2' EXIT
    if [[ -f "$APP_DIR/poc_config_local.json" ]]; then
        cp -a "$APP_DIR/poc_config_local.json" "$SAVED/poc_config_local.json"
    elif [[ -f "$APP_DIR/poc_config.json" ]]; then
        cp -a "$APP_DIR/poc_config.json" "$SAVED/poc_config_local.json"
    fi
    if [[ -f "$APP_DIR/raspi/network-config.conf" ]]; then
        cp -a "$APP_DIR/raspi/network-config.conf" "$SAVED/network-config.conf"
    fi
    for sim in nolimits2 spacecoaster xplane; do
        local_ini="sims/$sim/telemetry_config_local.ini"
        if [[ -f "$APP_DIR/$local_ini" ]]; then
            mkdir -p "$SAVED/sims/$sim"
            cp -a "$APP_DIR/$local_ini" "$SAVED/$local_ini"
        fi
    done
    cp -a "$SOURCE_DIR/." "$APP_DIR/"
    for sim in nolimits2 spacecoaster xplane; do
        local_ini="sims/$sim/telemetry_config_local.ini"
        if [[ -f "$SAVED/$local_ini" ]]; then cp -a "$SAVED/$local_ini" "$APP_DIR/$local_ini"
        else rm -f "$APP_DIR/$local_ini"; fi
    done
    if [[ -f "$SAVED/poc_config_local.json" ]]; then cp -a "$SAVED/poc_config_local.json" "$APP_DIR/poc_config_local.json"; fi
    if [[ -f "$SAVED/network-config.conf" ]]; then cp -a "$SAVED/network-config.conf" "$APP_DIR/raspi/network-config.conf"; fi
    rm -rf "$SAVED"
    trap - EXIT
fi
find "$APP_DIR" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$APP_DIR" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod +x "$APP_DIR"/raspi/*.sh
usermod -aG gpio,video,input,render,dialout "$APP_USER"

# The override only relaxes repository-wide validation, not required files.
# Check the declared POC dependency inventory, excluding Analyzer-only files.
runuser -u "$APP_USER" -- python3 - "$APP_DIR" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
from app_versions import load_runtime_dependencies
required = [item.path for item in load_runtime_dependencies(root) if "poc" in item.apps]
if not required:
    raise SystemExit("ERROR: no POC runtime dependency entries")
missing = [path for path in required if not (root / path).is_file()]
if missing:
    raise SystemExit("ERROR: missing POC runtime files:\n" + "\n".join(missing))
print(f"POC runtime file inventory: {len(required)} dependencies present")
PY
if ! runuser -u "$APP_USER" -- python3 "$APP_DIR/version_check.py"; then
    if ((ALLOW_VERSION_MISMATCH)); then
        echo 'WARNING: repository version check failed; continuing test installation only.' >&2
    else
        echo 'ERROR: repository version check failed.' >&2; exit 1
    fi
fi
# Display regressions are mandatory; a present test failure remains fatal.
runuser -u "$APP_USER" -- python3 -m pytest -q "$APP_DIR/tests/test_common_display.py"
if [[ -f "$APP_DIR/tests/test_physical_controls.py" ]]; then
    runuser -u "$APP_USER" -- python3 -m pytest -q "$APP_DIR/tests/test_physical_controls.py"
elif ((ALLOW_VERSION_MISMATCH)); then
    echo 'WARNING: physical-control regression file absent; not tested.' >&2
else
    echo 'ERROR: tests/test_physical_controls.py missing.' >&2; exit 1
fi
runuser -u "$APP_USER" -- python3 - <<'PY'
import RPi.GPIO
from PyQt5 import QtCore, QtWidgets
import numpy
import pyqtgraph
import serial
print('POC Python imports OK')
PY

DISPLAY_ARGS=()
if [[ "$MODE" == production ]]; then DISPLAY_ARGS=(--poe-cooling); fi
"$APP_DIR/raspi/configure-display.sh" --user "$APP_USER" "${DISPLAY_ARGS[@]}"

if [[ "$MODE" == test ]]; then
    # No configure-network, Wi-Fi toggle or permanent NetworkManager changes.
    runuser -u "$APP_USER" -- python3 "$APP_DIR/raspi/display_config.py" --set-role test
    "$APP_DIR/raspi/install-test-poc-launcher.sh" --user "$APP_USER"
    echo 'Test mode: POC autostart disabled; existing Visualizer entries retained.'
    echo 'Test mode retains the existing desktop login policy; enable desktop autologin if necessary.'
else
    if is_ssh_session; then
        echo 'SSH detected: preparing permanent network profiles for next boot.'
        "$APP_DIR/raspi/configure-network.sh" --defer-activation
    else
        "$APP_DIR/raspi/configure-network.sh"
    fi
    raspi-config nonint do_boot_behaviour B4
    runuser -u "$APP_USER" -- python3 "$APP_DIR/raspi/display_config.py" --set-role production
    "$APP_DIR/raspi/install-desktop-launcher.sh" --user "$APP_USER"
    # Revoke only the exact rule installed for this user. Leave unrelated rules
    # and the inert root-owned helper intact; do not delete a different user's rule.
    rule=/etc/sudoers.d/poc-test-poc-network
    if [[ -f "$rule" && ! -L "$rule" ]]; then
        if cmp -s "$rule" <(printf '# Managed by POC install-test-poc-launcher.sh\n%s ALL=(root) NOPASSWD: /usr/local/libexec/poc-test-network-helper\n' "$APP_USER"); then
            rm "$rule"
            echo 'Removed Test Poc passwordless network permission for production.'
        else
            echo "WARNING: review existing $rule manually; not an exact managed rule for $APP_USER." >&2
        fi
    fi
fi

echo
printf 'POC common-display installation complete.\nRole: %s\nRuntime: %s\n' "$MODE" "$APP_DIR"
echo "Display diagnostics: python3 $APP_DIR/raspi/display_config.py --report"
echo 'Reboot manually when ready.'
