"""Configuration file handling.

One JSON file describes every service that should be watched.  Everything has
a usable default, so a minimal file looks like this::

    {
      "services": [
        {
          "name": "api",
          "command": ["python", "server.py"],
          "health": {"type": "http", "url": "http://127.0.0.1:8080/health"}
        }
      ]
    }
"""
import json
import os
from pathlib import Path

DEFAULTS = {
    # Port used for the single instance lock.
    "lock_port": 8099,
    # Seconds between two health checks.
    "check_interval": 15,
    # How many consecutive failures are needed before a service is restarted.
    "failure_threshold": 3,
    # Backoff after a restart, in seconds.
    "backoff_initial": 10,
    "backoff_max": 300,
    # Where the log goes.  Empty means "only the console".
    "log_file": "~/.winwatchdog/logs/watchdog.log",
    # Interpreter used to start services.  "pythonw" keeps a window away on
    # Windows, "python" is the safe choice everywhere else.
    "python": "",
    # Start the services when the watchdog starts.
    "start_on_boot": True,
    "services": [],
}

HEALTH_TYPES = ("http", "tcp", "file", "process", "command")


class ConfigError(ValueError):
    """The configuration file cannot be used."""


def _expand(value):
    return Path(os.path.expandvars(str(value))).expanduser()


def load_config(path):
    """Read the config file and merge it with the defaults."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"no such config file: {path}")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    cfg = dict(DEFAULTS)
    cfg.update(data)
    cfg.update(_env_overrides())
    cfg["log_file"] = str(_expand(cfg["log_file"])) if cfg.get("log_file") else ""
    cfg["config_path"] = str(path)
    validate_config(cfg)
    return cfg


def _env_overrides():
    """Environment variables win over the file."""
    overrides = {}
    mapping = {
        "WINWATCHDOG_LOCK_PORT": ("lock_port", int),
        "WINWATCHDOG_CHECK_INTERVAL": ("check_interval", int),
        "WINWATCHDOG_FAILURE_THRESHOLD": ("failure_threshold", int),
        "WINWATCHDOG_BACKOFF_INITIAL": ("backoff_initial", int),
        "WINWATCHDOG_BACKOFF_MAX": ("backoff_max", int),
        "WINWATCHDOG_LOG_FILE": ("log_file", str),
        "WINWATCHDOG_PYTHON": ("python", str),
    }
    for name, (key, cast) in mapping.items():
        value = os.environ.get(name)
        if value:
            try:
                overrides[key] = cast(value)
            except ValueError:
                raise ConfigError(f"{name} is not a valid value: {value}") from None
    return overrides


def validate_config(cfg):
    """Check the parts of the configuration that the watchdog relies on."""
    services = cfg.get("services")
    if not isinstance(services, list):
        raise ConfigError("'services' must be a list")
    seen = set()
    for service in services:
        if not isinstance(service, dict):
            raise ConfigError("every service must be an object")
        name = service.get("name")
        if not name:
            raise ConfigError("every service needs a name")
        if name in seen:
            raise ConfigError(f"duplicate service name: {name}")
        seen.add(name)
        command = service.get("command")
        if not command or not isinstance(command, (list, str)):
            raise ConfigError(f"service '{name}' needs a command (list or string)")
        health = service.get("health")
        if health is not None:
            if not isinstance(health, dict):
                raise ConfigError(f"service '{name}': health must be an object")
            kind = health.get("type")
            if kind not in HEALTH_TYPES:
                raise ConfigError(f"service '{name}': unknown health type '{kind}'")
            if kind == "http" and not health.get("url"):
                raise ConfigError(f"service '{name}': http health check needs a url")
            if kind == "tcp" and not health.get("port"):
                raise ConfigError(f"service '{name}': tcp health check needs a port")
            if kind == "file" and not health.get("path"):
                raise ConfigError(f"service '{name}': file health check needs a path")
            if kind == "command" and not health.get("command"):
                raise ConfigError(f"service '{name}': command health check needs a command")
    for key in ("lock_port", "check_interval", "failure_threshold",
                "backoff_initial", "backoff_max"):
        if not isinstance(cfg.get(key), int) or cfg[key] <= 0:
            raise ConfigError(f"'{key}' must be a positive integer")
    return cfg


def service_defaults(cfg, service):
    """Merge one service entry with the global settings."""
    merged = {
        "name": service["name"],
        "command": service["command"],
        "cwd": service.get("cwd"),
        "env": service.get("env") or {},
        "health": service.get("health"),
        "auto_restart": service.get("auto_restart", True),
        "python": service.get("python", cfg.get("python", "")),
        "failure_threshold": service.get("failure_threshold",
                                         cfg.get("failure_threshold", 3)),
        "backoff_initial": service.get("backoff_initial", cfg.get("backoff_initial", 10)),
        "backoff_max": service.get("backoff_max", cfg.get("backoff_max", 300)),
        "log_file": service.get("log_file") or cfg.get("log_file", ""),
    }
    if isinstance(merged["command"], str):
        merged["command"] = merged["command"].split()
    return merged
