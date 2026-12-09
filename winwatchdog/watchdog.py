"""The watchdog itself: check, count failures, restart with a backoff."""
import logging
import os
import time
from pathlib import Path

from . import launcher
from .config import service_defaults
from .health import build_check

log = logging.getLogger("winwatchdog")


class Service:
    """One watched service and everything the watchdog knows about it."""

    def __init__(self, spec, launch_fn=None, clock=None):
        self.spec = spec
        self.name = spec["name"]
        self.command = list(spec["command"])
        self.cwd = spec.get("cwd")
        self.env = spec.get("env") or {}
        self.auto_restart = spec.get("auto_restart", True)
        self.failure_threshold = int(spec.get("failure_threshold", 3))
        self.backoff_initial = int(spec.get("backoff_initial", 10))
        self.backoff_max = int(spec.get("backoff_max", 300))
        self.launch_fn = launch_fn or launcher.launch
        self.clock = clock or time.time
        self.process = None
        self.failures = 0
        self.restarts = 0
        self.next_attempt = 0.0
        self.backoff = 0
        self.check = None

    # ------------------------------------------------------------- helpers
    def start(self):
        """Start the service and remember the process."""
        self.process = self.launch_fn(
            self.command,
            cwd=self.cwd,
            env=self.env,
            python=self.spec.get("python", ""),
        )
        log.info("started %s (pid=%s)", self.name, getattr(self.process, "pid", "?"))
        return self.process

    def stop(self):
        launcher.terminate(self.process)
        self.process = None

    def healthy(self):
        """Run the health check. No check configured means "the process runs"."""
        if self.check is None:
            if self.process is None:
                return False
            poll = getattr(self.process, "poll", None)
            return poll is None or poll() is None
        try:
            return bool(self.check.check())
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("health check of %s raised %s", self.name, exc)
            return False

    def backoff_delay(self):
        """Exponential backoff, capped."""
        if self.backoff <= 0:
            return self.backoff_initial
        return min(self.backoff_max, self.backoff * 2)

    # ---------------------------------------------------------------- tick
    def tick(self):
        """One round for this service.

        Returns ``healthy``, ``failed``, ``backoff`` or ``restarted``.
        """
        now = self.clock()
        if self.healthy():
            if self.failures:
                log.info("%s is healthy again", self.name)
            self.failures = 0
            self.backoff = 0
            self.next_attempt = 0.0
            return "healthy"

        self.failures += 1
        log.warning("%s failed health check (%s)", self.name, self.failures)
        if not self.auto_restart:
            return "failed"
        if self.failures < self.failure_threshold:
            return "failed"
        if now < self.next_attempt:
            return "backoff"
        self.restarts += 1
        self.failures = 0
        self.stop()
        self.start()
        self.backoff = self.backoff_delay()
        self.next_attempt = now + self.backoff
        log.info("restarted %s, next attempt in %ss", self.name, self.backoff)
        return "restarted"


class Watchdog:
    """A set of services and the loop that watches them."""

    def __init__(self, cfg, launch_fn=None, clock=None, sleep=None):
        self.cfg = cfg
        self.services = []
        for entry in cfg.get("services", []):
            spec = service_defaults(cfg, entry)
            self.services.append(Service(spec, launch_fn=launch_fn, clock=clock))
        self.check_interval = int(cfg.get("check_interval", 15))
        self.clock = clock or time.time
        self.sleep = sleep or time.sleep

    def build_checks(self):
        """Attach a health check to every service."""
        for service in self.services:
            service.check = build_check(service.spec.get("health"),
                                        process=lambda svc=service: svc.process)
        return self

    def start_all(self):
        for service in self.services:
            service.start()
        return self

    def run_once(self):
        """One round over all services. Returns a list of results."""
        results = []
        for service in self.services:
            results.append((service.name, service.tick()))
        return results

    def run_forever(self, rounds=None):
        """Watch until interrupted. ``rounds`` limits the number of rounds."""
        count = 0
        while rounds is None or count < rounds:
            self.run_once()
            count += 1
            if rounds is None or count < rounds:
                self.sleep(self.check_interval)
        return count


def setup_logging(log_file="", level=logging.INFO):
    """Log to a file and to the console."""
    handlers = [logging.StreamHandler()]
    if log_file:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(path, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
        force=True,
    )
    return logging.getLogger("winwatchdog")


def build_services(cfg, launch_fn=None, clock=None):
    """Helper used by the command line entry point."""
    return Watchdog(cfg, launch_fn=launch_fn, clock=clock)


def main(argv=None):  # pragma: no cover - entry point
    import argparse

    from .config import load_config
    from .single import AlreadyRunning, acquire_lock, release_lock

    parser = argparse.ArgumentParser(
        prog="winwatchdog",
        description="Watch Python services on Windows and restart them when they break.")
    parser.add_argument("--config", required=True, help="path to the JSON config file")
    parser.add_argument("--once", action="store_true", help="run one round and exit")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    setup_logging(cfg.get("log_file", ""))
    log.info("winwatchdog start pid=%s", os.getpid())

    lock = None
    try:
        lock = acquire_lock(cfg["lock_port"])
    except AlreadyRunning as exc:
        log.info("%s, exiting", exc)
        return 0
    try:
        watchdog = Watchdog(cfg).build_checks()
        if cfg.get("start_on_boot", True):
            watchdog.start_all()
            watchdog.build_checks()
        if args.once:
            watchdog.run_once()
            return 0
        watchdog.run_forever()
        return 0
    finally:
        release_lock(lock)


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.exit(main())
