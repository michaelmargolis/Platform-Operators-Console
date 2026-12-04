#!/usr/bin/env python3
# display_config.py  ver 1
"""POC common display configuration and Plymouth maintenance."""
import argparse
import configparser
import json
import datetime
import fcntl
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time


NAME = "poc-display"
MARKER = "# Managed by POC common display setup (no Kanshi profiles)\n"
MODES = {"800x480": ("Touch Display", "normal"),
         "720x1280": ("Touch Display 2", "90")}


def command(*args, env=None):
    return subprocess.run(args, env=env, text=True, capture_output=True,
                          timeout=4, check=False)


def wayland_env():
    env = os.environ.copy()
    runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    env["XDG_RUNTIME_DIR"] = str(runtime)
    if not env.get("WAYLAND_DISPLAY"):
        sockets = sorted(p.name for p in runtime.glob("wayland-*")
                         if p.is_socket())
        if len(sockets) != 1:
            raise RuntimeError(f"Expected one Wayland socket in {runtime}; found {sockets}")
        env["WAYLAND_DISPLAY"] = sockets[0]
    return env


def read_outputs():
    env = wayland_env()
    result = command("wlr-randr", env=env)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "wlr-randr failed")
    return env, result.stdout


def parse_outputs(text):
    outputs = {}
    output = None
    for line in text.splitlines():
        if line and not line[0].isspace():
            name = line.split()[0]
            output = {"name": name, "preferred": None, "current": None,
                      "transform": None, "scale": None, "enabled": None}
            outputs[name] = output
        elif output is not None:
            line = line.strip()
            mode = re.match(r"(\d+x\d+)\s+px,", line)
            if mode:
                if "preferred" in line:
                    output["preferred"] = mode[1]
                if "current" in line:
                    output["current"] = mode[1]
            for key in ("Transform", "Scale", "Enabled"):
                if line.startswith(key + ":"):
                    output[key.lower()] = line.split(":", 1)[1].strip()
    return outputs


def select_display(outputs):
    dsi = [o for name, o in outputs.items() if re.fullmatch(r"DSI-\d+", name)]
    if len(dsi) != 1:
        raise RuntimeError(f"Expected one DSI output, found {len(dsi)}; no changes made")
    output = dsi[0]
    mode = output["preferred"] or output["current"]
    if mode not in MODES:
        raise RuntimeError(f"Unsupported DSI mode {mode}; no changes made")
    return output, mode, MODES[mode]


def read_file(path):
    try:
        return Path(path).read_text(errors="replace").replace("\x00", "").strip()
    except OSError as exc:
        return f"Unavailable: {exc}"


def report():
    print("=== Hardware and OS ===")
    print(read_file("/proc/device-tree/model"))
    print(read_file("/etc/os-release"))
    print(command("uname", "-a").stdout.strip())
    for args in (("vcgencmd", "version"), ("vcgencmd", "get_throttled")):
        if shutil.which(args[0]):
            result = command(*args)
            print((result.stdout or result.stderr).strip())
    print("\n=== Boot display configuration ===")
    boot = Path("/boot/firmware/config.txt")
    if not boot.exists():
        boot = Path("/boot/config.txt")
    print(boot)
    print(read_file(boot))
    print("\n=== DRM connector status and modes ===")
    for connector in sorted(Path("/sys/class/drm").glob("card*-*")):
        if (connector / "status").exists():
            print(f"{connector.name}: {read_file(connector / 'status')}")
            if (connector / "modes").exists():
                print(read_file(connector / "modes"))
    print("\n=== Backlight ===")
    for device in sorted(Path("/sys/class/backlight").glob("*")):
        print(device.name)
        for field in ("brightness", "actual_brightness", "max_brightness", "bl_power"):
            print(f"  {field}: {read_file(device / field)}")
    print("\n=== Wayland outputs ===")
    try:
        _, raw = read_outputs()
        print(raw.rstrip())
        output, mode, (name, transform) = select_display(parse_outputs(raw))
        print(f"Detected {name} ({output['name']}, {mode}); target transform {transform}")
        print("Desktop configuration: " + ("OK" if matches(output, mode, transform) else "WARNING: expected native mode, target transform and scale 1"))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Display detection: {exc}")
    print("\n=== Common display log ===")
    print(read_file(state_log()))
    splash_report()


