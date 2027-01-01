"""Test-session safety net: no test may talk to the network.

Every connection or name lookup that is not loopback raises, so an accidental
live call to a job site or an AI provider fails loudly instead of happening.
"""
import socket

_LOCAL = {"127.0.0.1", "localhost", "::1"}
_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo


class NetworkBlocked(RuntimeError):
    pass


def _check(host):
    if isinstance(host, bytes):
        host = host.decode()
    if host is not None and host not in _LOCAL:
        raise NetworkBlocked(f"network access is blocked during tests: {host}")


def _connect(self, address):
    if isinstance(address, tuple):
        _check(address[0])
    return _real_connect(self, address)


def _connect_ex(self, address):
    if isinstance(address, tuple):
        _check(address[0])
    return _real_connect_ex(self, address)


def _getaddrinfo(host, *args, **kwargs):
    _check(host)
    return _real_getaddrinfo(host, *args, **kwargs)


socket.socket.connect = _connect
socket.socket.connect_ex = _connect_ex
socket.getaddrinfo = _getaddrinfo
