#start_spacecoaster.py ver 1
"""Show preparation progress, restart Oculus, and launch SpaceCoaster on Windows."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime
import logging
import os
from pathlib import Path
import subprocess
import sys
import time

EXE = Path(r"C:\Spacecoaster\CoasterMSU.exe")
SETTLE_SECONDS = 10.0  # Measured AFTER the service reports Running.
RESTART_TIMEOUT = 60.0
RESTART_COMMAND = (
    "$ErrorActionPreference='Stop'; "
    "Restart-Service -Name 'OVRService' -Force; "
    "$svc=Get-Service -Name 'OVRService'; "
    "$svc.WaitForStatus('Running',[TimeSpan]::FromSeconds(20)); "
    "if ($svc.Status -ne 'Running') { throw 'OVRService not Running' }; "
    "Write-Output 'OVRService Running'"
)


class LauncherGuard:
    """Prevent duplicate preparation processes in the interactive Windows session."""

    def __init__(self):
        self.kernel = k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k.CreateMutexW.restype = wintypes.HANDLE

    def acquire_launcher_guard(self):
        # A second batch invocation during preparation must not restart Oculus.
        ctypes.set_last_error(0)
        h = self.kernel.CreateMutexW(None, False, r"Local\MDX.SpaceCoaster.Prepare.Test01")
        err = ctypes.get_last_error()
        if not h:
            raise OSError(err, "Unable to create preparation guard")
        if err == 183:  # ERROR_ALREADY_EXISTS
            self.kernel.CloseHandle(h)
            return None
        return h

    def close(self, handle):
        self.kernel.CloseHandle(handle)


class Screen:
    def __init__(self):
        import tkinter as tk
        from tkinter import ttk

        self.root = root = tk.Tk()
        root.title("Preparing SpaceCoaster")
        root.configure(bg="#101b2d")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", lambda: None)
        root.attributes("-topmost", True)
        width = min(680, root.winfo_screenwidth() - 40)
        height = min(300, root.winfo_screenheight() - 60)
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 2)
        root.geometry(f"{width}x{height}+{x}+{y}")
        tk.Label(root, text="MDX MOTION SIMULATOR", bg="#101b2d", fg="#a8bdd2",
                 font=("Segoe UI", 11, "bold")).pack(pady=(24, 10))
        tk.Label(root, text="Preparing SpaceCoaster", bg="#101b2d", fg="white",
                 font=("Segoe UI", 24, "bold")).pack(pady=(0, 22))
        self.status = tk.Label(root, text="Restarting Oculus service...", bg="#101b2d",
                               fg="white", font=("Segoe UI", 15), wraplength=width-40)
        self.status.pack(pady=(0, 16))
        self.progress = ttk.Progressbar(root, mode="indeterminate", length=min(360, width-60))
        self.progress.pack(pady=(0, 16))
        self.progress.start(12)
        self.elapsed = tk.Label(root, text="Elapsed time: 0 seconds", bg="#101b2d",
                                fg="#a8bdd2", font=("Segoe UI", 11))
        self.elapsed.pack()
        root.update()

    def tick(self, status: str, elapsed: float):
        self.status.configure(text=status)
        self.elapsed.configure(text=f"Elapsed time: {int(elapsed)} seconds")
        self.root.update()

    def close(self):
        self.progress.stop()
        self.root.destroy()

    def error(self, message: str, log_path: Path):
        from tkinter import messagebox
        self.progress.stop()
        self.status.configure(text="SpaceCoaster preparation failed")
        self.root.update()
        messagebox.showerror("SpaceCoaster startup failed", f"{message}\n\nLog: {log_path}", parent=self.root)
        self.root.destroy()


def prepare(*, screen, restart, log, clock=time.monotonic, sleep=time.sleep,
            settle=SETTLE_SECONDS, timeout=RESTART_TIMEOUT):
    """Wait for a successful service restart, then apply the qualified fixed delay.

    Keep servicing the Tk screen throughout. The test harness can inject its
    stop check through screen.tick; any failure prevents Unity from launching.
    """
    begin = clock()
    process = None
    screen.tick("Restarting Oculus service...", 0)
    log.info("+%.3fs requesting OVRService restart", clock() - begin)
    try:
        process = restart()
        while process.poll() is None:
            screen.tick("Restarting Oculus service...", clock() - begin)
            if clock() - begin >= timeout:
                raise TimeoutError("Oculus restart command timed out; SpaceCoaster was not started.")
            sleep(0.05)
        process.communicate()
        log.info("PowerShell exit=%s", process.returncode)
        if process.returncode:
            raise RuntimeError("OVRService restart failed. Confirm SHS is running as Administrator.")
        running_at = clock()
        log.info("+%.3fs OVRService Running confirmed", running_at - begin)
        while clock() - running_at < settle:
            screen.tick("Preparing VR runtime...", clock() - begin)
            sleep(0.05)
        log.info("+%.3fs preparation complete; service settle=%.3fs",
                 clock()-begin, clock()-running_at)
        screen.tick("Starting SpaceCoaster...", clock() - begin)
        return running_at
    finally:
        if process is not None and process.poll() is None:
            # Terminating the shell does not guarantee cancellation of a
            # service operation, but Unity must not be launched on this path.
            process.kill()
            process.communicate()


def start_restart(log_file):
    # Redirect to a file rather than a pipe that could block a GUI polling loop.
    # PowerShell output is retained with the per-launch diagnostic logs.
    with log_file.open("w", encoding="utf-8") as out:
        return subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", RESTART_COMMAND],
            stdout=out, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="SpaceCoaster preparation and startup")
    parser.add_argument("--preview", action="store_true", help="show screen only; no service or simulator changes")
    args = parser.parse_args(argv)
    if args.preview:
        screen = Screen()
        start = time.monotonic()
        try:
            while time.monotonic() - start < 5:
                screen.tick("Preparing VR runtime...", time.monotonic() - start)
                time.sleep(0.05)
        finally:
            screen.close()
        return 0
    if os.name != "nt":
        print("This launcher requires Windows.", file=sys.stderr)
        return 1

    logs = Path(os.environ["LOCALAPPDATA"]) / "POC" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    log_path = logs / f"spacecoaster_prepare_{stamp}.log"
    ps_log = logs / f"spacecoaster_oculus_{stamp}.log"
    unity_log = logs / f"spacecoaster_unity_{stamp}.log"
    logging.basicConfig(filename=log_path, level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("spacecoaster_prepare")
    log.info("SpaceCoaster launcher ver 1 pid=%s Python=%s; delay=%.1fs", os.getpid(), sys.version.split()[0], SETTLE_SECONDS)
    events = None
    guard = None
    screen = None
    try:
        events = LauncherGuard()
        guard = events.acquire_launcher_guard()
        if guard is None:
            log.warning("Another SpaceCoaster preparation is already running; refusing duplicate launch")
            return 1
        if not EXE.is_file():
            raise FileNotFoundError(f"SpaceCoaster executable not found: {EXE}")
        screen = Screen()
        log.info("PowerShell output file: %s", ps_log)
        running_at = prepare(screen=screen, restart=lambda: start_restart(ps_log), log=log)
        screen.close()
        screen = None
        log.info("Launching %s (cwd=%s); %.3fs since service Running; Unity log=%s",
                 EXE, EXE.parent, time.monotonic()-running_at, unity_log)
        child = subprocess.Popen([str(EXE), "-logFile", str(unity_log)], cwd=str(EXE.parent))
        log.info("SpaceCoaster process created: PID=%s; VR presentation not verified", child.pid)
        return 0
    except Exception as exc:
        log.exception("Preparation or launch failed")
        print(f"SpaceCoaster startup failed: {exc}\nLog: {log_path}", file=sys.stderr)
        try:
            if screen is not None:
                screen.error(str(exc), log_path)
            else:
                # Includes a failure to create the process after closing the screen.
                ctypes.windll.user32.MessageBoxW(None, f"{exc}\n\nLog: {log_path}",
                                               "SpaceCoaster startup failed", 0x10 | 0x40000)
        except Exception:
            log.exception("Unable to display error dialog")
        return 1
    finally:
        if guard is not None:
            events.close(guard)


if __name__ == "__main__":
    raise SystemExit(main())
