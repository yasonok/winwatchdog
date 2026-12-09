"""Tests for winwatchdog. Nothing here starts a real service or touches the
network beyond a throwaway server on 127.0.0.1."""
import http.server
import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from winwatchdog.config import ConfigError, load_config, validate_config  # noqa: E402
from winwatchdog.health import (FileCheck, HttpCheck, ProcessCheck,  # noqa: E402
                                TcpCheck, build_check)
from winwatchdog.single import AlreadyRunning, acquire_lock, release_lock  # noqa: E402
from winwatchdog.watchdog import Service, Watchdog  # noqa: E402


class FakeProcess:
    def __init__(self, pid=4242):
        self.pid = pid
        self.alive = True

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        self.alive = False
        return 0

    def kill(self):
        self.alive = False


class FakeClock:
    def __init__(self, start=None):
        self.now = time.time() if start is None else start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def write_config(tmp_path, data):
    path = tmp_path / "services.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ------------------------------------------------------------------- config
def test_config_is_merged_with_the_defaults(tmp_path):
    path = write_config(tmp_path, {"services": [{"name": "api", "command": ["python", "a.py"]}]})
    cfg = load_config(path)
    assert cfg["check_interval"] == 15
    assert cfg["failure_threshold"] == 3
    assert cfg["services"][0]["name"] == "api"
    assert cfg["log_file"].endswith("watchdog.log")


def test_environment_variables_override_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("WINWATCHDOG_CHECK_INTERVAL", "42")
    monkeypatch.setenv("WINWATCHDOG_PYTHON", "pythonw")
    path = write_config(tmp_path, {"services": [{"name": "api", "command": ["python", "a.py"]}]})
    cfg = load_config(path)
    assert cfg["check_interval"] == 42
    assert cfg["python"] == "pythonw"


def test_config_rejects_an_unknown_health_type(tmp_path):
    path = write_config(tmp_path, {"services": [
        {"name": "api", "command": ["python", "a.py"], "health": {"type": "carrier-pigeon"}}]})
    with pytest.raises(ConfigError):
        load_config(path)


def test_config_rejects_a_duplicate_service_name(tmp_path):
    path = write_config(tmp_path, {"services": [
        {"name": "api", "command": ["python", "a.py"]},
        {"name": "api", "command": ["python", "b.py"]}]})
    with pytest.raises(ConfigError):
        load_config(path)


def test_config_rejects_a_service_without_a_command(tmp_path):
    path = write_config(tmp_path, {"services": [{"name": "api"}]})
    with pytest.raises(ConfigError):
        load_config(path)


# ------------------------------------------------------------------ health
def test_http_check_reports_a_healthy_service():
    server = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        assert HttpCheck(f"http://127.0.0.1:{port}/").check() is True
        assert HttpCheck(f"http://127.0.0.1:{port}/missing", expect_status=404).check() is True
    finally:
        server.shutdown()
        server.server_close()


def test_http_check_fails_when_nothing_listens():
    assert HttpCheck("http://127.0.0.1:1/health", timeout=1).check() is False


def test_tcp_check_finds_a_listening_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]
    try:
        assert TcpCheck(port=port).check() is True
    finally:
        sock.close()
    assert TcpCheck(port=port).check() is False


def test_file_check_looks_at_the_age_of_the_file(tmp_path):
    heartbeat = tmp_path / "heartbeat"
    heartbeat.write_text("x", encoding="utf-8")
    clock = FakeClock()
    assert FileCheck(heartbeat, max_age=60, now=clock).check() is True
    clock.advance(120)
    assert FileCheck(heartbeat, max_age=60, now=clock).check() is False
    assert FileCheck(tmp_path / "missing", max_age=60, now=clock).check() is False


def test_process_check_follows_the_process():
    process = FakeProcess()
    check = ProcessCheck(lambda: process)
    assert check.check() is True
    process.alive = False
    assert check.check() is False


def test_build_check_returns_none_without_a_spec():
    assert build_check(None) is None


# ----------------------------------------------------------------- service
def make_service(tmp_path, clock, launch_calls, healthy=True, threshold=3):
    spec = {
        "name": "api",
        "command": ["python", "server.py"],
        "cwd": str(tmp_path),
        "env": {},
        "auto_restart": True,
        "failure_threshold": threshold,
        "backoff_initial": 10,
        "backoff_max": 60,
        "python": "",
        "health": {"type": "http", "url": "http://127.0.0.1:1/health"},
    }

    def recorder(*args, **kwargs):
        launch_calls.append((args, kwargs))
        return FakeProcess()

    service = Service(spec, launch_fn=recorder, clock=clock)
    service.check = type("AlwaysHealthy", (), {"check": staticmethod(lambda: healthy)})()
    return service


def test_a_service_restarts_only_after_consecutive_failures(tmp_path):
    clock = FakeClock()
    calls = []
    service = make_service(tmp_path, clock, calls, healthy=False, threshold=3)
    assert service.tick() == "failed"
    assert service.tick() == "failed"
    assert calls == []
    assert service.tick() == "restarted"
    assert len(calls) == 1
    assert service.restarts == 1


def test_a_healthy_service_resets_the_failure_count(tmp_path):
    clock = FakeClock()
    calls = []
    service = make_service(tmp_path, clock, calls, healthy=False, threshold=2)
    service.tick()
    service.healthy = lambda: True
    assert service.tick() == "healthy"
    assert service.failures == 0


