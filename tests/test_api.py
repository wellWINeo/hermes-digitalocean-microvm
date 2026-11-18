from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

import pytest


def test_api_rejects_duplicate_and_deep_json_from_real_server():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    payloads = [b'{"x":1,"x":2}', b'{"a":' + b"[" * 40 + b"0" + b"]" * 40 + b"}"]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = payloads.pop(0)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    api = _MicroVMAPI.for_loopback_tests("test-token", server.server_address)
    try:
        with pytest.raises(RuntimeError):
            api.options()
        with pytest.raises(RuntimeError):
            api.options()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_get_retries_retry_after_and_does_not_retry_client_errors():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    calls = []
    delays = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(503 if len(calls) == 1 else 200)
            if len(calls) == 1:
                self.send_header("Retry-After", "2")
            body = b'{"options":true}'
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    api = _MicroVMAPI.for_loopback_tests("test-token", server.server_address)
    api._MicroVMAPI__sleep = delays.append
    try:
        assert api.options() == {"options": True}
        assert len(calls) == 2
        assert delays == [2.0]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_get_retry_after_dates_invalid_and_deadline_use_fake_clocks():
    from email.utils import formatdate

    from hermes_digitalocean_microvm.api import _MicroVMAPI

    now = [100.0]
    wall = [1_700_000_000.0]
    api = _MicroVMAPI(
        "token",
        _clock=lambda: now[0],
        _wall_clock=lambda: wall[0],
        _sleep=lambda delay: now.__setitem__(0, now[0] + delay),
    )
    assert api._MicroVMAPI__retry_delay(formatdate(wall[0] + 4, usegmt=True)) == 4
    assert api._MicroVMAPI__retry_delay("not-a-date") == 0.25
    assert api._MicroVMAPI__retry_delay("9") == 9


def test_typed_operation_budget_stops_nested_request_at_fake_monotonic_deadline():
    from hermes_digitalocean_microvm.api import _MicroVMAPI, _OperationBudget

    now = [10.0]
    api = _MicroVMAPI("token", _clock=lambda: now[0])
    budget = _OperationBudget(11.0)
    budget.attempts = 7
    now[0] = 11.0
    with pytest.raises(RuntimeError, match="budget"):
        api.options(_budget=budget)
    assert budget.attempts == 7


def test_pagination_shared_attempt_budget_is_not_reset_per_page():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    api = object.__new__(_MicroVMAPI)
    api._MicroVMAPI__clock = __import__("time").monotonic
    calls = []

    def list_page(**kwargs):
        calls.append(kwargs)
        kwargs["_budget"].attempts += 100
        return {"microvms": [], "links": {"pages": {"next": "?page=2"}}}

    api.list = list_page
    # Each individual GET is within its retry ceiling, but enumeration may not
    # reset the operation-wide attempts budget for every locally built page.
    api._list_attempt_limit = 1
    values, complete = api.list_all()
    assert values == [] and complete is False
    assert len(calls) == 1
    assert calls[0]["_budget"].attempts == 100


def test_pagination_builds_local_pages_and_rejects_repeated_malformed_and_external_links():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    api = object.__new__(_MicroVMAPI)
    api._MicroVMAPI__clock = __import__("time").monotonic
    pages = []
    replies = [
        {
            "microvms": [{"id": "one"}],
            "links": {"pages": {"next": "?page=99"}},
            "meta": {"total": 2},
        },
        {"microvms": [{"id": "two"}], "links": {"pages": {}}, "meta": {"total": 2}},
    ]
    api.list = lambda **kwargs: pages.append(kwargs) or replies.pop(0)
    result = api.list_all()
    assert result == ([{"id": "one"}, {"id": "two"}], True)
    assert [p["page"] for p in pages] == [1, 2]

    for next_link in ("https://evil.example/v2/microvms?page=2", "garbage"):
        api.list = lambda next_link=next_link, **kwargs: {
            "microvms": [],
            "links": {"pages": {"next": next_link}},
        }
        values, complete = api.list_all()
        assert values == [] and not complete


