import hashlib
import json
import threading
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import acquire
from hermes_digitalocean_microvm.state import ProfileStore, StateError

CONFIG = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")


def _owned_store(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    binding = store.binding_record("fictional-session", "fictional-token")
    intent = store.new_intent()
    fingerprint = {
        "image": CONFIG.image,
        "region": CONFIG.region,
        "cpu": CONFIG.cpu,
        "memory_mib": CONFIG.memory_mib,
        "idle_timeout_seconds": CONFIG.idle_timeout_seconds,
        "egress": CONFIG.egress,
    }
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": "owned",
        "config_hash": hashlib.sha256(
            json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "region": CONFIG.region,
        "image": CONFIG.image,
        "cpu": 1,
        "memory_mib": 2048,
        "id": "vm-test-1",
    }
    store.reserve("fictional-session", record, CONFIG.capacity)
    return store, intent


@pytest.mark.parametrize(
    "retry_after",
    [
        "181",
        "200000",
        "9" * 400,
        format_datetime(datetime.now(UTC) + timedelta(seconds=200_000), usegmt=True),
    ],
)
def test_resume_retry_after_beyond_lifecycle_deadline_stops_mutation(
    tmp_path, retry_after
):
    store, intent = _owned_store(tmp_path)
    vm = {
        "id": "vm-test-1",
        "name": intent["name"],
        "region": CONFIG.region,
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "size": {"cpu": 1, "memory": 2048},
        "source": {"oci_ref": CONFIG.image},
        "state": "paused",
    }
    events = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append("GET")
            body = json.dumps({"microvm": vm}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            events.append("POST")
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(429)
            self.send_header("Retry-After", retry_after)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        from hermes_digitalocean_microvm.api import _MicroVMAPI

        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        failure = None
        try:
            acquire(
                CONFIG,
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
                _sleep=lambda _: None,
            )
        except (StateError, RuntimeError) as exc:
            failure = exc
        # Check forbidden mutation before checking the eventual failure.
        assert events.count("POST") == 1
        assert events == ["GET", "POST"]
        assert failure is not None
        assert "deadline" in str(failure)
        key = store.binding_record("fictional-session", "fictional-token")[
            "session_key"
        ]
        assert store.read_record(key)["phase"] == "owned"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_resume_retry_rechecks_identity_before_mutation(tmp_path):
    store, intent = _owned_store(tmp_path)
    vm = {
        "id": "vm-test-1",
        "name": intent["name"],
        "region": CONFIG.region,
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "size": {"cpu": 1, "memory": 2048},
        "source": {"oci_ref": CONFIG.image},
        "state": "paused",
    }
    events = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append("GET")
            if events.count("GET") == 2:
                vm["name"] = "changed-identity"
            body = json.dumps({"microvm": vm}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            events.append("POST")
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        from hermes_digitalocean_microvm.api import _MicroVMAPI

        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        with pytest.raises(StateError, match="identity conflict"):
            acquire(
                CONFIG,
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
                _sleep=lambda _: None,
            )
        assert events == ["GET", "POST", "GET"]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
