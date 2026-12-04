#!/bin/bash
# install-display-assets.sh  ver 5
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_USER="${SUDO_USER:-}"
REMOVE=0
REPAIR=0
while (($#)); do
    case "$1" in
        --user) [[ $# -ge 2 ]] || exit 2; APP_USER="$2"; shift 2 ;;
        --restore) REMOVE=1; shift ;;
        --repair) REPAIR=1; shift ;;
        -h|--help) echo 'Usage: sudo ./raspi/install-display-assets.sh [--user NAME] [--restore | --repair]'; exit 0 ;;
        *) echo "ERROR: unknown option: $1" >&2; exit 2 ;;
    esac
done
if [[ $EUID -ne 0 ]]; then echo 'ERROR: run with sudo.' >&2; exit 1; fi
if ((REMOVE && REPAIR)); then echo "ERROR: --restore and --repair are mutually exclusive." >&2; exit 2; fi
if ((REPAIR)); then
    # Explicit recovery refreshes the existing theme from the current stock
    # pix theme and the trusted repository artwork, then rebuilds initramfs.
    exec python3 "$SCRIPT_DIR/display_config.py" --install-splash \
        "$SCRIPT_DIR/assets/splash/poc_splash_touch2_boot.png"
fi
if ((REMOVE)); then
    exec python3 "$SCRIPT_DIR/display_config.py" --remove-splash
fi
if [[ -z "$APP_USER" || "$APP_USER" == root ]] || ! id "$APP_USER" >/dev/null 2>&1; then
    echo 'ERROR: specify the desktop user with --user NAME.' >&2; exit 1
fi
# Uses the original, tested 720x1280 artwork from the complete POC checkout.
# Desktop wallpaper is fitted by display_config.py at graphical login.
exec python3 "$SCRIPT_DIR/display_config.py" --install-splash \
    "$SCRIPT_DIR/assets/splash/poc_splash_touch2_boot.png"