def state_log():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / NAME / "display.log"


def log(message):
    print(message, flush=True)
    path = state_log()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(f"{datetime.datetime.now().astimezone().isoformat(timespec='seconds')} {message}\n")


def drm_has_dsi():
    return any(read_file(p / "status") == "connected"
               for p in Path("/sys/class/drm").glob("card*-DSI-*"))


def _apply():
    # The native preferred mode, not the rotated desktop size, identifies the panel.
    deadline = time.monotonic() + 15
    while True:
        try:
            env, raw = read_outputs()
            outputs = parse_outputs(raw)
            dsi = [o for n, o in outputs.items() if re.fullmatch(r"DSI-\d+", n)]
            if not dsi and not drm_has_dsi() and any(
                    n.startswith("HDMI-") and o["enabled"] == "yes"
                    for n, o in outputs.items()):
                log("OK: HDMI only; display configuration unchanged")
                return 0
            if len(dsi) == 1 and (dsi[0]["preferred"] or dsi[0]["current"]) not in MODES:
                # Unsupported panel: do not change its configuration.
                log(f"WARNING: unrecognised DSI mode {dsi[0]['preferred'] or dsi[0]['current']}; unchanged")
                return 0
            output, mode, (name, transform) = select_display(outputs)
            break
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            if time.monotonic() >= deadline:
                log(f"FAIL: {exc}")
                return 1
            time.sleep(1)
    log(f"Detected {name}: {output['name']} native {mode}, initial transform {output['transform']}")
    if not matches(output, mode, transform):
        result = command("wlr-randr", "--output", output["name"], "--on",
                         "--mode", mode, "--transform", transform, "--scale", "1", env=env)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Could not apply output configuration")
    # Verify the active state before POC selects its layout. Allow the compositor
    # a short interval to publish the newly committed output configuration.
    deadline = time.monotonic() + 3
    while True:
        _, raw = read_outputs()
        actual = parse_outputs(raw).get(output["name"], {})
        if matches(actual, mode, transform):
            break
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Output verification failed: {actual}")
        time.sleep(0.15)
    log(f"OK: {output['name']} {mode}, transform {transform}, scale 1")
    return 0


def matches(output, mode, transform):
    return (output.get("enabled") == "yes" and output.get("current") == mode
            and output.get("transform") == transform
            and float(output.get("scale") or 0) == 1)


def apply():
    # The session autostart and POC launcher may run concurrently.
    # Serialize both callers, so they cannot race to change the output.
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    with (runtime / "poc-display.lock").open("a") as lock:
        deadline = time.monotonic() + 30
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Timed out waiting for another display configuration")
                time.sleep(0.2)
        return _apply()


def config_home():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def backup_user_file(path):
    if path.exists():
        backup_dir = config_home() / "poc" / "installer-backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / (path.name + "." + datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        shutil.copy2(path, backup)
        print(f"Backed up {path} to {backup}")


def desktop_exec(path):
    return '"' + str(path).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def install_session():
    if not shutil.which("wlr-randr"):
        raise RuntimeError("wlr-randr is required")
    cfg = config_home()
    config = cfg / "kanshi/config"
    desktop = cfg / "autostart/poc-display.desktop"
    old = cfg / "autostart/poc-display-test.desktop"
    # Do not clobber a different application with one of these file names.
    for path, expected in ((desktop, "Name=POC Common Display"), (old, "Name=POC Display Test")):
        if path.exists() and expected not in path.read_text():
            raise RuntimeError(f"Unrecognised autostart entry: {path}")
    for path in (config, desktop):
        path.parent.mkdir(parents=True, exist_ok=True)
    if config.exists() and config.read_text() != MARKER:
        backup_user_file(config)
    config.write_text(MARKER)
    script = Path(__file__).resolve()
    desktop.write_text("[Desktop Entry]\nType=Application\nName=POC Common Display\n"
                       f"Exec=/usr/bin/python3 {desktop_exec(script)} --session\nTerminal=false\n")
    if old.exists():
        backup_user_file(old)
        old.unlink()
    print(f"Installed session rotation: {desktop}; previous Kanshi configuration preserved in backup")


