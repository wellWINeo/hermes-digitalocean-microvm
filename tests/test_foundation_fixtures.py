from __future__ import annotations

import importlib
import socket


def test_import_and_configuration_validation_are_offline_and_do_not_read_credentials(
    credential_source, monkeypatch
):
    source, reads = credential_source
    socket_calls: list[object] = []
    monkeypatch.setattr(
        socket, "create_connection", lambda *a, **k: socket_calls.append(a)
    )
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: socket_calls.append(a))

    import hermes_digitalocean_microvm
    from hermes_digitalocean_microvm.config import MicroVMConfig

    importlib.reload(hermes_digitalocean_microvm)
    config = MicroVMConfig(image="docker.io/library/python:3.13-slim", region="mkc1")

    assert config.region == "mkc1"
    assert callable(source)
    assert reads == []
    assert socket_calls == []


def test_network_guard_rejects_non_loopback_connections():
    import pytest

    with pytest.raises(AssertionError, match="non-loopback application socket"):
        socket.create_connection(("203.0.113.5", 443), timeout=0.01)


def test_test_fixtures_expose_deterministic_and_failure_seams(
    fake_time, deterministic_randomness, filesystem_failure, loopback_seams
):
    assert fake_time.monotonic() == 100.0
    fake_time.sleep(0.25)
    assert fake_time.monotonic() == 100.25
    assert fake_time.sleeps == [0.25]
    assert deterministic_randomness(4) == b"AAAA"
    assert deterministic_randomness(4) == b"BBBB"
    assert callable(filesystem_failure)
    assert callable(loopback_seams.connect)
    assert callable(loopback_seams.resolver)
