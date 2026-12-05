#spacecoaster_restart_test.py ver 1
"""Standalone Windows test. Uses the formal SpaceCoaster preparation launcher.

Never starts NoLimits, POC or SHS, never sends run/dispatch, and never forces
simulator termination or forced reboot. Windows logon resumes only planned reboots.
"""
from __future__ import annotations

import argparse
import csv
import ctypes
from ctypes import wintypes
from datetime import datetime
import importlib.util
import json
import logging
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "sim_host_service" / "sims" / "start_spacecoaster.py"
TASK = "MDX SpaceCoaster Restart Test"
SHS_TASK = "POC Sim Host Service"
MUTEX = r"Local\MDX.SpaceCoaster.RestartHarness.Test01"
PORT = 10009
SHS_PORT = 10040
POLL = 0.05
READY_RETRY = 1.0
READY_ATTEMPTS = 10
REBOOT_COUNTDOWN = 10.0
CLOSE_TIMEOUT = 15.0


class StopRequested(Exception):
    pass


class AlreadyRunning(RuntimeError):
    pass


def walltime():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def state_dir():
    return Path(os.environ["LOCALAPPDATA"]) / "POC" / "spacecoaster_restart_test"


def atomic_json(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_state(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def powershell(script, timeout=30):
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
           "$ErrorActionPreference='Stop'; " + script]
    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "PowerShell failed").strip())
    return result.stdout.strip()


def boot_id():
    # Windows CIM boot time is stable across Python processes and logon sessions.
    result = powershell("(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString('o')")
    if not result:
        raise RuntimeError("Could not determine Windows boot identity")
    return result


def ensure_shs_task_disabled():
    name = ps_quote(SHS_TASK)
    enabled = powershell(f"$t=Get-ScheduledTask -TaskName {name} -ErrorAction SilentlyContinue; "
                         "if ($t) { if ($t.Settings.Enabled -or $t.State -eq 'Running') { 'enabled' } "
                         "else { 'disabled' } } else { 'absent' }")
    if enabled not in {"disabled", "absent"}:
        raise RuntimeError(f"Disable the '{SHS_TASK}' logon task and exit SHS before testing.")


def register_resume_task():
    # Use the actual running interpreter and absolute paths, not PATH or a shell.
    # Interactive user / Highest follows the existing SHS scheduled-task model.
    script = Path(__file__).resolve()
    args = subprocess.list2cmdline(["-u", str(script), "--resume"])
    powershell(
        f"$name={ps_quote(TASK)}; "
        "if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) "
        "{ throw 'Existing restart-test task found; stop/clean up the earlier test first' }; "
        "$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name; "
        f"$a=New-ScheduledTaskAction -Execute {ps_quote(sys.executable)} "
        f"-Argument {ps_quote(args)} -WorkingDirectory {ps_quote(ROOT)}; "
        "$t=New-ScheduledTaskTrigger -AtLogOn -User $user; "
        "$p=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest; "
        "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew; "
        "Register-ScheduledTask -TaskName $name -Action $a -Trigger $t -Principal $p "
        "-Settings $s -Description 'Temporary MDX SpaceCoaster reboot test' | Out-Null")


def remove_resume_task():
    powershell(f"$n={ps_quote(TASK)}; if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) "
               "{ Unregister-ScheduledTask -TaskName $n -Confirm:$false }")


@contextmanager
def run_guard():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    h = k.CreateMutexW(None, False, MUTEX)
    err = ctypes.get_last_error()
    if not h:
        raise OSError(err, "Cannot create harness mutex")
    try:
        if err == 183:
            raise AlreadyRunning("Restart test already running; use --stop to stop it.")
        yield
    finally:
        k.CloseHandle(h)


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def escape_pressed():
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)