def session():
    result = apply()
    if result:
        return result
    # Optional cosmetic step; do not start another desktop manager.
    wallpaper = Path(__file__).resolve().parent / "assets/wallpaper/poc_wallpaper_1280x720.png"
    if wallpaper.is_file() and shutil.which("pcmanfm") and shutil.which("pgrep"):
        for _ in range(10):
            if command("pgrep", "-u", str(os.getuid()), "-x", "pcmanfm").returncode == 0:
                try:
                    cmd = command("pcmanfm", f"--set-wallpaper={wallpaper}",
                                  "--wallpaper-mode=fit", env=wayland_env())
                    if cmd.returncode:
                        log(f"WARNING: wallpaper: {cmd.stderr.strip()}")
                except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                    log(f"WARNING: wallpaper: {exc}")
                break
            time.sleep(0.5)
    return 0


def desktop_dir():
    if shutil.which("xdg-user-dir"):
        value = command("xdg-user-dir", "DESKTOP").stdout.strip()
        if value and Path(value).is_absolute() and Path(value).resolve().is_relative_to(Path.home().resolve()):
            return Path(value)
    return Path.home() / "Desktop"


def remove_managed_entry(path, expected_name, expected_script):
    if not path.exists():
        return
    text = path.read_text()
    if f"Name={expected_name}\n" not in text or expected_script not in text:
        raise RuntimeError(f"Refusing to remove unrecognised launcher: {path}")
    backup_user_file(path)
    path.unlink()


def set_role(role):
    # Only POC-owned entries are touched. Visualizer autostart/shortcuts are untouched.
    auto = config_home() / "autostart/poc.desktop"
    if role == "test":
        remove_managed_entry(auto, "Platform Operators Console", "start_console.sh")
        remove_managed_entry(desktop_dir() / "POC.desktop", "Platform Operators Console", "start_console.sh")
    else:
        remove_managed_entry(desktop_dir() / "Test-Poc.desktop", "Test Poc", "start-test-poc.sh")
        if auto.exists():
            text = auto.read_text()
            if "Name=Platform Operators Console\n" not in text or "start_console.sh" not in text:
                raise RuntimeError(f"Refusing to overwrite unrecognised autostart: {auto}")
            backup_user_file(auto)
        auto.parent.mkdir(parents=True, exist_ok=True)
        start = Path(__file__).resolve().parent / "start_console.sh"
        auto.write_text("[Desktop Entry]\nType=Application\nName=Platform Operators Console\n"
                        "Comment=Start POC in appliance mode\n"
                        f"Exec={desktop_exec(start)}\nTerminal=false\nX-GNOME-Autostart-enabled=true\n")
    print(f"POC desktop role configured: {role}")


BOOT_MARKER_START = "# BEGIN POC COMMON DISPLAY"
BOOT_MARKER_END = "# END POC COMMON DISPLAY"
POE_MARKER_START = "# BEGIN POC COMMON POE FAN"
POE_MARKER_END = "# END POC COMMON POE FAN"


