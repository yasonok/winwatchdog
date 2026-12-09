"""Health checks. Every check answers one question: is the service alive?"""
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000


class HealthCheck:
    """Base class. ``check()`` returns True when the service is healthy."""

    name = "none"

    def check(self):
        raise NotImplementedError

    def describe(self):
        return self.name


class HttpCheck(HealthCheck):
    """GET a URL and look at the status code."""

    name = "http"

    def __init__(self, url, timeout=5, expect_status=200):
        self.url = url
        self.timeout = timeout
        self.expect_status = expect_status

    def check(self):
        try:
            with urllib.request.urlopen(self.url, timeout=self.timeout) as response:
                return response.status == self.expect_status
        except urllib.error.HTTPError as exc:
            return exc.code == self.expect_status
        except Exception:
            return False

    def describe(self):
        return f"http {self.url}"


class TcpCheck(HealthCheck):
    """Open a TCP connection to a port."""

    name = "tcp"

    def __init__(self, host="127.0.0.1", port=1, timeout=3):
        self.host = host
        self.port = int(port)
        self.timeout = timeout

    def check(self):
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout):
                return True
        except OSError:
            return False

    def describe(self):
        return f"tcp {self.host}:{self.port}"


class FileCheck(HealthCheck):
    """The file has to be touched recently (a heartbeat file works well)."""

    name = "file"

    def __init__(self, path, max_age=60, now=None):
        self.path = Path(path)
        self.max_age = max_age
        self.now = now or time.time

    def check(self):
        try:
            stamp = self.path.stat().st_mtime
        except OSError:
            return False
        return (self.now() - stamp) <= self.max_age

    def describe(self):
        return f"file {self.path}"


class ProcessCheck(HealthCheck):
    """Is the process the watchdog started still running?

    ``process`` may be the process object itself or a callable that returns
    it, so the check keeps working after a restart.
    """

    name = "process"

    def __init__(self, process=None):
        self.process = process

    def _current(self):
        return self.process() if callable(self.process) else self.process

    def check(self):
        process = self._current()
        if process is None:
            return False
        poll = getattr(process, "poll", None)
        if poll is None:
            return True
        return poll() is None

    def describe(self):
        return "process"


class CommandCheck(HealthCheck):
    """Run a command; exit code 0 means healthy."""

    name = "command"

    def __init__(self, command, timeout=10, cwd=None):
        self.command = command
        self.timeout = timeout
        self.cwd = cwd

    def check(self):
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = CREATE_NO_WINDOW
        try:
            result = subprocess.run(self.command, capture_output=True, timeout=self.timeout,
                                    cwd=self.cwd, **kwargs)
        except Exception:
            return False
        return result.returncode == 0

    def describe(self):
        return f"command {' '.join(self.command)}"


def build_check(spec, process=None, now=None):
    """Build a check object from its configuration."""
    if spec is None:
        return None
    kind = spec.get("type")
    if kind == "http":
        return HttpCheck(spec["url"], timeout=spec.get("timeout", 5),
                         expect_status=spec.get("expect_status", 200))
    if kind == "tcp":
        return TcpCheck(spec.get("host", "127.0.0.1"), spec["port"],
                         timeout=spec.get("timeout", 3))
    if kind == "file":
        return FileCheck(spec["path"], max_age=spec.get("max_age", 60), now=now)
    if kind == "process":
        return ProcessCheck(process)
    if kind == "command":
        return CommandCheck(spec["command"], timeout=spec.get("timeout", 10),
                            cwd=spec.get("cwd"))
    raise ValueError(f"unknown health check type: {kind}")
