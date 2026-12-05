#test_spacecoaster_launch_v256.py ver 1
"""Non-hardware regressions for formal SpaceCoaster preparation and pending launch."""
import logging
from types import SimpleNamespace

import pytest

from sim_host_service import server as shs
from sim_host_service.protocol import (
    PROTOCOL_VERSION, TYPE_PING, TYPE_PONG, TYPE_STARTUP, TYPE_SELECT_SIM,
    decode_message, encode_message,
)
from sim_host_service.sims import start_spacecoaster as launcher
from tools import spacecoaster_restart_test as harness


class Clock:
    now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Process:
    def __init__(self, code=None):
        self.returncode = code
        self.killed = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -1

    def communicate(self):
        return None, None


class Screen:
    def __init__(self):
        self.ticks = []

    def tick(self, status, elapsed):
        self.ticks.append((status, elapsed))


def test_prepare_waits_full_ten_seconds_after_running():
    clock, screen = Clock(), Screen()

    class Restart(Process):
        def poll(self):
            if clock() >= 12:
                self.returncode = 0
            return self.returncode

    process = Restart()
    at = launcher.prepare(screen=screen, restart=lambda: process,
                          log=logging.getLogger(__name__), clock=clock, sleep=clock.sleep)
    assert 12 <= at < 12.1
    assert 10 <= clock() - at < 10.1
    assert screen.ticks[-1][0] == "Starting SpaceCoaster..."
    assert not process.killed


@pytest.mark.parametrize("code", [1, 5])
def test_failed_restart_never_enters_settle(code):
    clock, screen = Clock(), Screen()
    with pytest.raises(RuntimeError, match="restart failed"):
        launcher.prepare(screen=screen, restart=lambda: Process(code),
                         log=logging.getLogger(__name__), clock=clock, sleep=clock.sleep)
    assert clock() == 0
    assert all(status == "Restarting Oculus service..." for status, _ in screen.ticks)


def test_restart_timeout_stops_shell_without_launch():
    clock, screen, process = Clock(), Screen(), Process()
    with pytest.raises(TimeoutError):
        launcher.prepare(screen=screen, restart=lambda: process, timeout=0.2,
                         log=logging.getLogger(__name__), clock=clock, sleep=clock.sleep)
    assert process.killed
    assert all(status != "Starting SpaceCoaster..." for status, _ in screen.ticks)


def test_test_harness_can_cancel_during_restart():
    clock, process = Clock(), Process()

    class StopScreen:
        def tick(self, status, elapsed):
            if elapsed >= 0.1:
                raise harness.StopRequested("stop")

    with pytest.raises(harness.StopRequested):
        launcher.prepare(screen=StopScreen(), restart=lambda: process,
                         log=logging.getLogger(__name__), clock=clock, sleep=clock.sleep)
    assert process.killed


def test_harness_imports_formal_launcher_and_retains_defaults():
    assert harness.import_launcher().SETTLE_SECONDS == 10
    args = harness.parse_args([])
    assert (args.per_boot, args.reboots, args.oculus_settle, args.timeout, args.hold) == (4, 10, 10, 120, 5)