def boot_config(text, poe=False):
    """Leave non-display config intact, remove inherited explicit official overlays."""
    lines = text.splitlines()
    result = []
    section = "all"
    active_auto = []
    forced = False
    display_line = re.compile(r"^\s*display_auto_detect\s*=")
    overlay = re.compile(r"^\s*dtoverlay\s*=\s*(?:vc4-kms-dsi-7inch|vc4-kms-dsi-ili9881-7inch|vc4-kms-dsi-waveshare-panel\s*,\s*10_1_inch)(?:\s*,|\s*#|\s*$)")
    for line in lines:
        if line.strip().startswith("[") and line.strip().endswith("]"):
            section = line.strip()[1:-1].lower()
        if display_line.match(line):
            active_auto.append((section, line.split("=", 1)[1].split("#", 1)[0].strip()))
        if overlay.match(line):
            forced = True
    # Stock tested config is already correct; avoid needless changes.
    if active_auto == [("all", "1")] and not forced and not poe:
        return text
    in_block = None
    for line in lines:
        if line == BOOT_MARKER_START or (poe and line == POE_MARKER_START):
            in_block = BOOT_MARKER_END if line == BOOT_MARKER_START else POE_MARKER_END
            continue
        if in_block:
            if line == in_block:
                in_block = None
            continue
        if display_line.match(line) or overlay.match(line):
            continue
        if poe and re.match(r"^\s*dtparam\s*=\s*poe_fan_temp[0-3]=", line):
            continue
        result.append(line)
    if in_block:
        raise RuntimeError("Unterminated managed boot block; inspect config.txt")
    result.extend([BOOT_MARKER_START, "[all]", "display_auto_detect=1", BOOT_MARKER_END])
    if poe:
        result.extend([POE_MARKER_START, "[all]", "# Aggressive cooling for official Raspberry Pi PoE or PoE+ HAT"])
        for i, temp in enumerate((30000, 35000, 40000, 45000)):
            result.append(f"dtparam=poe_fan_temp{i}={temp},poe_fan_temp{i}_hyst=2000")
        result.append(POE_MARKER_END)
    return "\n".join(result) + "\n"


def configure_boot(poe=False):
    path = Path("/boot/firmware/config.txt")
    if not path.is_file():
        path = Path("/boot/config.txt")
    original = path.read_text()
    updated = boot_config(original, poe)
    if updated != original:
        backup = path.with_name(path.name + ".before-poc-common")
        if not backup.exists():
            shutil.copy2(path, backup)
        # Atomic replacement on the same filesystem; preserve existing permissions.
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".poc-config-", delete=False) as f:
            tmp = Path(f.name)
            f.write(updated)
            f.flush()
            os.fsync(f.fileno())
        try:
            shutil.copymode(path, tmp)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        print(f"Updated {path}; original backup: {backup}")
    else:
        print(f"{path}: existing automatic display detection retained")
    if re.search(r"^\s*include\s+", updated, re.M):
        print("WARNING: config.txt includes another file; check that it does not force a DSI overlay.")


# System-wide Plymouth configuration; independent of desktop rotation.
THEMES = Path('/usr/share/plymouth/themes')
STOCK = 'pix'
SPLASH_THEME = 'poc-common'
PLYMOUTH_CONF = Path('/etc/plymouth/plymouthd.conf')
SPLASH_STATE = Path('/var/lib/poc-common-display')
INITRAMFS_OVERRIDE = Path('/etc/initramfs-tools/conf.d/99-poc-portable')
TOUCH2_ASSET = 'poc_splash_touch2_boot.png'


def run_checked(*args, capture=False):
    result = subprocess.run(args, check=True, text=True,
                            capture_output=capture)
    return result.stdout.strip() if capture else None


def active_theme():
    return run_checked('plymouth-set-default-theme', capture=True)


def png_size(path):
    with path.open('rb') as f:
        header = f.read(24)
    if (len(header) != 24 or header[:8] != b'\x89PNG\r\n\x1a\n'
            or header[12:16] != b'IHDR'):
        raise RuntimeError(f'Not a PNG image: {path}')
    return struct.unpack('>II', header[16:24])


def ini(path):
    conf = configparser.ConfigParser(interpolation=None, strict=False)
    conf.optionxform = str
    if path.exists():
        with path.open() as f:
            conf.read_file(f)
    return conf


def write_ini(conf, path):
    with path.open('w') as f:
        conf.write(f, space_around_delimiters=False)


def daemon_settings():
    conf = ini(PLYMOUTH_CONF)
    if not conf.has_section('Daemon'):
        conf.add_section('Daemon')
    # Preserve unrelated administrator settings. The backup preserves comments too.
    values = {'Theme': SPLASH_THEME, 'DeviceScale': '1'}
    for key, value in values.items():
        for old in list(conf['Daemon']):
            if old.lower() == key.lower():
                conf.remove_option('Daemon', old)
        conf.set('Daemon', key, value)
    write_ini(conf, PLYMOUTH_CONF)