def test_the_backoff_grows_and_is_capped(tmp_path):
    clock = FakeClock()
    service = make_service(tmp_path, clock, [], healthy=False, threshold=1)
    assert service.backoff_delay() == 10
    service.backoff = 10
    assert service.backoff_delay() == 20
    service.backoff = 40
    assert service.backoff_delay() == 60
    service.backoff = 600
    assert service.backoff_delay() == 60


def test_a_restart_does_not_happen_again_before_the_backoff_is_over(tmp_path):
    clock = FakeClock()
    calls = []
    service = make_service(tmp_path, clock, calls, healthy=False, threshold=1)
    assert service.tick() == "restarted"
    assert len(calls) == 1
    assert service.tick() == "backoff"
    clock.advance(11)
    assert service.tick() == "restarted"
    assert len(calls) == 2


def test_a_service_that_should_not_be_restarted_is_only_reported(tmp_path):
    clock = FakeClock()
    calls = []
    service = make_service(tmp_path, clock, calls, healthy=False, threshold=1)
    service.auto_restart = False
    assert service.tick() == "failed"
    assert calls == []


# ---------------------------------------------------------------- watchdog
def test_the_watchdog_runs_one_round_over_all_services(tmp_path):
    path = write_config(tmp_path, {"services": [
        {"name": "api", "command": ["python", "a.py"]},
        {"name": "worker", "command": ["python", "b.py"]}]})
    cfg = load_config(path)
    calls = []
    watchdog = Watchdog(cfg, launch_fn=calls.append).build_checks()
    results = watchdog.run_once()
    assert [name for name, _ in results] == ["api", "worker"]


def test_the_watchdog_can_run_a_finite_number_of_rounds(tmp_path):
    path = write_config(tmp_path, {"services": [{"name": "api", "command": ["python", "a.py"]}]})
    cfg = load_config(path)
    slept = []
    watchdog = Watchdog(cfg, launch_fn=lambda *a, **k: FakeProcess(),
                        sleep=slept.append).build_checks()
    rounds = watchdog.run_forever(rounds=3)
    assert rounds == 3
    assert len(slept) == 2


# ------------------------------------------------------------ single instance
def test_only_one_watchdog_can_hold_the_lock():
    first = acquire_lock(0)
    port = first.getsockname()[1]
    try:
        with pytest.raises(AlreadyRunning):
            acquire_lock(port)
    finally:
        release_lock(first)


def test_the_lock_can_be_taken_again_after_it_is_released():
    first = acquire_lock(0)
    port = first.getsockname()[1]
    release_lock(first)
    second = acquire_lock(port)
    release_lock(second)


# ------------------------------------------------------------ edge cases
def test_a_missing_config_file_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="no such config file"):
        load_config(tmp_path / "missing.json")


def test_invalid_json_is_an_error(tmp_path):
    path = tmp_path / "services.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid JSON"):
        load_config(path)


def test_a_config_that_is_not_an_object_is_an_error(tmp_path):
    path = write_config(tmp_path, ["api"])
    with pytest.raises(ConfigError, match="JSON object"):
        load_config(path)


def test_services_must_be_a_list(tmp_path):
    path = write_config(tmp_path, {"services": {"name": "api"}})
    with pytest.raises(ConfigError, match="'services' must be a list"):
        load_config(path)


def test_a_health_check_without_its_target_is_rejected(tmp_path):
    for health in ({"type": "http"}, {"type": "tcp"}, {"type": "file"}, {"type": "command"}):
        path = write_config(tmp_path, {"services": [
            {"name": "api", "command": ["python", "a.py"], "health": health}]})
        with pytest.raises(ConfigError):
            load_config(path)


def test_a_non_positive_interval_is_rejected(tmp_path):
    for value in (0, -5, "15"):
        path = write_config(tmp_path, {"check_interval": value, "services": []})
        with pytest.raises(ConfigError, match="positive integer"):
            load_config(path)


def test_a_bad_environment_value_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("WINWATCHDOG_CHECK_INTERVAL", "soon")
    path = write_config(tmp_path, {"services": []})
    with pytest.raises(ConfigError, match="WINWATCHDOG_CHECK_INTERVAL"):
        load_config(path)


def test_an_empty_service_list_runs_a_round_with_no_results(tmp_path):
    path = write_config(tmp_path, {"services": []})
    watchdog = Watchdog(load_config(path)).build_checks()
    assert watchdog.run_once() == []


def test_process_check_without_a_process_is_unhealthy():
    assert ProcessCheck(None).check() is False
    assert ProcessCheck(lambda: None).check() is False


def test_command_check_uses_the_exit_code():
    from winwatchdog.health import CommandCheck
    assert CommandCheck([sys.executable, "-c", "raise SystemExit(0)"]).check() is True
    assert CommandCheck([sys.executable, "-c", "raise SystemExit(3)"]).check() is False


def test_command_check_that_times_out_or_is_missing_is_unhealthy(tmp_path):
    from winwatchdog.health import CommandCheck
    slow = [sys.executable, "-c", "import time; time.sleep(5)"]
    assert CommandCheck(slow, timeout=0.3).check() is False
    assert CommandCheck([str(tmp_path / "no-such-program")]).check() is False


def test_build_check_rejects_an_unknown_type():
    with pytest.raises(ValueError):
        build_check({"type": "carrier-pigeon"})
