from __future__ import annotations

import logging
import threading
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

SENTINEL = "fictional-token-SENTINEL"


def test_credential_source_exception_is_suppressed_everywhere(caplog):
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    def unavailable():
        raise RuntimeError(f"provider echoed {SENTINEL}")

    with pytest.raises(RuntimeError) as caught:
        _MicroVMAPI.from_credential_source(unavailable)
    rendered = "".join(traceback.format_exception(caught.value))
    caplog.set_level(logging.ERROR)
    logging.getLogger("credential-test").error("%s", caught.value)
    assert (
        SENTINEL not in str(caught.value) + repr(caught.value) + rendered + caplog.text
    )
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_provider_error_echoes_and_redirect_never_forward_token_or_escape(caplog):
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    second_origin_headers = []

    class SecondHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            second_origin_headers.append(dict(self.headers))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args):
            pass

    second = HTTPServer(("127.0.0.1", 0), SecondHandler)
    second_thread = threading.Thread(target=second.serve_forever, daemon=True)
    second_thread.start()
    hostile = (SENTINEL + " provider raw text", second.server_address)

    class FirstHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.endswith("redirect"):
                self.send_response(302)
                self.send_header(
                    "Location", f"http://127.0.0.1:{second.server_port}/stolen"
                )
                self.send_header("X-Provider-Echo", SENTINEL)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = (
                '{"error":"'
                + hostile[0]
                + '","failure_reason":"'
                + SENTINEL
                + '","header":"'
                + SENTINEL
                + '","descriptor":"'
                + SENTINEL
                + '"}'
            ).encode()
            self.send_response(500)
            self.send_header("X-Provider-Echo", SENTINEL)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    first = HTTPServer(("127.0.0.1", 0), FirstHandler)
    first_thread = threading.Thread(target=first.serve_forever, daemon=True)
    first_thread.start()
    api = _MicroVMAPI.for_loopback_tests(SENTINEL, first.server_address)
    try:
        with pytest.raises(RuntimeError) as failure:
            api.options()
        with pytest.raises(RuntimeError) as redirect:
            api._MicroVMAPI__request("GET", "/redirect", expected=(200,))
        caplog.set_level(logging.ERROR)
        logging.getLogger("api-test").error("%r %r", failure.value, redirect.value)
        rendered = "".join(traceback.format_exception(failure.value)) + "".join(
            traceback.format_exception(redirect.value)
        )
        combined = (
            str(failure.value)
            + repr(failure.value)
            + str(redirect.value)
            + repr(redirect.value)
            + rendered
            + caplog.text
        )
        assert SENTINEL not in combined
        assert "provider raw text" not in combined
        assert failure.value.__cause__ is None and failure.value.__context__ is None
        assert redirect.value.__cause__ is None and redirect.value.__context__ is None
        assert second_origin_headers == []
    finally:
        first.shutdown()
        first.server_close()
        first_thread.join(timeout=2)
        second.shutdown()
        second.server_close()
        second_thread.join(timeout=2)


def test_credentials_are_ascii_and_nominal_identity_echo_is_rejected():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    for credential in ("has space", "line\nfeed", "café"):
        with pytest.raises(ValueError):
            _MicroVMAPI(credential)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = (
                '{"microvms":[{"id":"safe-id","name":"' + SENTINEL + '"}]}'
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests(SENTINEL, server.server_address)
        with pytest.raises(RuntimeError, match="transport or response failure"):
            api.list()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_resource_path_injection_rejected_before_dispatch():
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    api = _MicroVMAPI("token")
    for malicious in ("../x", "%2fadmin", "id?x=1", "id\\x", "id\n"):
        with pytest.raises(ValueError):
            api.get(malicious)