def adaptive_script(stock_script):
    # Use the previously qualified, pixel-for-pixel POC renderer on the
    # native Touch 2 canvas. Keep the installed Pi script for other canvases.
    # Window.GetWidth()/GetHeight() describe the shared Plymouth canvas,
    # not a hardware identity. Mixed DSI/HDMI is not qualified.
    return ('# POC common display - single-display adaptive splash\n'
            'if (Window.GetWidth() == 720 && Window.GetHeight() == 1280)\n'
            '{\n'
            '    Window.SetBackgroundTopColor(0.0, 0.0, 0.0);\n'
            '    Window.SetBackgroundBottomColor(0.0, 0.0, 0.0);\n'
            '    poc_touch2_image = Image("' + TOUCH2_ASSET + '");\n'
            '    poc_touch2_sprite = Sprite(poc_touch2_image);\n'
            '    poc_touch2_sprite.SetX(0);\n'
            '    poc_touch2_sprite.SetY(0);\n'
            '    poc_touch2_sprite.SetZ(10);\n'
            '}\nelse\n{\n' + stock_script.rstrip() + '\n}\n')


def rebuild_initramfs():
    print('Rebuilding existing initramfs images; do not interrupt or reboot.', flush=True)
    run_checked('update-initramfs', '-u', '-k', 'all')


def check_splash_tools():
    for name in ('plymouth-set-default-theme', 'update-initramfs'):
        if not shutil.which(name):
            raise RuntimeError(f'{name} is required (no packages changed).')
    if PLYMOUTH_CONF.is_symlink():
        raise RuntimeError(f'Refusing to modify symlink {PLYMOUTH_CONF}')