@pytest.fixture
def launch_environment(tmp_path, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(shs.time, "monotonic", clock)
    visible = set()
    batches = []
    for key in ("spacecoaster", "nolimits2"):
        (tmp_path / f"{key}.bat").write_text("@echo off\n")
    manager = shs.WindowsSimManager({key: shs.SimConfig(key, start_batch=f"{key}.bat")
                                     for key in ("spacecoaster", "nolimits2")}, sims_dir=tmp_path)
    monkeypatch.setattr(manager, "is_running", lambda key: key in visible)
    def popen(args):
        process = Process()
        batches.append((args, process))
        return process
    monkeypatch.setattr(shs.subprocess, "Popen", popen)
    return manager, clock, visible, batches


def test_duplicate_start_and_select_are_idempotent(launch_environment):
    manager, clock, visible, batches = launch_environment
    assert manager.ensure_sim("spacecoaster")[0]
    for action in (manager.ensure_sim, manager.select_sim):
        ok, detail = action("spacecoaster")
        assert ok and "already pending" in detail
    assert len(batches) == 1
    assert manager.pending_sim == "spacecoaster"
    assert manager.launch_status == "Preparing spacecoaster"


def test_cross_sim_rejected_before_close_or_spawn(launch_environment, monkeypatch):
    manager, clock, visible, batches = launch_environment
    assert manager.ensure_sim("spacecoaster")[0]
    monkeypatch.setattr(manager, "close_sim", lambda *_: pytest.fail("closed pending simulator"))
    for action in (manager.ensure_sim, manager.select_sim):
        ok, detail = action("nolimits2")
        assert not ok and "launch pending: spacecoaster" in detail
    assert len(batches) == 1
    assert manager.active_sim() == "spacecoaster"


def test_batch_exit_zero_does_not_release_until_window(launch_environment, monkeypatch):
    manager, clock, visible, batches = launch_environment
    manager.ensure_sim("spacecoaster")
    batches[0][1].returncode = 0
    clock.now = 21
    manager.service_pending_launch()
    assert manager.launch_status == "Waiting for spacecoaster window"
    assert not manager.select_sim("nolimits2")[0]
    assert len(batches) == 1
    visible.add("spacecoaster")
    assert "Launch complete" in manager.service_pending_launch()
    assert manager.pending_sim == ""
    assert not manager.launch_status
    closed = []
    def close(key):
        visible.remove(key)
        closed.append(key)
        return True, "closed"
    monkeypatch.setattr(manager, "close_sim", close)
    assert manager.select_sim("nolimits2")[0]
    assert closed == ["spacecoaster"]
    assert len(batches) == 2


def test_visible_window_does_not_release_live_batch(launch_environment):
    manager, clock, visible, batches = launch_environment
    manager.ensure_sim("spacecoaster")
    visible.add("spacecoaster")
    manager.service_pending_launch()
    assert not manager.select_sim("nolimits2")[0]
    assert manager.pending_sim == "spacecoaster"
    batches[0][1].returncode = 0
    manager.service_pending_launch()
    assert not manager.pending_sim


def test_failed_batch_releases_guard_and_allows_explicit_retry(launch_environment):
    manager, clock, visible, batches = launch_environment
    manager.ensure_sim("spacecoaster")
    batches[0][1].returncode = 1
    assert "batch exit 1" in manager.service_pending_launch()
    assert manager.pending_sim == ""
    assert manager.active_sim() == ""
    assert "failed" in manager.launch_status
    assert len(batches) == 1  # No automatic retry.
    assert manager.ensure_sim("spacecoaster")[0]
    assert not manager.launch_error
    assert len(batches) == 2


def test_window_timeout_fails_closed_and_can_recover_on_late_window(launch_environment):
    manager, clock, visible, batches = launch_environment
    manager.ensure_sim("spacecoaster")
    batches[0][1].returncode = 0
    clock.now = 25
    manager.service_pending_launch()
    clock.now += shs.LAUNCH_WINDOW_TIMEOUT_S
    assert "Launch blocked" in manager.service_pending_launch()
    for target in ("spacecoaster", "nolimits2"):
        assert not manager.select_sim(target)[0]
    assert len(batches) == 1
    assert manager.pending_sim == "spacecoaster"
    visible.add("spacecoaster")
    assert "Launch complete" in manager.service_pending_launch()
    assert manager.pending_sim == ""


def test_long_running_batch_warns_but_is_not_terminated(launch_environment):
    manager, clock, visible, batches = launch_environment
    manager.ensure_sim("spacecoaster")
    clock.now = shs.LAUNCH_BATCH_WARNING_S
    assert "launcher still active" in manager.service_pending_launch()
    assert not manager.ensure_sim("nolimits2")[0]
    assert not batches[0][1].killed
    batches[0][1].returncode = 1
    assert "batch exit 1" in manager.service_pending_launch()
    assert not manager.pending_sim


def test_popen_failure_does_not_create_pending_guard(launch_environment, monkeypatch):
    manager, clock, visible, batches = launch_environment
    def fail(*_):
        raise OSError("launch failure")
    monkeypatch.setattr(shs.subprocess, "Popen", fail)
    assert manager.ensure_sim("spacecoaster") == (False, "launch failure")
    assert not manager.pending_sim


def test_pending_requests_keep_relay_state_and_heartbeat_alive(launch_environment):
    manager, clock, visible, batches = launch_environment
    service = shs.SimHostService(manager, time_func=clock, fan_enabled=False)
    peer = ("192.168.0.3", 12345)
    def request(kind, id, **fields):
        return decode_message(service.handle_datagram(encode_message({"type":kind,"id":id,
            "protocol":PROTOCOL_VERSION,**fields}), peer))
    assert request(TYPE_STARTUP, 1, sim="spacecoaster")["ok"]
    service._spacecoaster_unity_addr = ("127.0.0.1", 5555)
    service._spacecoaster_last_state = b"state,1\n"
    for kind, id in [(TYPE_STARTUP, 2), (TYPE_SELECT_SIM, 3)]:
        assert request(kind, id, sim="spacecoaster")["ok"]
        assert service._spacecoaster_unity_addr == ("127.0.0.1", 5555)
        assert service._spacecoaster_last_state == b"state,1\n"
    assert not request(TYPE_SELECT_SIM, 4, sim="nolimits2")["ok"]
    assert service._spacecoaster_last_state == b"state,1\n"
    clock.now += 5
    pong = request(TYPE_PING, 5)
    assert pong["type"] == TYPE_PONG and pong["active_sim"] == "spacecoaster"
    assert service.status_snapshot()["sim_launch_status"] == "Preparing spacecoaster"
    assert len(batches) == 1
    batches[0][1].returncode = 1
    request(TYPE_PING, 6)
    assert "batch exit 1" in service.status_snapshot()["sim_launch_status"]
    assert not manager.pending_sim


def test_reconnected_poc_can_receive_current_cached_state_during_pending(launch_environment):
    manager, clock, visible, batches = launch_environment
    service = shs.SimHostService(manager, time_func=clock, fan_enabled=False)
    peer = ("192.168.0.3", 11111)
    def startup(id, peer):
        return decode_message(service.handle_datagram(encode_message({"type": TYPE_STARTUP,
            "id": id, "protocol": PROTOCOL_VERSION, "sim": "spacecoaster"}), peer))
    assert startup(1, peer)["ok"]
    service._spacecoaster_unity_addr = ("127.0.0.1", 5555)
    service._spacecoaster_last_state = b"state,1\n"
    sent = []
    service._relay_sock = SimpleNamespace(sendto=lambda data, addr: sent.append((data, addr)))
    assert startup(2, ("192.168.0.3", 22222))["ok"]
    assert sent == [(b"state,1\n", ("192.168.0.3", 10009))]
    assert len(batches) == 1


def test_full_default_reboot_plan_simulated(tmp_path, monkeypatch):
    opts = {"per_boot":4, "reboots":10, "settle":10, "hold":5, "timeout":120}
    state = harness.new_state(opts, "boot0", tmp_path)
    state_path = tmp_path / "state.json"
    reboots = []
    launches = []
    def run_cycle(_launcher, _sock, _stop, _log, _folder, number, _opts):
        launches.append(number)
        return (20.0, 15.0, 40.0)
    monkeypatch.setattr(harness, "run_cycle", run_cycle)
    monkeypatch.setattr(harness, "request_reboot", lambda: reboots.append(True))
    monkeypatch.setattr(harness, "ensure_simulators_closed", lambda: None)
    stop = SimpleNamespace(check=lambda: None, wait=lambda *_: None)
    while True:
        phase = harness.run_session(state, state_path, stop, logging.getLogger(__name__), None, None)
        if phase == "awaiting_reboot":
            harness.resume_state(state, f"boot{len(reboots)}")
        else:
            assert phase == "completed"
            break
    assert len(reboots) == 10
    assert launches == list(range(1, 45))
    assert state["reboots_done"] == 10 and state["launches_done"] == 44


def test_resume_without_new_boot_is_rejected(tmp_path):
    state = harness.new_state({"per_boot":4, "reboots":10}, "boot0", tmp_path)
    state["phase"] = "awaiting_reboot"
    with pytest.raises(RuntimeError, match="without a new Windows boot"):
        harness.resume_state(state, "boot0")


def test_stop_marker_persists(tmp_path):
    stop = harness.StopControl(tmp_path / "STOP", logging.getLogger(__name__), key=lambda: True)
    with pytest.raises(harness.StopRequested):
        stop.check()
    assert stop.path.exists()
    with pytest.raises(harness.StopRequested):
        harness.StopControl(stop.path, logging.getLogger(__name__), key=lambda: False).check()


@pytest.mark.parametrize("restart_ok", [True, False])
def test_formal_main_closes_screen_before_unity_or_reports_failure(tmp_path, monkeypatch, restart_ok):
    exe = tmp_path / "CoasterMSU.exe"
    exe.touch()
    actions = []
    monkeypatch.setattr(launcher, "os", SimpleNamespace(name="nt", environ={"LOCALAPPDATA":str(tmp_path)}, getpid=lambda: 42))
    monkeypatch.setattr(launcher, "EXE", exe)
    class Guard:
        def acquire_launcher_guard(self):
            actions.append("guard")
            return 1
        def close(self, handle):
            actions.append("release")
    class FakeScreen:
        def __init__(self):
            actions.append("screen")
        def close(self):
            actions.append("close screen")
        def error(self, message, path):
            actions.append("error")
    def prepare(**kwargs):
        actions.append("prepare")
        if not restart_ok:
            raise RuntimeError("simulated restart failure")
        return 0
    def start(args, cwd):
        assert cwd == str(exe.parent)
        assert args[0] == str(exe) and args[1] == "-logFile"
        actions.append("unity")
        return SimpleNamespace(pid=123)
    monkeypatch.setattr(launcher, "LauncherGuard", Guard)
    monkeypatch.setattr(launcher, "Screen", FakeScreen)
    monkeypatch.setattr(launcher, "prepare", prepare)
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(Popen=start))
    assert launcher.main([]) == (0 if restart_ok else 1)
    assert actions == (["guard", "screen", "prepare", "close screen", "unity", "release"] if restart_ok
                       else ["guard", "screen", "prepare", "error", "release"])