def test_get_retry_ceiling_and_non_retriable_status_use_actual_server():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    calls = []
    statuses = [503, 503, 503, 400]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            status = statuses.pop(0)
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    api = _MicroVMAPI.for_loopback_tests("test-token", server.server_address)
    delays = []
    api._MicroVMAPI__sleep = delays.append
    try:
        with pytest.raises(RuntimeError, match="retry limit"):
            api.options()
        assert len(calls) == 3
        assert delays == [0.25, 0.5]
        with pytest.raises(RuntimeError, match="HTTP 400"):
            api.options()
        assert len(calls) == 4
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_get_retries_connection_failure_within_shared_attempt_budget():
    from hermes_digitalocean_microvm.api import _MicroVMAPI, _OperationBudget

    attempts = []

    def connect():
        attempts.append(1)
        if len(attempts) < 3:
            raise OSError("synthetic local connect failure")
        raise AssertionError("third attempt should use the loopback server")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"options":true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    api = _MicroVMAPI.for_loopback_tests("test-token", server.server_address)
    api._MicroVMAPI__factory = lambda: (
        connect()
        if len(attempts) < 2
        else __import__("socket").create_connection(server.server_address)
    )
    delays = []
    api._MicroVMAPI__sleep = delays.append
    budget = _OperationBudget(__import__("time").monotonic() + 10, attempts=98)
    try:
        with pytest.raises(RuntimeError, match="budget"):
            api.options(_budget=budget)
        assert budget.attempts == 100
        assert len(attempts) == 2
        assert delays == [0.25]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_api_real_loopback_contracts_and_restricts_operations():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    requests: list[tuple[str, str, str, dict[str, str], bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._respond()

        def do_POST(self):
            self._respond()

        def do_DELETE(self):
            self._respond()

        def _respond(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            requests.append(
                (
                    self.command,
                    self.path,
                    self.request_version,
                    dict(self.headers),
                    body,
                )
            )
            route = urlsplit(self.path).path
            if route == "/v2/microvms/options":
                payload = {"options": True}
            elif route == "/v2/microvms" and self.command == "GET":
                payload = {"microvms": [], "links": {}, "meta": {"total": 0}}
            elif self.command == "POST" and self.path.endswith("/resume"):
                payload = {"ack": True}
            elif self.command == "POST":
                payload = {"microvm": {"id": "vm_1"}}
            else:
                payload = {"microvm": {"id": "vm_1"}}
            encoded = json.dumps(payload).encode()
            self.send_response(
                204
                if self.command == "DELETE"
                else 201
                if self.command == "POST" and route == "/v2/microvms"
                else 200
            )
            if self.command != "DELETE":
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            if self.command != "DELETE":
                self.wfile.write(encoded)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    api = _MicroVMAPI.for_loopback_tests("test-token", server.server_address)
    try:
        assert api.options() == {"options": True}
        assert api.list(region="mkc1", name="hm-abc", page=2) == {
            "microvms": [],
            "links": {},
            "meta": {"total": 0},
        }
        assert api.get("vm_1") == {"microvm": {"id": "vm_1"}}
        assert api.create({"name": "hm-example"}) == {"microvm": {"id": "vm_1"}}
        assert api.resume("vm_1") == {}
        assert api.delete("vm_1") is None
        assert [(r[0], urlsplit(r[1]).path) for r in requests] == [
            ("GET", "/v2/microvms/options"),
            ("GET", "/v2/microvms"),
            ("GET", "/v2/microvms/vm_1"),
            ("POST", "/v2/microvms"),
            ("POST", "/v2/microvms/vm_1/resume"),
            ("DELETE", "/v2/microvms/vm_1"),
        ]
        assert (
            urlsplit(requests[1][1]).query
            == "region=mkc1&name=hm-abc&page=2&per_page=100"
        )
        for method, path, _, headers, body in requests:
            assert headers["Authorization"] == "Bearer test-token"
            assert headers["Accept"] == "application/json"
            assert headers["Host"] == "api.digitalocean.com"
            if method == "POST":
                assert headers["Content-Type"] == "application/json"
                if urlsplit(path).path == "/v2/microvms":
                    assert json.loads(body) == {"name": "hm-example"}
                else:
                    assert json.loads(body) == {}
            else:
                assert body == b""
        for invalid in ("", ".", "..", "../x", "a/b", "a%2fb", "a?x", "a\\b", "x\n"):
            with pytest.raises(ValueError):
                api.get(invalid)
        assert not any(
            hasattr(api, name) for name in ("exec", "files", "pause", "attach", "shell")
        )
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