def snapshot(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    record = {"theme": active_theme()}
    for name, path in (("plymouthd.conf", PLYMOUTH_CONF), ("initramfs-override", INITRAMFS_OVERRIDE)):
        record[name] = path.exists()
        if path.is_symlink():
            raise RuntimeError(f"Refusing to modify symlink: {path}")
        if path.exists():
            shutil.copy2(path, directory / name)
    (directory / "previous.json").write_text(json.dumps(record) + "\n")


def restore_snapshot(directory):
    record = json.loads((directory / "previous.json").read_text())
    if record.get("theme") not in (STOCK, "poc", "poc-display-test", SPLASH_THEME):
        raise RuntimeError("Unexpected recovery theme; inspect backup manually")
    for name in ("plymouthd.conf", "initramfs-override"):
        if not isinstance(record.get(name), bool) or (record[name] and not (directory / name).is_file()):
            raise RuntimeError(f"Invalid recovery backup: {directory / name}")
    run_checked("plymouth-set-default-theme", record["theme"])
    for name, path in (("plymouthd.conf", PLYMOUTH_CONF), ("initramfs-override", INITRAMFS_OVERRIDE)):
        if record[name]:
            shutil.copy2(directory / name, path)
        else:
            path.unlink(missing_ok=True)
    if active_theme() != record["theme"]:
        raise RuntimeError("Previous Plymouth theme was not restored; backup retained")


def restore_splash():
    check_splash_tools()
    if not (SPLASH_STATE / "previous.json").is_file():
        raise RuntimeError(f"No common display recovery backup: {SPLASH_STATE}")
    restore_snapshot(SPLASH_STATE)
    rebuild_initramfs()
    if active_theme() != SPLASH_THEME:
        shutil.rmtree(THEMES / SPLASH_THEME, ignore_errors=True)
    shutil.rmtree(SPLASH_STATE)
    print("Restored previous splash and initramfs settings; reboot manually.")


def validate_override():
    if INITRAMFS_OVERRIDE.is_symlink():
        raise RuntimeError(f"Refusing to modify symlink: {INITRAMFS_OVERRIDE}")
    for path in sorted(INITRAMFS_OVERRIDE.parent.glob("*")):
        if path.name > INITRAMFS_OVERRIDE.name and path.is_file() and re.fullmatch(r"[A-Za-z0-9_-]+", path.name):
            if re.search(r"^\s*(?:export\s+)?MODULES\s*=", path.read_text(), re.M):
                raise RuntimeError(f"Later initramfs MODULES override in {path}; resolve before installing")


def install_splash(asset):
    check_splash_tools()
    validate_override()
    asset = Path(asset).resolve()
    if png_size(asset) != (720, 1280):
        raise RuntimeError(f"{asset} must be the existing 720x1280 Touch 2 PNG")
    previous = active_theme()
    if previous not in (STOCK, "poc", "poc-display-test", SPLASH_THEME):
        raise RuntimeError(f"Unrecognised active Plymouth theme {previous!r}; no changes made")
    if previous == SPLASH_THEME and not (SPLASH_STATE / "previous.json").is_file():
        raise RuntimeError("Existing common theme has no recovery backup; inspect manually")
    stock_dir = THEMES / STOCK
    descriptor = ini(stock_dir / f"{STOCK}.plymouth")
    if descriptor.get("Plymouth Theme", "ModuleName", fallback="") != "script":
        raise RuntimeError("The installed pix theme does not use the script plugin")
    if Path(descriptor.get("script", "ImageDir", fallback="")) != stock_dir:
        raise RuntimeError("Unexpected pix theme ImageDir; no changes made")
    source_script = Path(descriptor.get("script", "ScriptFile", fallback=""))
    if source_script != stock_dir / "pix.script":
        raise RuntimeError("Unexpected pix theme ScriptFile; no changes made")
    original_script = source_script.read_text()
    png_size(stock_dir / "splash.png")
    if not re.search(r"\bImage\s*\(\s*[\"']splash\.png[\"']\s*\)", original_script):
        raise RuntimeError("Unrecognised pix splash script; no changes made")
    ini(PLYMOUTH_CONF)
    theme_dir = THEMES / SPLASH_THEME
    descriptor.set("Plymouth Theme", "Name", "POC common display")
    descriptor.set("Plymouth Theme", "Description", "Original Pi or rotated POC splash")
    descriptor.set("script", "ImageDir", str(theme_dir))
    descriptor.set("script", "ScriptFile", str(theme_dir / f"{SPLASH_THEME}.script"))
    # Preserve the original stock theme and any previous standalone/legacy theme.
    # A transaction snapshot also makes repeated installs recoverable.
    with tempfile.TemporaryDirectory(prefix=".poc-common-", dir=THEMES) as temp:
        temp = Path(temp)
        staged = temp / "theme"
        shutil.copytree(stock_dir, staged)
        (staged / "pix.plymouth").unlink()
        (staged / "pix.script").unlink()
        shutil.copy2(asset, staged / TOUCH2_ASSET)
        (staged / TOUCH2_ASSET).chmod(0o644)
        (staged / f"{SPLASH_THEME}.script").write_text(adaptive_script(original_script))
        write_ini(descriptor, staged / f"{SPLASH_THEME}.plymouth")
        transaction = temp / "previous"
        snapshot(transaction)
        created_backup = not SPLASH_STATE.exists()
        if created_backup:
            shutil.copytree(transaction, SPLASH_STATE)
            SPLASH_STATE.chmod(0o700)
        elif not (SPLASH_STATE / "previous.json").is_file():
            raise RuntimeError(f"Incomplete recovery state: {SPLASH_STATE}")
        old = temp / "old-theme"
        moved = False
        installed = False
        try:
            if theme_dir.exists():
                theme_dir.rename(old)
                moved = True
            staged.rename(theme_dir)
            installed = True
            INITRAMFS_OVERRIDE.parent.mkdir(parents=True, exist_ok=True)
            INITRAMFS_OVERRIDE.write_text("MODULES=most\n")
            run_checked("plymouth-set-default-theme", SPLASH_THEME)
            daemon_settings()
            if active_theme() != SPLASH_THEME:
                raise RuntimeError("Plymouth did not select the common theme")
            rebuild_initramfs()
        except (Exception, KeyboardInterrupt):
            print("Splash installation failed; attempting rollback", file=sys.stderr)
            try:
                if installed:
                    shutil.rmtree(theme_dir)
                if moved:
                    old.rename(theme_dir)
                restore_snapshot(transaction)
                rebuild_initramfs()
                if created_backup:
                    shutil.rmtree(SPLASH_STATE)
            except Exception as exc:
                recovery = SPLASH_STATE / "failed-install"
                if not recovery.exists():
                    shutil.copytree(temp, recovery)
                print(f"Rollback failed: {exc}; recovery data retained at {SPLASH_STATE}", file=sys.stderr)
            raise
    print(f"Installed {SPLASH_THEME}; pix and older POC themes untouched")
    print(f"Portable initramfs: {INITRAMFS_OVERRIDE} (MODULES=most)")
    print(f"Previous splash/settings saved in {SPLASH_STATE}; reboot manually")


def splash_report():
    print('\n=== Plymouth splash ===')
    try:
        current = active_theme()
        print(f'Current theme: {current} - ' + ('OK' if current == SPLASH_THEME
              else f'WARNING: expected {SPLASH_THEME}'))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'WARNING: cannot query theme: {exc}')
    theme_dir = THEMES / SPLASH_THEME
    print(f'Stock theme: {THEMES / STOCK}')
    print(f'Common theme installed: {theme_dir.is_dir()}')
    print(f'Recovery backup present: {(SPLASH_STATE / "previous.json").is_file()}')
    try:
        conf = ini(PLYMOUTH_CONF)
        scale = conf.get('Daemon', 'DeviceScale', fallback='unset')
        print(f'DeviceScale: {scale} - ' + ('OK' if scale == '1' else 'WARNING: expected 1'))
    except (OSError, configparser.Error) as exc:
        print(f'WARNING: cannot read Plymouth configuration: {exc}')
    try:
        validate_override()
        override = read_file(INITRAMFS_OVERRIDE)
        print(f"{INITRAMFS_OVERRIDE}: {override} - " + ('OK' if override == 'MODULES=most'
              else 'WARNING: expected MODULES=most'))
    except (OSError, RuntimeError) as exc:
        print(f'WARNING: initramfs override: {exc}')
    print(f'Kernel command line: {read_file("/proc/cmdline")}')
    for name in ('splash.png', TOUCH2_ASSET):
        path = theme_dir / name
        try:
            size = png_size(path)
            ok = name != TOUCH2_ASSET or size == (720, 1280)
            if name == TOUCH2_ASSET and ok:
                source = Path(__file__).resolve().parent / 'assets/splash' / TOUCH2_ASSET
                ok = source.is_file() and source.read_bytes() == path.read_bytes()
            print(f'{name}: {size} - ' + ('OK' if ok else 'WARNING: wrong size or artwork differs from Runtime'))
        except (OSError, RuntimeError) as exc:
            print(f'WARNING: {name}: {exc}')
    for name in (f'{SPLASH_THEME}.plymouth', f'{SPLASH_THEME}.script'):
        if not (theme_dir / name).is_file():
            print(f'WARNING: missing {name}')
    print('Boot initramfs contents and physical splash appearance are not verified by this report.')
    print('Splash repair: sudo ./raspi/install-display-assets.sh --repair (from Runtime).')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    for option in ("report", "apply", "session", "install-session", "configure-boot"):
        group.add_argument("--" + option, action="store_true")
    group.add_argument("--set-role", choices=("production", "test"))
    group.add_argument("--install-splash", metavar="TOUCH2_PNG", type=Path)
    group.add_argument("--remove-splash", action="store_true")
    parser.add_argument("--poe-cooling", action="store_true", help="Only with --configure-boot")
    args = parser.parse_args()
    if args.poe_cooling and not args.configure_boot:
        parser.error("--poe-cooling requires --configure-boot")
    privileged = args.install_splash is not None or args.remove_splash or args.configure_boot
    if privileged and os.getuid() != 0:
        parser.error("System configuration requires sudo")
    if not privileged and os.getuid() == 0:
        parser.error("Run desktop commands as the desktop user, not root or sudo")
    try:
        if args.report:
            report()
        elif args.apply:
            return apply()
        elif args.session:
            return session()
        elif args.install_session:
            install_session()
        elif args.set_role:
            set_role(args.set_role)
        elif args.configure_boot:
            configure_boot(args.poe_cooling)
        elif args.install_splash is not None:
            install_splash(args.install_splash)
        elif args.remove_splash:
            restore_splash()
    except (OSError, RuntimeError, ValueError, configparser.Error, subprocess.SubprocessError) as exc:
        if args.apply or args.session:
            log(f"FAIL: {exc}")
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
