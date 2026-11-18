from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass

import pytest


@dataclass
class FakeTime:
    monotonic_value: float = 100.0
    wall_value: float = 1_700_000_000.0
    sleeps: list[float] | None = None

    def __post_init__(self) -> None:
        if self.sleeps is None:
            self.sleeps = []

    def monotonic(self) -> float:
        return self.monotonic_value

    def wall(self) -> float:
        return self.wall_value

    def sleep(self, seconds: float) -> None:
        assert 0 <= seconds <= 180
        self.sleeps.append(seconds)
        self.monotonic_value += seconds
        self.wall_value += seconds


@dataclass(frozen=True)
class LoopbackSeams:
    connect: Callable[..., socket.socket]
    resolver: Callable[..., object]


@pytest.fixture(autouse=True)
def deny_non_loopback_application_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Forbid tests from opening or resolving non-loopback application sockets."""
    real_create_connection = socket.create_connection
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def loopback_address(host: object) -> bool:
        try:
            return ipaddress.ip_address(str(host).split("%", 1)[0]).is_loopback
        except ValueError:
            return False

    def guarded_connect(sock: socket.socket, address: object) -> None:
        host = address[0] if isinstance(address, tuple) and address else address
        if not loopback_address(host):
            raise AssertionError("test attempted a non-loopback application socket")
        real_connect(sock, address)

    def guarded_create_connection(address: tuple, *args: object, **kwargs: object):
        if not address or not loopback_address(address[0]):
            raise AssertionError("test attempted a non-loopback application socket")
        return real_create_connection(address, *args, **kwargs)

    def guarded_getaddrinfo(host: object, *args: object, **kwargs: object):
        if not loopback_address(host):
            raise AssertionError("test attempted non-loopback name resolution")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "create_connection", guarded_create_connection)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)


@pytest.fixture
def credential_source() -> tuple[Callable[[], str], list[str]]:
    reads: list[str] = []

    def source() -> str:
        reads.append("read")
        return "fictional-test-token"

    return source, reads


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def deterministic_randomness():
    """Provide a repeatable byte source for opaque IDs and keys in tests."""
    values = iter((b"A" * 32, b"B" * 32, b"C" * 32))
    return lambda size: next(values)[:size]


@pytest.fixture
def filesystem_failure(monkeypatch: pytest.MonkeyPatch):
    """Return a helper that injects a named stdlib filesystem failure point."""

    def fail(module: object, name: str) -> None:
        def injected(*_args: object, **_kwargs: object) -> None:
            raise OSError(f"injected filesystem failure at {name}")

        monkeypatch.setattr(module, name, injected)

    return fail


@pytest.fixture
def loopback_seams() -> LoopbackSeams:
    return LoopbackSeams(connect=socket.create_connection, resolver=socket.getaddrinfo)
