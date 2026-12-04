#!/bin/bash
# configure-display.sh  ver 1
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_USER="${SUDO_USER:-}"
POE=()
while (($#)); do
    case "$1" in
        --user) [[ $# -ge 2 ]] || exit 2; APP_USER="$2"; shift 2 ;;
        --poe-cooling) POE=(--poe-cooling); shift ;;
        -h|--help) echo 'Usage: sudo ./raspi/configure-display.sh [--user NAME] [--poe-cooling]'; exit 0 ;;
        *) echo "ERROR: unknown option: $1" >&2; exit 2 ;;
    esac
done
if [[ $EUID -ne 0 || -z "$APP_USER" || "$APP_USER" == root ]] || ! id "$APP_USER" >/dev/null 2>&1; then
    echo 'ERROR: run with sudo as the desktop user, or specify --user NAME.' >&2; exit 1
fi
# No dependency installation, NetworkManager configuration or POC autostart changes.
command -v wlr-randr >/dev/null || { echo 'ERROR: wlr-randr is missing.' >&2; exit 1; }
# Install the splash first. The installer restores its previous state on failure.
bash "$SCRIPT_DIR/install-display-assets.sh" --user "$APP_USER"
python3 "$SCRIPT_DIR/display_config.py" --configure-boot "${POE[@]}"
runuser -u "$APP_USER" -- python3 "$SCRIPT_DIR/display_config.py" --install-session
echo 'Common display configuration installed. Reboot to activate it.'
