from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest


def _server(handler_type):
    server = HTTPServer(("127.0.0.1", 0), handler_type)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    return server, worker


def test_list_filters_and_local_pages_use_exact_query_values():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(parse_qs(urlsplit(self.path).query, keep_blank_values=True))
            page = int(parse_qs(urlsplit(self.path).query)["page"][0])
            payload = {
                "microvms": [],
                "links": {"pages": {"next": "?page=99"}}
                if page == 1
                else {"pages": {"next": None}},
                "meta": {"total": 0},
            }
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server, worker = _server(Handler)
    api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
    try:
        result, complete = api.list_all(
            region="mkc1", name="hm-demo", tag_name="intent-demo"
        )
        assert complete and result == []
        assert requests == [
            {
                "region": ["mkc1"],
                "name": ["hm-demo"],
                "tag_name": ["intent-demo"],
                "page": ["1"],
                "per_page": ["100"],
            },
            {
                "region": ["mkc1"],
                "name": ["hm-demo"],
                "tag_name": ["intent-demo"],
                "page": ["2"],
                "per_page": ["100"],
            },
        ]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize(
    "next_link",
    [
        "https://api.digitalocean.com/v2/microvms?page=88",
        "/v2/microvms?page=88",
        "?page=88",
    ],
)
def test_same_origin_next_is_metadata_only_and_local_page_continues(next_link):
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    paths = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            page = int(parse_qs(urlsplit(self.path).query)["page"][0])
            body = json.dumps(
                {
                    "microvms": [],
                    "links": {"pages": {"next": next_link if page == 1 else None}},
                    "meta": {"total": 0},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server, worker = _server(Handler)
    api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
    try:
        _items, complete = api.list_all()
        assert complete
        assert [parse_qs(urlsplit(path).query)["page"] for path in paths] == [
            ["1"],
            ["2"],
        ]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize(
    "link",
    [
        "https://user@api.digitalocean.com/v2/microvms?page=2",
        "https://api.digitalocean.com:443/v2/microvms?page=2",
        "https://evil.example/v2/microvms?page=2",
        "https://api.digitalocean.com/v2/other?page=2",
        "?page=not-a-number",
    ],
)
def test_untrusted_or_malformed_next_link_marks_incomplete(link):
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    api = object.__new__(_MicroVMAPI)
    api._MicroVMAPI__clock = __import__("time").monotonic
    api.list = lambda **_kwargs: {
        "microvms": [],
        "links": {"pages": {"next": link}},
        "meta": {"total": 1},
    }
    _items, complete = api.list_all()
    assert not complete


@pytest.mark.parametrize(
    "response",
    [
        {"microvms": [], "links": {}, "meta": {}},
        {
            "microvms": [{"id": "same"}, {"id": "same"}],
            "links": {},
            "meta": {"total": 2},
        },
        {"microvms": [{"id": "bad id"}], "links": {}, "meta": {"total": 1}},
        {"microvms": [{"id": "ok"}], "links": {}, "meta": {"total": True}},
    ],
)
def test_invalid_or_duplicate_pagination_results_are_incomplete(response):
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    api = object.__new__(_MicroVMAPI)
    api._MicroVMAPI__clock = __import__("time").monotonic
    api.list = lambda **_kwargs: response
    _items, complete = api.list_all()
    assert not complete


def test_duplicate_id_across_pages_and_more_than_ten_pages_are_incomplete():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    api = object.__new__(_MicroVMAPI)
    api._MicroVMAPI__clock = __import__("time").monotonic
    requested = []

    def duplicate(**kwargs):
        page = kwargs["page"]
        requested.append(page)
        return {
            "microvms": [{"id": "same"}],
            "links": {"pages": {"next": f"?page={page + 1}"}}
            if page == 1
            else {"pages": {}},
            "meta": {"total": 2},
        }

    api.list = duplicate
    values, complete = api.list_all()
    assert values == [{"id": "same"}] and not complete
    assert requested == [1, 2]

    requested.clear()
    api.list = lambda **kwargs: (
        requested.append(kwargs["page"])
        or {
            "microvms": [],
            "links": {"pages": {"next": "?page=2"}},
            "meta": {"total": 0},
        }
    )
    values, complete = api.list_all()
    assert values == [] and not complete and requested == [1, 2]

    requested.clear()
    api.list = lambda **kwargs: (
        requested.append(kwargs["page"])
        or {
            "microvms": [],
            "links": {"pages": {"next": f"?page={kwargs['page'] + 1}"}},
            "meta": {"total": 0},
        }
    )
    values, complete = api.list_all()
    assert values == [] and not complete and requested == list(range(1, 11))


def test_pagination_accepts_exact_item_limits_and_rejects_overfull_page():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    api = object.__new__(_MicroVMAPI)
    api._MicroVMAPI__clock = __import__("time").monotonic
    requested = []

    def full_page(**kwargs):
        page = kwargs["page"]
        requested.append(page)
        values = [{"id": f"vm-{page}-{index}"} for index in range(100)]
        return {
            "microvms": values,
            "links": {"pages": {"next": f"?page={page + 1}"}}
            if page < 10
            else {"pages": {}},
            "meta": {"total": 1000},
        }

    api.list = full_page
    values, complete = api.list_all()
    assert complete and len(values) == 1000 and requested == list(range(1, 11))
    api.list = lambda **_kwargs: {
        "microvms": [{"id": f"vm-{i}"} for i in range(101)],
        "links": {},
        "meta": {"total": 101},
    }
    values, complete = api.list_all()
    assert values == [] and not complete


def test_cumulative_pagination_body_cap_counts_retry_responses():
    from http.server import BaseHTTPRequestHandler

    from hermes_digitalocean_microvm.api import _MicroVMAPI, _OperationBudget

    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(503)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args):
            pass

    server, worker = _server(Handler)
    api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
    from time import monotonic

    budget = _OperationBudget(monotonic() + 20, response_bytes=10 * 1_048_576 - 1)
    try:
        values, complete = api.list_all(_budget=budget)
        assert values == [] and not complete
        assert len(calls) == 1 and budget.response_bytes == 10 * 1_048_576 + 1
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