class StopControl:
    def __init__(self, path, log, key=escape_pressed):
        self.path, self.log, self.key = path, log, key

    def check(self):
        if self.path.exists() or self.key():
            # Persist stop across logoff/reboot. A brief ESC is sufficient when
            # sampled; holding ESC until acknowledged is more reliable.
            self.path.touch(exist_ok=True)
            raise StopRequested("Stop requested (Escape or --stop)")

    def wait(self, seconds, clock=time.monotonic, sleep=time.sleep):
        until = clock() + seconds
        while clock() < until:
            self.check()
            sleep(min(POLL, max(0, until - clock())))
        self.check()


class TestScreen:
    """Use the normal preparation UI, with a stop check on each update."""
    def __init__(self, screen, stop):
        self.screen, self.stop = screen, stop
        self.screen.root.bind("<Escape>", self._esc)
        self.screen.root.protocol("WM_DELETE_WINDOW", self._esc)

    def _esc(self, _event=None):
        self.stop.path.touch(exist_ok=True)

    def tick(self, status, elapsed):
        self.stop.check()
        self.screen.tick(status, elapsed)
        self.stop.check()

    def close(self):
        self.screen.close()


def import_launcher():
    if not LAUNCHER.is_file():
        raise RuntimeError(f"Install the complete current POC release first: {LAUNCHER}")
    spec = importlib.util.spec_from_file_location("sc_prepare", LAUNCHER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    required = ("prepare", "Screen", "LauncherGuard", "start_restart", "EXE")
    if not all(hasattr(mod, name) for name in required):
        raise RuntimeError("Incompatible SpaceCoaster preparation launcher; expected the formal launcher")
    return mod


def running_image(name):
    # tasklist reports exact image names; do not kill any processes by name.
    r = subprocess.run(["tasklist.exe", "/FO", "CSV", "/NH", "/FI", f"IMAGENAME eq {name}"],
                       capture_output=True, text=True, errors="replace", timeout=10,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:
        raise RuntimeError(f"tasklist failed for {name}: {r.stderr.strip()}")
    return any(row and row[0].casefold() == name.casefold() for row in csv.reader(r.stdout.splitlines()))


def ensure_simulators_closed():
    for name in ("CoasterMSU.exe", "nolimits2app.exe"):
        if running_image(name):
            raise RuntimeError(f"{name} is already running. Close it before starting the test.")


def exclusive_socket(address, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((address, port))
        sock.settimeout(0.1)
        return sock
    except OSError as exc:
        sock.close()
        raise RuntimeError(f"Cannot reserve UDP {address}:{port}. Exit SHS and any other test harness.") from exc


def drain(sock):
    old = sock.gettimeout()
    sock.setblocking(False)
    try:
        # Bounded drain to avoid being stuck if an unexpected sender floods.
        for _ in range(4096):
            try:
                sock.recvfrom(65535)
            except (BlockingIOError, ConnectionResetError):
                break
        else:
            raise RuntimeError("Unexpected UDP traffic while SpaceCoaster is closed")
    finally:
        sock.settimeout(old)


def parse_state(raw):
    try:
        fields = raw.decode("ascii").strip().split(",")
        return int(fields[1]) if len(fields) >= 2 and fields[0] == "state" else None
    except (UnicodeError, ValueError):
        return None


def udp_reset(exc):
    return isinstance(exc, ConnectionResetError) or getattr(exc, "winerror", None) == 10054 or getattr(exc, "errno", None) == 10054


def wait_ready(sock, child, stop, log, timeout, clock=time.monotonic):
    """Same WAITING -> control,ready -> READY handshake as SHS, localhost only."""
    start = clock()
    endpoint = None
    next_ready = None
    attempts = 0
    last_state = None
    while clock() - start < timeout:
        stop.check()
        if child.poll() is not None:
            raise RuntimeError(f"SpaceCoaster exited before READY (code {child.returncode})")
        now = clock()
        if last_state == 1 and endpoint is not None and next_ready is not None and now >= next_ready and attempts < READY_ATTEMPTS:
            attempts += 1
            try:
                sock.sendto(b"control,ready\n", endpoint)
                log.info("READY request %s/%s -> %s", attempts, READY_ATTEMPTS, endpoint)
            except OSError as exc:
                if not udp_reset(exc):
                    raise
                endpoint = None
                next_ready = None
                continue
            next_ready = now + READY_RETRY
        try:
            raw, peer = sock.recvfrom(65535)
        except socket.timeout:
            continue
        except OSError as exc:
            if not udp_reset(exc):
                raise
            endpoint = None
            next_ready = None
            continue
        if peer[0] != "127.0.0.1":
            continue
        state = parse_state(raw)
        if state is None:
            continue
        if state != last_state:
            log.info("state,%d from %s (+%.2fs)", state, peer, clock()-start)
        last_state = state
        if state == 1:
            if endpoint != peer or next_ready is None:
                endpoint = peer
                next_ready = clock() + READY_RETRY
        elif state == 2:
            return clock() - start
        else:
            next_ready = None
    raise TimeoutError(f"No state,2 READY after {timeout:g}s; last state={last_state}, ready attempts={attempts}")


def request_close(pid):
    """WM_CLOSE only to top-level visible windows owned by the exact child PID."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows.argtypes = [proc_type, wintypes.LPARAM]
    u.EnumWindows.restype = wintypes.BOOL
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsWindowVisible.restype = wintypes.BOOL
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.PostMessageW.restype = wintypes.BOOL
    sent = []

    @proc_type
    def callback(hwnd, _):
        owner = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and u.IsWindowVisible(hwnd):
            if u.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE
                sent.append(hwnd)
        return True

    if not u.EnumWindows(callback, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return len(sent)


def close_child(child, stop, log):
    stop.check()
    if child.poll() is not None:
        raise RuntimeError(f"SpaceCoaster exited unexpectedly (code {child.returncode})")
    if not request_close(child.pid):
        raise RuntimeError(f"No closable SpaceCoaster window for PID {child.pid}")
    deadline = time.monotonic() + CLOSE_TIMEOUT
    while child.poll() is None:
        stop.check()
        if time.monotonic() >= deadline:
            raise TimeoutError(f"SpaceCoaster PID {child.pid} did not close normally; not forcing exit")
        time.sleep(POLL)
    log.info("SpaceCoaster PID %d closed, exit code %s", child.pid, child.returncode)
    if child.returncode != 0:
        raise RuntimeError(f"SpaceCoaster closed with exit code {child.returncode}")


def open_log(log, path):
    h = logging.FileHandler(path, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    return h


def run_cycle(launcher, sock, stop, log, folder, number, opts):
    """Prepare with the normal launcher function; record separate logs, track exact PID."""
    stop.check()
    ensure_simulators_closed()
    drain(sock)
    prefix = folder / f"cycle_{number:03d}"
    pslog = prefix.with_name(prefix.name + "_oculus.log")
    unitylog = prefix.with_name(prefix.name + "_unity.log")
    prep = prefix.with_name(prefix.name + "_prepare.log")
    h = open_log(log, prep)
    start = time.monotonic()
    events = launcher.LauncherGuard()
    guard = None
    screen = None
    try:
        guard = events.acquire_launcher_guard()
        if guard is None:
            raise RuntimeError("Another preparation launcher is active")
        screen = TestScreen(launcher.Screen(), stop)
        running_at = launcher.prepare(screen=screen,
                                      restart=lambda: launcher.start_restart(pslog), log=log,
                                      settle=opts["settle"])
        stop.check()
        screen.close()
        screen = None
        drain(sock)
        stop.check()
        log.info("Launching %s; %.3fs since service Running; Unity log=%s", launcher.EXE,
                 time.monotonic()-running_at, unitylog)
        child = subprocess.Popen([str(launcher.EXE), "-logFile", str(unitylog)], cwd=str(launcher.EXE.parent))
        preparation_s = time.monotonic()-start
        log.info("SpaceCoaster process created: PID=%s", child.pid)
        ready_s = wait_ready(sock, child, stop, log, opts["timeout"])
        log.info("READY after %.2fs from Unity launch (not proof of headset presentation)", ready_s)
        until = time.monotonic() + opts["hold"]
        while time.monotonic() < until:
            stop.check()
            if child.poll() is not None:
                raise RuntimeError(f"SpaceCoaster exited during READY hold (code {child.returncode})")
            time.sleep(POLL)
        close_child(child, stop, log)
        return round(preparation_s, 3), round(ready_s, 3), round(time.monotonic()-start, 3)
    finally:
        if screen is not None:
            try:
                screen.close()
            except Exception:
                log.exception("Failed to close preparation screen")
        if guard is not None:
            events.close(guard)
        log.removeHandler(h)
        h.close()


def new_state(opts, boot, folder):
    return {"schema": 1, "phase": "running", "options": opts, "boot_id": boot,
            "reboots_done": 0, "boot_launches": 0, "launches_done": 0,
            "log_dir": str(folder), "task_registered": False, "started": walltime()}


def resume_state(state, current_boot):
    if state["phase"] != "awaiting_reboot":
        raise RuntimeError(f"Unexpected resume in phase {state['phase']}; no automatic continuation")
    if current_boot == state["boot_id"]:
        raise RuntimeError("Resume occurred without a new Windows boot; stopping test")
    if state["reboots_done"] >= state["options"]["reboots"]:
        raise RuntimeError("Reboot limit already reached")
    state.update(phase="running", boot_id=current_boot, boot_launches=0,
                 reboots_done=state["reboots_done"]+1)


def next_action(state):
    opts = state["options"]
    if state["boot_launches"] < opts["per_boot"]:
        return "launch"
    if state["reboots_done"] < opts["reboots"]:
        return "reboot"
    return "complete"


def write_result(folder, state, number, status, **details):
    record = {"time": walltime(), "launch": number, "boot": state["reboots_done"],
              "boot_id": state["boot_id"],
              "first_in_boot_group": state["boot_launches"] == 0,
              "first_after_planned_reboot": state["reboots_done"] > 0 and state["boot_launches"] == 0,
              "status": status, **details}
    with (folder / "cycles.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
        f.flush()
        os.fsync(f.fileno())


def request_reboot():
    # /t 0 avoids the implicit /f (force-close applications) of a nonzero timer.
    # The interruptible countdown happens in Python before this request.
    subprocess.run(["shutdown.exe", "/r", "/t", "0"], check=True, timeout=15,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def run_session(state, state_path, stop, log, launcher, sock):
    folder = Path(state["log_dir"])
    opts = state["options"]
    while True:
        stop.check()
        action = next_action(state)
        if action == "complete":
            return "completed"
        if action == "reboot":
            ensure_simulators_closed()
            log.info("Completed %d launches on this boot. Reboot %d/%d in %gs; ESC to stop.",
                     state["boot_launches"], state["reboots_done"]+1, opts["reboots"], REBOOT_COUNTDOWN)
            stop.wait(REBOOT_COUNTDOWN)
            state["phase"] = "awaiting_reboot"
            atomic_json(state_path, state)
            stop.check()
            request_reboot()
            # No further launches in this process. State stays awaiting_reboot
            # until the scheduled task observes a different boot ID.
            return "awaiting_reboot"
        number = state["launches_done"] + 1
        log.info("=== Launch %d/%d | reboot %d/%d | launch %d/%d on this boot ===", number,
                 opts["per_boot"]*(opts["reboots"]+1), state["reboots_done"], opts["reboots"],
                 state["boot_launches"]+1, opts["per_boot"])
        try:
            prep, ready, total = run_cycle(launcher, sock, stop, log, folder, number, opts)
        except BaseException as exc:
            write_result(folder, state, number, "stopped" if isinstance(exc, (StopRequested, KeyboardInterrupt)) else "failed", error=str(exc))
            raise
        write_result(folder, state, number, "passed", preparation_s=prep, ready_s=ready, total_s=total)
        state["launches_done"] += 1
        state["boot_launches"] += 1
        atomic_json(state_path, state)
        log.info("PASS launch %d: prep %.2fs, READY %.2fs, cycle %.2fs", number, prep, ready, total)
        stop.wait(1.0)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--per-boot", type=int, default=4, help="SpaceCoaster launches per boot (default 4)")
    p.add_argument("--reboots", type=int, default=10, help="maximum planned reboots (default 10; 0 disables reboot)")
    p.add_argument("--oculus-settle", type=float, default=10, help="seconds AFTER service Running (default 10)")
    p.add_argument("--timeout", type=float, default=120, help="Unity READY timeout after launch (default 120)")
    p.add_argument("--hold", type=float, default=5, help="seconds to remain READY before closing (default 5)")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--stop", action="store_true", help="persist stop request, including across reboots")
    modes.add_argument("--resume", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if args.per_boot < 1 or args.reboots < 0 or not all(math.isfinite(v) for v in (args.oculus_settle, args.timeout, args.hold)) or args.oculus_settle < 0 or args.timeout <= 0 or args.hold < 0:
        p.error("per-boot >= 1, reboots >= 0, finite nonnegative settling/hold, positive timeout required")
    return args


def finish(state, state_path, phase, log):
    state["phase"] = phase
    state["finished"] = walltime()
    atomic_json(state_path, state)
    if state.get("task_registered"):
        try:
            remove_resume_task()
            state["task_registered"] = False
            atomic_json(state_path, state)
        except Exception:
            log.exception("Could not remove resume task. State is terminal; disable/remove the task manually.")
    log.info("%s: %d successful launches, %d actual planned reboots. Logs: %s",
             phase.upper(), state["launches_done"], state["reboots_done"], state["log_dir"])


def main(argv=None):
    args = parse_args(argv)
    if os.name != "nt":
        print("Windows SHS PC only.", file=sys.stderr)
        return 2
    base = state_dir()
    base.mkdir(parents=True, exist_ok=True)
    state_path, stop_path = base / "state.json", base / "STOP"
    if args.stop:
        # Always persist the stop first, even from a non-elevated prompt. If the
        # runner is already gone and we are elevated, also clean up its task.
        stop_path.touch(exist_ok=True)
        print("Stop requested. No further launches or reboots after the runner observes it. "
              "If Windows is already restarting, the request persists into the next logon.")
        if is_admin():
            try:
                with run_guard():
                    if state_path.exists():
                        state = load_state(state_path)
                        if state["phase"] in {"running", "awaiting_reboot"} or state.get("task_registered"):
                            stop_log = logging.getLogger("spacecoaster_restart_stop")
                            stop_log.setLevel(logging.INFO)
                            open_log(stop_log, Path(state["log_dir"]) / "test.log")
                            finish(state, state_path, "stopped", stop_log)
                            print("No worker running; saved test stopped and resume task cleanup attempted.")
            except AlreadyRunning:
                pass  # Active runner will observe STOP and clean up.
            except Exception as exc:
                print(f"Stop marker saved, but cleanup failed: {exc}", file=sys.stderr)
                return 1
        return 0
    if not is_admin():
        print("Run from an Administrator command prompt.", file=sys.stderr)
        return 2
    log = logging.getLogger("spacecoaster_restart_test")
    log.setLevel(logging.INFO)
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    log.addHandler(stream)
    try:
        with run_guard():
            old = load_state(state_path) if state_path.exists() else None
            if args.resume:
                if not old:
                    print("No saved test; nothing to resume.")
                    return 0
                state = old
                folder = Path(state["log_dir"])
                folder.mkdir(parents=True, exist_ok=True)
                open_log(log, folder / "test.log")
                if state["phase"] in {"completed", "failed", "stopped"}:
                    if state.get("task_registered"):
                        finish(state, state_path, state["phase"], log)
                    return 0
                try:
                    if stop_path.exists():
                        finish(state, state_path, "stopped", log)
                        return 0
                    resume_state(state, boot_id())
                    atomic_json(state_path, state)
                    log.info("Resumed after planned reboot %d", state["reboots_done"])
                except Exception:
                    log.exception("Cannot resume safely")
                    finish(state, state_path, "failed", log)
                    return 1
            else:
                if old and (old["phase"] in {"running", "awaiting_reboot"} or old.get("task_registered")):
                    if not stop_path.exists():
                        raise RuntimeError("An earlier test is still armed. Use --stop, then --resume to clean it up before starting again.")
                    # We own the mutex and a stop was persisted; no worker remains.
                    open_log(log, Path(old["log_dir"]) / "test.log")
                    finish(old, state_path, "stopped", log)
                    if old.get("task_registered"):
                        raise RuntimeError("Previous resume task could not be removed; clean up first.")
                    for h in log.handlers[:]:
                        if isinstance(h, logging.FileHandler):
                            log.removeHandler(h)
                            h.close()
                ensure_shs_task_disabled()
                ensure_simulators_closed()
                launcher = import_launcher()
                if not launcher.EXE.is_file():
                    raise FileNotFoundError(launcher.EXE)
                opts = {"per_boot": args.per_boot, "reboots": args.reboots, "settle": args.oculus_settle,
                        "timeout": args.timeout, "hold": args.hold}
                print(f"Will perform up to {args.per_boot*(args.reboots+1)} launches and {args.reboots} automatic reboots.")
                print("Keep POC/motion output disabled, SHS stopped and its startup task disabled. Save other work.")
                if args.reboots:
                    print("The same Windows user must log in after each reboot (use existing automatic login if configured).")
                # Clear a previous session's marker before confirmation, not
                # after it: a concurrent --stop during confirmation must stick.
                stop_path.unlink(missing_ok=True)
                if input("Type START to begin: ").strip() != "START":
                    print("Cancelled; no changes made.")
                    return 0
                folder = Path(os.environ["LOCALAPPDATA"]) / "POC" / "logs" / "spacecoaster_restart_test" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                folder.mkdir(parents=True, exist_ok=False)
                open_log(log, folder / "test.log")
                state = new_state(opts, boot_id(), folder)
                atomic_json(state_path, state)
            stop = StopControl(stop_path, log)
            try:
                stop.check()
                ensure_shs_task_disabled()
                ensure_simulators_closed()
                launcher = import_launcher()
                if not launcher.EXE.is_file():
                    raise FileNotFoundError(launcher.EXE)
                # Bind both normal local ports before any Oculus restart; never
                # service the SHS control port or forward telemetry to POC.
                with exclusive_socket("0.0.0.0", SHS_PORT), exclusive_socket("127.0.0.1", PORT) as sock:
                    if not args.resume and state["options"]["reboots"]:
                        register_resume_task()
                        state["task_registered"] = True
                        atomic_json(state_path, state)
                    log.info("Test active. Hold ESC or run this script --stop to stop. Logs: %s", folder)
                    phase = run_session(state, state_path, stop, log, launcher, sock)
                if phase != "awaiting_reboot":
                    finish(state, state_path, phase, log)
                else:
                    log.info("Reboot requested; resume at next logon. State persisted.")
                return 0
            except (StopRequested, KeyboardInterrupt):
                stop_path.touch(exist_ok=True)
                finish(state, state_path, "stopped", log)
                log.info("Any already-running SpaceCoaster instance is left for the operator; no more reboots.")
                return 0
            except Exception:
                log.exception("Test failed; leaving any SpaceCoaster instance for diagnosis")
                finish(state, state_path, "failed", log)
                return 1
    except (Exception, KeyboardInterrupt) as exc:
        log.error("Test not started: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
