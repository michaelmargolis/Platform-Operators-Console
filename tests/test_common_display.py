# test_common_display.py  ver 1
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import struct
import sys
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux Wayland/Bash installer tests")

ROOT = Path(__file__).resolve().parents[1]
RASPI = ROOT / "raspi"


def load_display():
    spec = importlib.util.spec_from_file_location("poc_common_display", RASPI / "display_config.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def output(mode, transform="normal", name="DSI-1", scale=1, enabled="yes"):
    return (f'{name} "(null) (null) ({name})"\n'
            f'  Enabled: {enabled}\n  Modes:\n'
            f'    {mode} px, 60.037998 Hz (preferred, current)\n'
            f'  Transform: {transform}\n  Scale: {scale:.6f}\n')


@pytest.mark.parametrize("mode,transform", [("800x480", "normal"), ("720x1280", "90")])
def test_detect_display_native_mode(mode, transform):
    d = load_display()
    panel, native, (_, target) = d.select_display(d.parse_outputs(output(mode)))
    assert panel["name"] == "DSI-1"
    assert native == mode and target == transform


@pytest.mark.parametrize("mode,initial,target", [("800x480", "90", "normal"), ("720x1280", "normal", "90")])
def test_apply_and_verify(monkeypatch, mode, initial, target):
    d = load_display()
    values = iter([output(mode, initial), output(mode, target)])
    calls = []
    monkeypatch.setattr(d, "read_outputs", lambda: ({}, next(values)))
    monkeypatch.setattr(d, "command", lambda *args, **kwargs: calls.append(args) or SimpleNamespace(returncode=0, stderr=""))
    monkeypatch.setattr(d, "log", lambda msg: None)
    assert d._apply() == 0
    assert calls == [("wlr-randr", "--output", "DSI-1", "--on", "--mode", mode, "--transform", target, "--scale", "1")]


def test_already_correct_does_not_reapply(monkeypatch):
    d = load_display()
    monkeypatch.setattr(d, "read_outputs", lambda: ({}, output("720x1280", "90")))
    monkeypatch.setattr(d, "command", lambda *args, **kwargs: pytest.fail("Unexpected output change"))
    monkeypatch.setattr(d, "log", lambda msg: None)
    assert d._apply() == 0


@pytest.mark.parametrize("mode,name", [("1920x1080", "HDMI-A-1"), ("1280x800", "DSI-1")])
def test_other_displays_left_unchanged(monkeypatch, mode, name):
    d = load_display()
    monkeypatch.setattr(d, "read_outputs", lambda: ({}, output(mode, name=name)))
    monkeypatch.setattr(d, "drm_has_dsi", lambda: False)
    monkeypatch.setattr(d, "command", lambda *args, **kwargs: pytest.fail("Unexpected output change"))
    monkeypatch.setattr(d, "log", lambda msg: None)
    assert d._apply() == 0


def test_failed_rotation_prevents_success(monkeypatch):
    d = load_display()
    monkeypatch.setattr(d, "read_outputs", lambda: ({}, output("720x1280")))
    monkeypatch.setattr(d, "command", lambda *args, **kwargs: SimpleNamespace(returncode=1, stderr="failure"))
    monkeypatch.setattr(d, "log", lambda msg: None)
    with pytest.raises(RuntimeError, match="failure"):
        d._apply()


def test_stock_boot_config_unmodified():
    d = load_display()
    original = "camera_auto_detect=1\ndisplay_auto_detect=1\ndtoverlay=vc4-kms-v3d\n[pi5]\ndtoverlay=nospi10\n[all]\n"
    assert d.boot_config(original) == original


@pytest.mark.parametrize("overlay", ["vc4-kms-dsi-7inch", "vc4-kms-dsi-ili9881-7inch", "vc4-kms-dsi-waveshare-panel,10_1_inch"])
def test_legacy_boot_config_migration(overlay):
    d = load_display()
    original = f"display_auto_detect=0\ndtoverlay={overlay}\ndtoverlay=vc4-kms-v3d\n[pi5]\ndtoverlay=nospi10\n[all]\ndtoverlay=gpio-shutdown\ndtparam=poe_fan_temp0=30000,poe_fan_temp0_hyst=2000\n"
    migrated = d.boot_config(original)
    assert f"dtoverlay={overlay}\n" not in migrated
    assert "display_auto_detect=0" not in migrated
    assert migrated.count("display_auto_detect=1") == 1
    assert "dtoverlay=gpio-shutdown" in migrated
    assert "[pi5]\ndtoverlay=nospi10" in migrated
    assert "dtparam=poe_fan_temp0=30000,poe_fan_temp0_hyst=2000" in migrated
    assert migrated == d.boot_config(migrated)


def test_production_poe_config_idempotent():
    d = load_display()
    updated = d.boot_config("display_auto_detect=1\n[all]\ndtparam=poe_fan_temp0=40000\n", True)
    assert updated == d.boot_config(updated, True)
    assert updated == d.boot_config(updated, False)
    assert updated.count("dtparam=poe_fan_temp0=") == 1
    assert "poe_fan_temp0=30000,poe_fan_temp0_hyst=2000" in updated


def test_session_migration_retains_visualizer_and_backup(tmp_path, monkeypatch):
    d = load_display()
    monkeypatch.setattr(d, "config_home", lambda: tmp_path)
    monkeypatch.setattr(d.shutil, "which", lambda name: f"/usr/bin/{name}")
    config = tmp_path / "kanshi/config"
    config.parent.mkdir()
    config.write_text("profile poc-touch2 { output DSI-1 enable transform 90 }\n")
    old = tmp_path / "autostart/poc-display-test.desktop"
    old.parent.mkdir()
    old.write_text("Name=POC Display Test\nExec=/home/poc/.local/bin/poc-display-test.py --apply\n")
    other = old.parent / "visualizer.desktop"
    other.write_text("Name=Visualizer\n")
    d.install_session()
    assert config.read_text() == d.MARKER
    assert not old.exists()
    assert other.read_text() == "Name=Visualizer\n"
    assert "--session" in (old.parent / "poc-display.desktop").read_text()
    backups = list((tmp_path / "poc/installer-backups").iterdir())
    assert len(backups) == 2
    d.install_session()
    assert len(list((tmp_path / "poc/installer-backups").iterdir())) == 2


def test_role_switch_removes_only_managed_launchers(tmp_path, monkeypatch):
    d = load_display()
    monkeypatch.setattr(d, "config_home", lambda: tmp_path / "config")
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    monkeypatch.setattr(d, "desktop_dir", lambda: desktop)
    auto = tmp_path / "config/autostart/poc.desktop"
    auto.parent.mkdir(parents=True)
    auto.write_text("Name=Platform Operators Console\nExec=/home/poc/Runtime/raspi/start_console.sh\n")
    standard = desktop / "POC.desktop"
    standard.write_text(auto.read_text())
    viz = auto.parent / "visualizer.desktop"
    viz.write_text("Name=Visualizer\n")
    d.set_role("test")
    assert not auto.exists() and not standard.exists()
    assert viz.read_text() == "Name=Visualizer\n"
    test = desktop / "Test-Poc.desktop"
    test.write_text("Name=Test Poc\nExec=/home/poc/Runtime/raspi/start-test-poc.sh\n")
    d.set_role("production")
    assert auto.exists() and not test.exists()
    assert viz.read_text() == "Name=Visualizer\n"


def png_header(path, width, height):
    # The installer's header validation is the unit under test, not PNG decoding.
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", width, height))


def mock_splash(tmp_path, monkeypatch, previous="pix"):
    d = load_display()
    d.THEMES = tmp_path / "themes"
    d.PLYMOUTH_CONF = tmp_path / "plymouthd.conf"
    d.SPLASH_STATE = tmp_path / "state"
    d.INITRAMFS_OVERRIDE = tmp_path / "conf.d/99-poc-portable"
    stock = d.THEMES / "pix"
    stock.mkdir(parents=True)
    (stock / "pix.plymouth").write_text("[Plymouth Theme]\nModuleName=script\n[script]\n" + f"ImageDir={stock}\nScriptFile={stock / 'pix.script'}\n")
    (stock / "pix.script").write_text('image = Image("splash.png");\n')
    png_header(stock / "splash.png", 800, 480)
    d.PLYMOUTH_CONF.write_text(f"[Daemon]\nTheme={previous}\nShowDelay=0\n")
    asset = tmp_path / d.TOUCH2_ASSET
    png_header(asset, 720, 1280)
    state = {"theme": previous, "rebuilds": 0, "fail_rebuild": False, "modules": []}
    monkeypatch.setattr(d, "check_splash_tools", lambda: None)
    monkeypatch.setattr(d, "active_theme", lambda: state["theme"])

    def command(*args, **kwargs):
        if args[0] == "plymouth-set-default-theme":
            state["theme"] = args[1]
        elif args[0] == "update-initramfs":
            assert args == ("update-initramfs", "-u", "-k", "all")
            state["rebuilds"] += 1
            state["modules"].append(d.INITRAMFS_OVERRIDE.read_text() if d.INITRAMFS_OVERRIDE.exists() else None)
            if state["fail_rebuild"]:
                state["fail_rebuild"] = False
                raise subprocess.CalledProcessError(1, args)
        else:
            pytest.fail(f"Unexpected command: {args}")
    monkeypatch.setattr(d, "run_checked", command)
    return d, asset, state


@pytest.mark.parametrize("previous", ["pix", "poc", "poc-display-test"])
def test_splash_install_rerun_and_restore(tmp_path, monkeypatch, previous):
    d, asset, state = mock_splash(tmp_path, monkeypatch, previous)
    original = d.PLYMOUTH_CONF.read_bytes()
    stock = (d.THEMES / "pix/pix.script").read_bytes()
    d.install_splash(asset)
    theme = d.THEMES / d.SPLASH_THEME
    script = (theme / f"{d.SPLASH_THEME}.script").read_text()
    assert "Window.GetWidth() == 720 && Window.GetHeight() == 1280" in script
    assert 'Image("poc_splash_touch2_boot.png")' in script
    assert stock.decode().strip() in script
    assert d.INITRAMFS_OVERRIDE.read_text() == "MODULES=most\n"
    assert state["modules"] == ["MODULES=most\n"]
    assert state["theme"] == d.SPLASH_THEME
    backup = (d.SPLASH_STATE / "previous.json").read_bytes()
    d.install_splash(asset)
    assert (d.SPLASH_STATE / "previous.json").read_bytes() == backup
    assert (d.THEMES / "pix/pix.script").read_bytes() == stock
    d.restore_splash()
    assert state["theme"] == previous
    assert d.PLYMOUTH_CONF.read_bytes() == original
    assert not d.INITRAMFS_OVERRIDE.exists()
    assert not theme.exists()


def test_splash_failure_restores_config_and_override(tmp_path, monkeypatch):
    d, asset, state = mock_splash(tmp_path, monkeypatch)
    original = d.PLYMOUTH_CONF.read_bytes()
    d.INITRAMFS_OVERRIDE.parent.mkdir()
    d.INITRAMFS_OVERRIDE.write_text("MODULES=dep\n")
    state["fail_rebuild"] = True
    with pytest.raises(subprocess.CalledProcessError):
        d.install_splash(asset)
    assert d.PLYMOUTH_CONF.read_bytes() == original
    assert state["theme"] == "pix"
    assert d.INITRAMFS_OVERRIDE.read_text() == "MODULES=dep\n"
    assert state["modules"] == ["MODULES=most\n", "MODULES=dep\n"]
    assert not (d.THEMES / d.SPLASH_THEME).exists()


def test_splash_failed_refresh_keeps_current_common_theme(tmp_path, monkeypatch):
    d, asset, state = mock_splash(tmp_path, monkeypatch)
    d.install_splash(asset)
    theme = d.THEMES / d.SPLASH_THEME
    script = (theme / f"{d.SPLASH_THEME}.script").read_bytes()
    snapshot = (d.SPLASH_STATE / "previous.json").read_bytes()
    state["fail_rebuild"] = True
    with pytest.raises(subprocess.CalledProcessError):
        d.install_splash(asset)
    assert state["theme"] == d.SPLASH_THEME
    assert (theme / f"{d.SPLASH_THEME}.script").read_bytes() == script
    assert (d.SPLASH_STATE / "previous.json").read_bytes() == snapshot
    assert d.INITRAMFS_OVERRIDE.read_text() == "MODULES=most\n"


def test_bad_png_does_not_change_system(tmp_path, monkeypatch):
    d, asset, state = mock_splash(tmp_path, monkeypatch)
    png_header(asset, 1280, 720)
    with pytest.raises(RuntimeError, match="720x1280"):
        d.install_splash(asset)
    assert state["rebuilds"] == 0 and not d.SPLASH_STATE.exists()


def test_shell_contract_and_explicit_roles():
    for name in ("setup-console.sh", "configure-display.sh", "install-display-assets.sh", "start_console.sh"):
        subprocess.run(["bash", "-n", str(RASPI / name)], check=True)
    setup = RASPI / "setup-console.sh"
    assert subprocess.run(["bash", str(setup)], capture_output=True).returncode == 2
    assert subprocess.run(["bash", str(setup), "--mode", "wrong"], capture_output=True).returncode == 2
    assert subprocess.run(["bash", str(setup), "--mode", "test", "--no-package-change", "--full-upgrade"], capture_output=True).returncode == 2
    text = setup.read_text()
    # Verify the role-specific call sites remain separate. The real NM utilities
    # are intentionally not executed by this test on a development machine.
    test_branch = text.split('if [[ "$MODE" == test ]]; then')[-1].split('\nelse\n')[0]
    assert 'install-test-poc-launcher.sh' in test_branch
    assert '"$APP_DIR/raspi/configure-network.sh"' not in test_branch
    assert '--set-role test' in test_branch
    start = (RASPI / "start_console.sh").read_text()
    assert start.index("display_config.py") < start.index("network_check.py") < start.index('"$APP_DIR/poc.py"')


@pytest.mark.parametrize("display_status,network_status,expected", [
    (0, 0, ["display_config.py", "network_check.py", "poc.py"]),
    (1, 0, ["display_config.py"]),
    (0, 1, ["display_config.py", "network_check.py"]),
])
def test_startup_order_and_fail_closed(tmp_path, monkeypatch, display_status, network_status, expected):
    import os
    import shutil
    runtime = tmp_path / "Runtime"
    raspi = runtime / "raspi"
    raspi.mkdir(parents=True)
    start = raspi / "start_console.sh"
    shutil.copy2(RASPI / "start_console.sh", start)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.txt"
    python = bin_dir / "python3"
    python.write_text('#!/bin/bash\n'
                      'name="${1##*/}"\n'
                      'echo "$name" >> "$POC_TEST_CALLS"\n'
                      'case "$name" in\n'
                      'display_config.py) exit "$POC_TEST_DISPLAY" ;;\n'
                      'network_check.py) exit "$POC_TEST_NETWORK" ;;\n'
                      'poc.py) exit 0 ;;\n'
                      '*) exit 99 ;;\n'
                      'esac\n')
    python.chmod(0o755)
    # Suppress a graphical error dialog in this test environment.
    zenity = bin_dir / "zenity"
    zenity.write_text('#!/bin/sh\nexit 0\n')
    zenity.chmod(0o755)
    env = os.environ.copy()
    env.update(PATH=f"{bin_dir}:{env['PATH']}", XDG_STATE_HOME=str(tmp_path / "state"),
               POC_TEST_CALLS=str(calls), POC_TEST_DISPLAY=str(display_status),
               POC_TEST_NETWORK=str(network_status))
    result = subprocess.run(["bash", str(start)], env=env, capture_output=True, timeout=10)
    assert result.returncode == (1 if display_status or network_status else 0)
    assert calls.read_text().splitlines() == expected


def test_splash_repair_after_os_update_retains_original_recovery(tmp_path, monkeypatch):
    d, asset, state = mock_splash(tmp_path, monkeypatch)
    d.install_splash(asset)
    original_recovery = (d.SPLASH_STATE / "previous.json").read_bytes()
    # Simulate the actual OS-update symptom: selection reverts but files remain.
    state["theme"] = "pix"
    d.PLYMOUTH_CONF.write_text("[Daemon]\nTheme=pix\nDeviceScale=1\n")
    d.install_splash(asset)
    assert state["theme"] == d.SPLASH_THEME
    assert d.INITRAMFS_OVERRIDE.read_text() == "MODULES=most\n"
    assert state["rebuilds"] == 2
    assert (d.SPLASH_STATE / "previous.json").read_bytes() == original_recovery
    # Repair refreshes the stock fallback too, without modifying stock pix.
    assert (d.THEMES / "pix/pix.script").read_text() == 'image = Image("splash.png");\n'


def test_splash_report_warns_on_reset_and_missing_artwork(tmp_path, monkeypatch, capsys):
    d, asset, state = mock_splash(tmp_path, monkeypatch)
    d.install_splash(asset)
    state["theme"] = "pix"
    d.INITRAMFS_OVERRIDE.write_text("MODULES=dep\n")
    (d.THEMES / d.SPLASH_THEME / d.TOUCH2_ASSET).unlink()
    d.splash_report()
    result = capsys.readouterr().out
    assert "Current theme: pix - WARNING: expected poc-common" in result
    assert "MODULES=dep - WARNING: expected MODULES=most" in result
    assert f"WARNING: {d.TOUCH2_ASSET}" in result
    assert "--repair" in result


def test_installer_option_contract():
    setup = RASPI / "setup-console.sh"
    help_text = subprocess.check_output(["bash", str(setup), "--help"], text=True)
    assert "--no-package-change" in help_text and "--offline" not in help_text
    r = subprocess.run(["bash", str(setup), "--mode", "production", "--allow-version-mismatch"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "only with --mode test" in r.stderr
    r = subprocess.run(["bash", str(setup), "--mode", "test", "--offline"], capture_output=True)
    assert r.returncode == 2
    r = subprocess.run(["bash", str(RASPI / "install-display-assets.sh"), "--help"],
                       capture_output=True, text=True)
    assert "--repair" in r.stdout


@pytest.mark.parametrize("no_change,upgrade,missing,expected,returncode", [
    (1, 0, 0, [], 0),
    (1, 0, 1, [], 1),
    (0, 0, 0, [], 0),
    (0, 0, 1, ["update", "install -y python3-serial"], 0),
    (0, 1, 0, ["update", "full-upgrade -y"], 0),
])
def test_dependency_policy_mock_apt(tmp_path, no_change, upgrade, missing, expected, returncode):
    # Execute the exact package-management section with shell mocks, not apt.
    source = (RASPI / "setup-console.sh").read_text()
    start = source.index("installed() {")
    stop = source.index('\ninstall -d -o', start)
    fragment = source[start:stop]
    calls = tmp_path / "apt-calls"
    mock = f'''set -euo pipefail
NO_PACKAGE_CHANGE={no_change}
DO_FULL_UPGRADE={upgrade}
dpkg-query() {{
    if [[ "${{@: -1}}" == python3-serial && {missing} == 1 ]]; then return 1; fi
    printf 'install ok installed'
}}
apt-get() {{ printf '%s\\n' "$*" >> '{calls}'; }}
apt-cache() {{ return 0; }}
'''
    result = subprocess.run(["bash", "-c", mock + fragment], capture_output=True, text=True)
    assert result.returncode == returncode, result.stderr
    assert (calls.read_text().splitlines() if calls.exists() else []) == expected


@pytest.mark.parametrize("allow,version_status,physical_present,physical_status,expected", [
    (0, 1, 1, 0, 1),
    (1, 1, 0, 0, 0),
    (1, 1, 1, 0, 0),
    (0, 0, 0, 0, 1),
    (1, 1, 1, 1, 1),
])
def test_validation_policy(tmp_path, allow, version_status, physical_present, physical_status, expected):
    source = (RASPI / "setup-console.sh").read_text()
    start = source.index('if ! runuser -u "$APP_USER" -- python3 "$APP_DIR/version_check.py"; then')
    stop = source.index('runuser -u "$APP_USER" -- python3 - <<', start)
    fragment = source[start:stop]
    tests = tmp_path / "tests"
    tests.mkdir()
    if physical_present:
        (tests / "test_physical_controls.py").touch()
    mock = f'''set -euo pipefail
APP_USER=poc
APP_DIR='{tmp_path}'
ALLOW_VERSION_MISMATCH={allow}
runuser() {{
    case "${{@: -1}}" in
        */version_check.py) return {version_status} ;;
        */test_common_display.py) return 0 ;;
        */test_physical_controls.py) return {physical_status} ;;
        *) return 99 ;;
    esac
}}
'''
    result = subprocess.run(["bash", "-c", mock + fragment], capture_output=True, text=True)
    assert result.returncode == expected, result.stderr


@pytest.mark.parametrize("poc_present,expected", [(True, 0), (False, 1)])
def test_required_runtime_inventory_not_relaxed(tmp_path, poc_present, expected):
    # Execute the actual embedded Python preflight, without modifying the host.
    import shutil
    source = (RASPI / "setup-console.sh").read_text()
    start = source.index('runuser -u "$APP_USER" -- python3 - "$APP_DIR" <<\'PY\'\n')
    program = source[start:].split("\n", 1)[1].split("\nPY\n", 1)[0]
    shutil.copy2(ROOT / "app_versions.py", tmp_path / "app_versions.py")
    (tmp_path / "runtime_dependencies.txt").write_text("required.py|poc|254\nmissing_analyzer.py|analyzer|254\n")
    if poc_present:
        (tmp_path / "required.py").touch()
    result = subprocess.run([sys.executable, "-", str(tmp_path)], input=program,
                            capture_output=True, text=True)
    assert result.returncode == expected
    if not poc_present:
        assert "missing POC runtime files" in result.stderr and "required.py" in result.stderr
