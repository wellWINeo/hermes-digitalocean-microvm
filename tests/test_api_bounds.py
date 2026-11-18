from __future__ import annotations

import os
import socket
import threading
import time
from unittest.mock import patch

import pytest

from hermes_digitalocean_microvm.api import _MicroVMAPI, _resolve_dns


def _raw_server(response: bytes, *, trickle: float = 0.0):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    stopped = threading.Event()
    accepted: list[socket.socket] = []

    def serve():
        try:
            conn, _ = listener.accept()
            accepted.append(conn)
            conn.settimeout(1)
            data = b""
            while b"\r\n\r\n" not in data:
                part = conn.recv(4096)
                if not part:
                    return
                data += part
            try:
                if not trickle:
                    conn.sendall(response)
                else:
                    for byte in response:
                        conn.sendall(bytes([byte]))
                        time.sleep(trickle)
            except OSError:
                pass
        except OSError:
            pass
        finally:
            stopped.set()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return listener, thread, stopped, accepted, listener.getsockname()


def test_operation_budget_attempt_count_is_shared_across_public_requests():
    from hermes_digitalocean_microvm.api import _OperationBudget

    now = [10.0]
    budget = _OperationBudget(20.0)
    dispatches = []

    def dispatch(*args, **kwargs):
        dispatches.append((args[0], args[1]))
        return {}

    api = _MicroVMAPI("test-token", _clock=lambda: now[0])
    api._MicroVMAPI__single_request = dispatch
    api.options(_budget=budget)
    api.get("vm-1", _budget=budget)
    assert budget.attempts == 2
    assert dispatches == [("GET", "/v2/microvms/options"), ("GET", "/v2/microvms/vm-1")]


def test_list_all_uses_caller_operation_budget_without_resetting_it():
    from hermes_digitalocean_microvm.api import _OperationBudget

    now = [10.0]
    budget = _OperationBudget(20.0)
    api = _MicroVMAPI("test-token", _clock=lambda: now[0])
    calls = []

    def dispatch(method, path, body=None, *, expected, _timeout=None, _budget=None):
        calls.append(path)
        return {"microvms": [], "links": {"pages": {}}, "meta": {"total": 0}}

    api._MicroVMAPI__single_request = dispatch
    items, complete = api.list_all(_budget=budget)
    assert (items, complete) == ([], True)
    assert budget.attempts == 1
    assert calls == ["/v2/microvms?page=1&per_page=100"]


def test_operation_budget_is_shared_across_requests_and_bounds_loopback_timeout():
    from hermes_digitalocean_microvm.api import _OperationBudget

    budget = _OperationBudget(time.monotonic() + 1, attempts=100)
    server, thread, _, accepted, address = _raw_server(
        b"HTTP/1.1 200 OK\\r\\nContent-Length: 2\\r\\n\\r\\n{}"
    )
    api = _MicroVMAPI.for_loopback_tests("test-token", address)
    try:
        with pytest.raises(RuntimeError, match="budget"):
            api.options(_budget=budget)
        assert budget.attempts == 100
        thread.join(1)
        assert not accepted
    finally:
        server.close()


def test_resolver_subprocess_has_minimal_environment_and_no_http_or_token():
    sentinel = "parent-secret-sentinel"
    with patch.dict(os.environ, {"DO_TOKEN": sentinel}):
        assert _resolve_dns("localhost", timeout=3)
    from hermes_digitalocean_microvm import api

    assert "socket.getaddrinfo" in api._DNS_HELPER
    assert "http" not in api._DNS_HELPER.lower()
    assert sentinel not in api._DNS_HELPER


def test_resolver_output_is_bounded_and_validated():
    from hermes_digitalocean_microvm import api

    with (
        patch.object(api, "_DNS_HELPER", "print('x' * 20000)"),
        pytest.raises(ValueError, match="output exceeds limit"),
    ):
        _resolve_dns("localhost", timeout=2)
    with (
        patch.object(api, "_DNS_HELPER", "print('not-an-address')"),
        pytest.raises(ValueError, match="invalid DNS resolver output"),
    ):
        _resolve_dns("localhost", timeout=2)


def test_resolver_timeout_kills_and_reaps_real_helper():
    from hermes_digitalocean_microvm import api

    with patch.object(api, "_DNS_HELPER", "import time; time.sleep(30)"):
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            _resolve_dns("localhost", timeout=0.1)
        assert time.monotonic() - started < 2


def test_real_http_bounds_and_framing_close_socket():
    responses = [
        b"HTTP/1.1 200 OK\r\nContent-Length: 1048577\r\n\r\n" + b"x" * 1048577,
        b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{}",
        b"HTTP/1.1 200 OK\r\nContent-Length: nope\r\n\r\n{}",
        b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 2\r\n\r\n{}",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 2\r\n\r\n{}",
    ]
    for wire in responses:
        server, thread, stopped, accepted, address = _raw_server(wire)
        api = _MicroVMAPI.for_loopback_tests("test-token", address)
        try:
            with pytest.raises(RuntimeError):
                api.options()
            thread.join(2)
            assert stopped.is_set()
            assert accepted
            accepted[0].settimeout(1)
            try:
                assert accepted[0].recv(1) == b""
            except ConnectionResetError:
                pass
        finally:
            server.close()


def test_absolute_deadline_closes_trickled_status_headers_and_body():
    for wire in (
        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}",
        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}",
    ):
        server, thread, _, accepted, address = _raw_server(wire, trickle=0.01)
        api = _MicroVMAPI.for_loopback_tests("test-token", address)
        api._MicroVMAPI__request_deadline = 0.04
        try:
            started = time.monotonic()
            with pytest.raises(RuntimeError):
                api.options()
            assert time.monotonic() - started < 0.5
            thread.join(1)
            assert accepted
            accepted[0].settimeout(1)
            try:
                assert accepted[0].recv(1) == b""
            except ConnectionResetError:
                pass
        finally:
            server.close()
