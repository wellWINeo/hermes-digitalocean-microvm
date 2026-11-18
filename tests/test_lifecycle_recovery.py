import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.api import _MicroVMAPI
from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import acquire
from hermes_digitalocean_microvm.state import ProfileStore, StateError

OPTIONS = json.loads(Path("tests/fixtures/options-document-derived.json").read_text())
CONFIG = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")


@pytest.mark.parametrize(
    ("state", "lost_resume"),
    [("running", False), ("paused", False), ("paused", True)],
)
def test_reopen_owned_session_reuses_or_resumes_exact_vm(tmp_path, state, lost_resume):
    store = ProfileStore(tmp_path / "profile")
    binding = store.binding_record("fictional-session", "fictional-token")
    intent = store.new_intent()
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": "owned",
        "config_hash": "",
        "region": "mkc1",
        "image": "docker.io/library/python:3.13-slim",
        "cpu": 1,
        "memory_mib": 2048,
        "id": "vm-test-1",
    }
    # Use the same immutable fingerprint format as acquisition.
    import hashlib

    fingerprint = {
        "image": CONFIG.image,
        "region": CONFIG.region,
        "cpu": CONFIG.cpu,
        "memory_mib": CONFIG.memory_mib,
        "idle_timeout_seconds": CONFIG.idle_timeout_seconds,
        "egress": CONFIG.egress,
    }
    record["config_hash"] = hashlib.sha256(
        json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    store.reserve("fictional-session", record, CONFIG.capacity)
    events = []
    vm = {
        "id": "vm-test-1",
        "name": intent["name"],
        "region": "mkc1",
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "size": {"cpu": 1, "memory": 2048},
        "source": {"oci_ref": CONFIG.image},
        "state": state,
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append(("GET", self.path))
            payload = (
                OPTIONS if self.path.endswith("options") else {"microvm": dict(vm)}
            )
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            events.append(("POST", self.path))
            self.rfile.read(int(self.headers["Content-Length"]))
            vm["state"] = "running"
            if lost_resume:
                self.close_connection = True
                return
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        handle = acquire(
            CONFIG,
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
        assert handle.resource_id == "vm-test-1"
        assert handle.microvm["state"] == "running"
        handle._active = False
        handle._stack.close()  # Simulate abrupt worker exit for recovery fixture.
        assert events == (
            [("GET", "/v2/microvms/vm-test-1")]
            if state == "running"
            else [
                ("GET", "/v2/microvms/vm-test-1"),
                ("POST", "/v2/microvms/vm-test-1/resume"),
                ("GET", "/v2/microvms/vm-test-1"),
            ]
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_recovery_does_not_repeat_resume_when_get_still_reports_paused(tmp_path):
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
    import hashlib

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
        "cpu": CONFIG.cpu,
        "memory_mib": CONFIG.memory_mib,
        "id": "vm-test-1",
    }
    store.reserve("fictional-session", record, CONFIG.capacity)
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
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        with pytest.raises(StateError, match="remains paused"):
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
        assert events == ["GET", "POST", "GET", "POST", "GET", "POST", "GET"]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
