from __future__ import annotations

import threading
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest


class _Server:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self._respond()

            def do_POST(self):
                self._respond()

            def _respond(self):
                owner.calls += 1
                status, headers, body = owner.responses.pop(0)
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.worker = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.worker.start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()
        self.worker.join(timeout=2)


def _api(server, *, now=None, wall=None, sleeps=None, deadline=30):
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    now = now if now is not None else [10.0]
    wall = wall if wall is not None else [1_700_000_000.0]
    sleeps = sleeps if sleeps is not None else []

    def sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    api = _MicroVMAPI(
        "test-token",
        _connection_factory=lambda: __import__("socket").create_connection(
            server.http.server_address, timeout=2
        ),
        _clock=lambda: now[0],
        _wall_clock=lambda: wall[0],
        _sleep=sleep,
    )
    api._MicroVMAPI__request_deadline = deadline
    return api, now, wall, sleeps


def _retry(status, retry_after=None):
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return status, headers, b"{}"


def _ok():
    return 200, {}, b'{"options":true}'


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_retry_after_delta_beyond_deadline_makes_no_second_request(status):
    from hermes_digitalocean_microvm.api import _OperationBudget

    server = _Server([_retry(status, "8"), _ok()])
    now = [10.0]
    api, _, _, sleeps = _api(server, now=now, deadline=2)
    budget = _OperationBudget(11.0)
    try:
        with pytest.raises(RuntimeError, match="deadline"):
            api.options(_budget=budget)
        assert server.calls == 1
        assert sleeps == []
        assert budget.attempts == 1
    finally:
        server.close()


@pytest.mark.parametrize(
    "retry_after", ["Sun, 06 Nov 1994 08:49:37 GMT", "invalid", "1e300"]
)
def test_invalid_or_expired_retry_after_uses_bounded_fallback(retry_after):
    server = _Server([_retry(503, retry_after), _ok()])
    api, _, _, sleeps = _api(server)
    try:
        assert api.options() == {"options": True}
        assert server.calls == 2
        assert len(sleeps) == 1 and 0 < sleeps[0] <= 0.5
    finally:
        server.close()


def test_huge_numeric_retry_after_is_not_reinterpreted_as_fallback():
    server = _Server([_retry(503, "9" * 400), _ok()])
    api, _, _, sleeps = _api(server)
    try:
        with pytest.raises(RuntimeError, match="deadline"):
            api.options()
        assert server.calls == 1
        assert sleeps == []
    finally:
        server.close()


def test_retry_after_http_date_past_deadline_does_not_sleep_or_retry():
    server = _Server([_retry(503, formatdate(1_700_000_010, usegmt=True)), _ok()])
    api, _, _, sleeps = _api(server, deadline=2)
    try:
        with pytest.raises(RuntimeError, match="deadline"):
            api.options()
        assert server.calls == 1
        assert sleeps == []
    finally:
        server.close()


def test_valid_delta_and_http_date_are_minimum_delays_for_retriable_statuses():
    for status, header, expected in [
        (429, "1", 1.0),
        (502, formatdate(1_700_000_002, usegmt=True), 2.0),
        (503, "0", 0.0),
        (504, "1", 1.0),
    ]:
        server = _Server([_retry(status, header), _ok()])
        api, _, _, sleeps = _api(server)
        try:
            assert api.options() == {"options": True}
            assert server.calls == 2
            assert sleeps == [expected]
        finally:
            server.close()


def test_final_attempt_and_shared_budget_exhaustion_never_sleep():
    from hermes_digitalocean_microvm.api import _OperationBudget

    server = _Server([_retry(503, "1")] * 3)
    api, _, _, sleeps = _api(server)
    try:
        with pytest.raises(RuntimeError, match="retry limit"):
            api.options()
        assert server.calls == 3
        assert sleeps == [1.0, 1.0]
    finally:
        server.close()

    server = _Server([_retry(503, "1"), _ok()])
    api, _, _, sleeps = _api(server)
    budget = _OperationBudget(20, attempts=99)
    try:
        with pytest.raises(RuntimeError, match="budget"):
            api.options(_budget=budget)
        assert server.calls == 1
        assert sleeps == []
    finally:
        server.close()


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_do_not_retry(status):
    server = _Server([(status, {}, b'{"error":true}'), _ok()])
    api, _, _, sleeps = _api(server)
    try:
        with pytest.raises(RuntimeError, match=f"HTTP {status}"):
            api.options()
        assert server.calls == 1 and sleeps == []
    finally:
        server.close()


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"x":1,"x":2}'])
def test_malformed_json_or_schema_does_not_retry(body):
    server = _Server([(200, {}, body), _ok()])
    api, _, _, sleeps = _api(server)
    try:
        with pytest.raises(RuntimeError):
            api.options()
        assert server.calls == 1 and sleeps == []
    finally:
        server.close()


def test_create_ambiguous_status_is_single_request():
    server = _Server([_retry(503, "0"), _ok()])
    api, _, _, sleeps = _api(server)
    try:
        with pytest.raises(RuntimeError, match="HTTP 503"):
            api.create({"name": "hm-example"})
        assert server.calls == 1 and sleeps == []
    finally:
        server.close()
