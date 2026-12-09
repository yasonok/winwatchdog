"""Starting services without letting a window appear.

On Windows a service started from a script opens a console window unless the
creation flags say otherwise.  ``pythonw`` (no console at all) plus
DETACHED_PROCESS / CREATE_NO_WINDOW keeps everything invisible.
"""
import os
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def hidden_flags():
    """Creation flags that keep a child process invisible on Windows."""
    if os.name != "nt":
        return 0
    return DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW


def interpreter(python=""):
    """Pick the interpreter for a service.

    ``pythonw`` is the Windows interpreter without a console window.  When the
    caller does not ask for a specific one, use the interpreter that runs the
    watchdog.
    """
    if python:
        return python
    if os.name == "nt":
        base = os.path.basename(sys.executable)
        if base.lower().startswith("python"):
            return os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return sys.executable


def launch(command, cwd=None, env=None, python="", stdout=None, stderr=None):
    """Start a service in the background and return the process object."""
    argv = list(command)
    if python:
        argv = [interpreter(python)] + argv
    environment = dict(os.environ)
    environment.update(env or {})
    return subprocess.Popen(
        argv,
        cwd=cwd or None,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=stdout if stdout is not None else subprocess.DEVNULL,
        stderr=stderr if stderr is not None else subprocess.DEVNULL,
        creationflags=hidden_flags(),
    )


def terminate(process, timeout=5):
    """Stop a process, politely first."""
    if process is None:
        return False
    try:
        process.terminate()
    except Exception:
        return False
    try:
        process.wait(timeout=timeout)
    except Exception:
        try:
            process.kill()
        except Exception:
            return False
    return True
