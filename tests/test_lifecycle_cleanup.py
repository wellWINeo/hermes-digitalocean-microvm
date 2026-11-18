import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from hermes_digitalocean_microvm.api import _MicroVMAPI
from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import cleanup
from hermes_digitalocean_microvm.state import ProfileStore

CONFIG = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")


def test_loopback_cleanup_requires_exact_identity_and_confirms_absence(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    binding = store.binding_record("fictional-session", "fictional-token")
    intent = store.new_intent()
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": "owned",
        "config_hash": "unused",
        "region": "mkc1",
        "image": CONFIG.image,
        "cpu": 1,
        "memory_mib": 2048,
        "id": "vm-owned-1",
    }
    store.reserve("fictional-session", record, 1)
    events = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append(
                (
                    "GET",
                    self.path,
                    store.read_record(store.session_key("fictional-session"))["phase"],
                )
            )
            if len([event for event in events if event[0] == "GET"]) == 1:
                vm = {
                    "id": "vm-owned-1",
                    "name": intent["name"],
                    "tags": [intent["profile_tag"], intent["intent_tag"]],
                    "region": "mkc1",
                    "source": {"oci_ref": CONFIG.image},
                    "size": {"cpu": 1, "memory": 2048},
                    "state": "running",
                }
                body, status = json.dumps({"microvm": vm}).encode(), 200
            else:
                body, status = b"", 404
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            events.append(
                (
                    "DELETE",
                    self.path,
                    store.read_record(store.session_key("fictional-session"))["phase"],
                )
            )
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        assert (
            cleanup(
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
            )
            is None
        )
        assert [event[0] for event in events] == ["GET", "DELETE", "GET"]
        assert events[0][2] == "owned"
        assert events[1][2] == "delete_pending"
        assert events[2][1] == "/v2/microvms/vm-owned-1"
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == "deleted"
        )
        store.reserve(
            "second-session",
            {
                **store.binding_record("second-session", "fictional-token"),
                "schema_version": 1,
                "phase": "intent",
            },
            1,
        )
        events.clear()
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
        )
        assert events == []
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize("delete_outcome", ["204", "lost", "404", "auth-denied"])
def test_loopback_cleanup_observes_terminated_until_same_id_is_absent(
    tmp_path, delete_outcome
):
    store = ProfileStore(tmp_path / "profile")
    binding = store.binding_record("fictional-session", "fictional-token")
    intent = store.new_intent()
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": "owned",
        "region": "mkc1",
        "image": CONFIG.image,
        "cpu": 1,
        "memory_mib": 2048,
        "id": "vm-owned-1",
    }
    store.reserve("fictional-session", record, 1)
    events = []
    gets = 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal gets
            gets += 1
            events.append(
                (
                    "GET",
                    self.path,
                    store.read_record(store.session_key("fictional-session"))["phase"],
                )
            )
            if gets == 1:
                vm = {
                    "id": "vm-owned-1",
                    "name": intent["name"],
                    "tags": [intent["profile_tag"], intent["intent_tag"]],
                    "region": "mkc1",
                    "source": {"oci_ref": CONFIG.image},
                    "size": {"cpu": 1, "memory": 2048},
                    "state": "running",
                }
                body, status = json.dumps({"microvm": vm}).encode(), 200
            elif delete_outcome == "auth-denied":
                body, status = b"", 403
            elif gets < 4:
                vm["state"] = "terminated"
                body, status = json.dumps({"microvm": vm}).encode(), 200
            else:
                body, status = b"", 404
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            events.append(
                (
                    "DELETE",
                    self.path,
                    store.read_record(store.session_key("fictional-session"))["phase"],
                )
            )
            if delete_outcome == "lost":
                self.close_connection = True
                return
            self.send_response(404 if delete_outcome == "404" else 204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        if delete_outcome == "auth-denied":
            with pytest.raises(RuntimeError, match="confirmation failed"):
                cleanup(
                    session_id="fictional-session",
                    credential="fictional-token",
                    store=store,
                    api=api,
                    allow_network=True,
                )
            assert [item[0] for item in events] == ["GET", "DELETE", "GET"]
            assert (
                store.read_record(store.session_key("fictional-session"))["phase"]
                == "delete_pending"
            )
            return
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
        )
        assert [item[0] for item in events] == ["GET", "DELETE", "GET", "GET", "GET"]
        assert [item[2] for item in events[1:]] == [
            "delete_pending",
            "delete_pending",
            "delete_pending",
            "delete_pending",
        ]
        assert events[-1][1] == "/v2/microvms/vm-owned-1"
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == "deleted"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_cleanup_rejects_copied_tags_when_exact_id_differs(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    binding = store.binding_record("fictional-session", "fictional-token")
    intent = store.new_intent()
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": "owned",
        "id": "vm-owned-1",
        "region": "mkc1",
        "image": CONFIG.image,
        "cpu": 1,
        "memory_mib": 2048,
    }
    store.reserve("fictional-session", record, 1)
    events = []

    class Foreign:
        def get(self, resource_id, **kwargs):
            events.append(("GET", resource_id))
            return {
                "microvm": {
                    "id": "vm-foreign",
                    "name": intent["name"],
                    "tags": [intent["profile_tag"], intent["intent_tag"]],
                    "region": "mkc1",
                    "source": {"oci_ref": CONFIG.image},
                    "size": {"cpu": 1, "memory": 2048},
                }
            }

        def delete(self, *args, **kwargs):
            events.append(("DELETE",))

    with pytest.raises(RuntimeError, match="conflict"):
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=Foreign(),
            allow_network=True,
        )
    assert events == [("GET", "vm-owned-1")]
    assert (
        store.read_record(store.session_key("fictional-session"))["phase"] == "conflict"
    )


def test_cleanup_denies_unowned_phases_and_never_requires_paid_authorization(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    binding = store.binding_record("fictional-session", "fictional-token")
    intent = store.new_intent()
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": "uncertain",
        "id": "vm-not-owned",
    }
    store.reserve("fictional-session", record, 1)

    class NoCalls:
        def get(self, *_args, **_kwargs):
            pytest.fail("unowned record must not dispatch")

    with pytest.raises(RuntimeError):
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=NoCalls(),
            allow_network=True,
        )
