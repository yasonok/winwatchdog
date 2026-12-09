"""Single instance guard.

The watchdog binds a port on the loopback interface.  A second copy cannot
bind the same port, so it knows right away that someone else is already doing
the job and exits.
"""
import socket


class AlreadyRunning(RuntimeError):
    """Another watchdog already holds the lock."""


def acquire_lock(port, host="127.0.0.1"):
    """Take the lock. Keep the returned socket open for as long as needed."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
    try:
        sock.bind((host, int(port)))
        sock.listen(1)
    except OSError as exc:
        sock.close()
        raise AlreadyRunning(f"another watchdog is already running (port {port})") from exc
    return sock


def release_lock(sock):
    if sock is None:
        return
    try:
        sock.close()
    except OSError:
        pass
