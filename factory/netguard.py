"""Process-level egress block for the mock runtime (defence in depth, not an OS sandbox)."""
import socket
from .errors import PolicyDenied

_saved = {}


def _deny(*_a, **_k):
    raise PolicyDenied("network egress denied in LOCAL_MOCK")


def install():
    if _saved:
        return
    _saved["connect"] = socket.socket.connect
    _saved["connect_ex"] = socket.socket.connect_ex
    _saved["create_connection"] = socket.create_connection
    _saved["getaddrinfo"] = socket.getaddrinfo
    socket.socket.connect = _deny
    socket.socket.connect_ex = _deny
    socket.create_connection = _deny
    socket.getaddrinfo = _deny


def uninstall():
    if not _saved:
        return
    socket.socket.connect = _saved["connect"]
    socket.socket.connect_ex = _saved["connect_ex"]
    socket.create_connection = _saved["create_connection"]
    socket.getaddrinfo = _saved["getaddrinfo"]
    _saved.clear()
