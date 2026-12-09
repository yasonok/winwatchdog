# winwatchdog

Keep a Python service alive on Windows, without a window in sight.

One JSON file describes what to watch. The watchdog checks every service on a
fixed interval, counts the failures, and restarts a service only after several
checks in a row failed. Between restarts it waits longer and longer, so a
service that is broken for good does not get restarted every five seconds.

Everything runs in the background with no console window: `pythonw.exe` plus
`DETACHED_PROCESS` and `CREATE_NO_WINDOW`.

## Features

- One config file, any number of services.
- Five kinds of health check: `http`, `tcp`, `file` (heartbeat), `process`,
  `command`.
- A restart only happens after N consecutive failures, with an exponential
  backoff in between.
- Only one watchdog runs at a time (a port on the loopback interface is the
  lock).
- Starts services with `pythonw` and hidden creation flags.
- Examples for registering the watchdog as a scheduled task.

## Install

```bash
git clone https://github.com/yasonok/winwatchdog.git
cd winwatchdog
python -m venv .venv
.venv/Scripts/activate
pip install -r requirements.txt
```

Python 3.9 or newer. The watchdog itself uses the standard library only.

## Use

```bash
python run_watchdog.py --config services.json
python run_watchdog.py --config services.json --once    # one round and exit
```

`examples/services.json` is a working example:

```json
{
  "lock_port": 8099,
  "check_interval": 15,
  "failure_threshold": 3,
  "backoff_initial": 10,
  "backoff_max": 300,
  "log_file": "~/.winwatchdog/logs/watchdog.log",
  "services": [
    {
      "name": "api",
      "command": ["python", "server.py"],
      "cwd": "C:/apps/api",
      "health": {
        "type": "http",
        "url": "http://127.0.0.1:8080/health"
      }
    }
  ]
}
```

### Settings

| Key | Default | What it does |
|---|---|---|
| `lock_port` | `8099` | port used for the single instance lock |
| `check_interval` | `15` | seconds between two rounds |
| `failure_threshold` | `3` | consecutive failures before a restart |
| `backoff_initial` | `10` | first backoff in seconds |
| `backoff_max` | `300` | longest backoff in seconds |
| `log_file` | `~/.winwatchdog/logs/watchdog.log` | log file, empty means console only |
| `python` | `""` | interpreter for the services, empty means "use mine" |
| `start_on_boot` | `true` | start the services when the watchdog starts |

Every service can override `failure_threshold`, `backoff_initial`,
`backoff_max`, `python`, `cwd`, `env` and `auto_restart`.

### Health checks

| Type | Needs | Healthy when |
|---|---|---|
| `http` | `url` | the URL answers with the expected status (200 by default) |
| `tcp` | `port` | a TCP connection succeeds |
| `file` | `path` | the file was touched less than `max_age` seconds ago |
| `process` | – | the process the watchdog started is still running |
| `command` | `command` | the command exits with code 0 |

A service without a health check is healthy as long as its process runs.

## Start at logon

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File examples/install-task.ps1
```

That registers a scheduled task that runs the watchdog at logon and restarts
the task itself if it ever dies. `examples/hidden-start.ps1` shows the same
idea for a single service: `pythonw.exe` plus `Start-Process -WindowStyle
Hidden`.

## Tests

```bash
python -m pytest -v
```

The suite never starts a real service. Restarts are recorded by a fake
launcher, the HTTP check runs against a throwaway server on `127.0.0.1`, and
the clock is a fake so the backoff can be tested without waiting.

## License

MIT, see [LICENSE](LICENSE).

---

## 繁體中文

winwatchdog 是在 Windows 上看住 Python 服務的小工具。設定檔是一個 JSON，
裡面寫要盯哪幾個服務、怎麼檢查健康狀態。

重點：

- 檢查方式有五種：`http`、`tcp`、`file`（心跳檔）、`process`、`command`。
- 連續失敗幾次才重啟（預設 3 次），重啟之間會愈等愈久（指數退避）。
- 同一時間只會有一隻看門狗在跑。
- 服務用 `pythonw.exe` 帶 `DETACHED_PROCESS` 啟動，不會跳出視窗。

安裝：

```bash
git clone https://github.com/yasonok/winwatchdog.git
cd winwatchdog
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

使用：

```bash
python run_watchdog.py --config services.json
python run_watchdog.py --config services.json --once    # 只跑一輪就結束
```

開機自動啟動：`examples/install-task.ps1` 會註冊一個工作排程。

測試：`python -m pytest -v`，不會真的啟動任何服務。

授權：MIT。
