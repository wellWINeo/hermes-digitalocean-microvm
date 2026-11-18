import json
import socket
import threading
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from hermes_digitalocean_microvm.api import _HTTPStatusError, _MicroVMAPI
from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import cleanup
from hermes_digitalocean_microvm.state import ProfileStore

CONFIG = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")


@pytest.mark.parametrize("status", [400, 429, 500, 502, 503, 504])
def test_busy_and_retriable_delete_responses_observe_and_revalidate_before_redelete(
    tmp_path, status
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
    get_count = 0
    delete_count = 0
    vm = {
        "id": "vm-owned-1",
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": "running",
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal get_count
            get_count += 1
            events.append(
                (
                    "GET",
                    store.read_record(store.session_key("fictional-session"))["phase"],
                )
            )
            if get_count == 1:
                body, code = json.dumps({"microvm": vm}).encode(), 200
            elif get_count == 2:
                vm["state"] = "creating"
                body, code = json.dumps({"microvm": vm}).encode(), 200
            elif get_count == 3:
                vm["state"] = "running"
                body, code = json.dumps({"microvm": vm}).encode(), 200
            else:
                body, code = b"", 404
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            nonlocal delete_count
            delete_count += 1
            events.append(
                (
                    "DELETE",
                    store.read_record(store.session_key("fictional-session"))["phase"],
                )
            )
            self.send_response(status if delete_count == 1 else 204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    sleeps = []
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        api._MicroVMAPI__sleep = sleeps.append
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
        )
        # Every subsequent DELETE follows exact-ID observation and revalidation.
        assert delete_count == 2
        assert [kind for kind, _phase in events] == [
            "GET",
            "DELETE",
            "GET",
            "DELETE",
            "GET",
            "GET",
        ]
        assert all(phase == "delete_pending" for _kind, phase in events[1:])
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == "deleted"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize(
    ("state", "retry_after", "expected_deletes", "expected_error", "expected_phase"),
    [
        ("running", None, 2, None, "deleted"),
        ("creating", "181", 1, "deadline", "delete_pending"),
        ("checkpointing", None, 1, "unexpected delete rejection", "delete_pending"),
        (
            "unknown-provider-state",
            None,
            1,
            "unexpected delete rejection",
            "delete_pending",
        ),
    ],
)
def test_delete_400_busy_observations_are_bounded_and_revalidated(
    tmp_path,
    monkeypatch,
    state,
    retry_after,
    expected_deletes,
    expected_error,
    expected_phase,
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
    vm = {
        "id": record["id"],
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": state,
    }
    events = []
    deletes = 0
    gets = 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal gets
            gets += 1
            events.append(("GET", self.path))
            if deletes >= 2:
                self.send_response(404)
                body = b""
            else:
                self.send_response(200)
                body = json.dumps({"microvm": vm}).encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            nonlocal deletes
            deletes += 1
            events.append(("DELETE", self.path))
            self.send_response(400 if deletes == 1 else 204)
            if deletes == 1 and retry_after is not None:
                self.send_header("Retry-After", retry_after)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    sleeps = []
    monkeypatch.setattr(
        "hermes_digitalocean_microvm.lifecycle.time.sleep",
        lambda delay: (sleeps.append(delay), events.append(("SLEEP", delay))),
    )
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        failure = None
        try:
            cleanup(
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
            )
        except RuntimeError as exc:
            failure = exc
        assert deletes == expected_deletes
        assert [event[0] for event in events].count("DELETE") == expected_deletes
        expected_path = f"/v2/microvms/{record['id']}"
        assert all(
            path == expected_path for kind, path in events if kind in {"GET", "DELETE"}
        )
        if expected_deletes == 2:
            first_delete = next(
                i for i, event in enumerate(events) if event[0] == "DELETE"
            )
            second_delete = next(
                i
                for i, event in enumerate(events)
                if i > first_delete and event[0] == "DELETE"
            )
            assert any(
                event[0] == "GET" for event in events[first_delete + 1 : second_delete]
            )
            assert any(
                event[0] == "SLEEP"
                for event in events[first_delete + 1 : second_delete]
            )
            assert events[-1] == ("GET", expected_path)
        else:
            assert not sleeps
            assert [event[0] for event in events].count("GET") == 2
        if expected_error is None:
            assert failure is None
        else:
            assert failure is not None
            assert expected_error in str(failure).lower()
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == expected_phase
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_transport_disconnect_is_observed_before_retrying_delete(tmp_path):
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
    vm = {
        "id": record["id"],
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": "running",
    }
    events = []
    deletes = 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append("GET")
            if events.count("GET") >= 3:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = json.dumps({"microvm": vm}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            nonlocal deletes
            deletes += 1
            events.append("DELETE")
            if deletes == 1:
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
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
        api._MicroVMAPI__sleep = lambda _delay: None
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
        )
        assert events == ["GET", "DELETE", "GET", "DELETE", "GET"]
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == "deleted"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_shared_attempt_budget_exhaustion_keeps_delete_pending(tmp_path):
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
    vm = {
        "id": record["id"],
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": "creating",
    }

    class API:
        deletes = 0

        def get(self, resource_id, *, _budget):
            _budget.attempts += 1
            return {"microvm": vm}

        def delete(self, resource_id, *, _budget):
            self.deletes += 1
            _budget.attempts = 99
            raise _HTTPStatusError(429)

    api = API()
    with pytest.raises(RuntimeError, match="budget exhausted"):
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
        )
    assert api.deletes == 1
    assert (
        store.read_record(store.session_key("fictional-session"))["phase"]
        == "delete_pending"
    )


def test_unexpected_delete_400_retains_pending_without_retry(tmp_path):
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
    vm = {
        "id": record["id"],
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": "unknown-provider-state",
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

        def do_DELETE(self):
            events.append("DELETE")
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        with pytest.raises(RuntimeError, match="unexpected delete rejection"):
            cleanup(
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
            )
        assert events == ["GET", "DELETE", "GET"]
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == "delete_pending"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_identity_change_after_retryable_delete_stops_before_next_delete(tmp_path):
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
    vm = {
        "id": record["id"],
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": "creating",
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append("GET")
            if events.count("GET") == 2:
                vm["name"] = "foreign-name"
            body = json.dumps({"microvm": vm}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            events.append("DELETE")
            self.send_response(429)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        with pytest.raises(Exception, match="identity conflict"):
            cleanup(
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
            )
        assert events == ["GET", "DELETE", "GET"]
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == "conflict"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize(
    ("case", "expected_deletes", "expected_error"),
    [
        ("delta-overbudget", 1, "deadline"),
        ("date-overbudget", 1, "deadline"),
        ("delta-short", 2, None),
        ("invalid", 2, None),
    ],
)
def test_delete_retry_after_is_minimum_delay(
    tmp_path, monkeypatch, case, expected_deletes, expected_error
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
    vm = {
        "id": record["id"],
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": "running",
    }
    if case == "delta-overbudget":
        retry_after = "181"
    elif case == "date-overbudget":
        retry_after = format_datetime(datetime.now(UTC) + timedelta(seconds=600))
    elif case == "delta-short":
        retry_after = "1"
    else:
        retry_after = "not-a-date-or-number"

    events = []
    deletes = 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append(("GET", record["id"]))
            if deletes >= 2:
                self.send_response(404)
                body = b""
            else:
                self.send_response(200)
                body = json.dumps({"microvm": vm}).encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            nonlocal deletes
            deletes += 1
            events.append(("DELETE", record["id"]))
            self.send_response(429 if deletes == 1 else 204)
            if deletes == 1:
                self.send_header("Retry-After", retry_after)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    sleeps = []

    def recorded_sleep(delay):
        sleeps.append(delay)
        events.append(("SLEEP", delay))

    monkeypatch.setattr(
        "hermes_digitalocean_microvm.lifecycle.time.sleep", recorded_sleep
    )
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        failure = None
        try:
            cleanup(
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
            )
        except RuntimeError as exc:
            failure = exc
        assert deletes == expected_deletes
        assert [event[0] for event in events].count("DELETE") == expected_deletes
        if expected_error:
            assert [event[0] for event in events] == ["GET", "DELETE", "GET"]
            assert failure is not None
            assert expected_error in str(failure).lower()
            assert (
                store.read_record(store.session_key("fictional-session"))["phase"]
                == "delete_pending"
            )
        else:
            kinds = [event[0] for event in events]
            first_delete = kinds.index("DELETE")
            second_delete = kinds.index("DELETE", first_delete + 1)
            observed_get = kinds.index("GET", first_delete + 1)
            assert observed_get < second_delete
            delays = [
                event[1]
                for event in events[observed_get + 1 : second_delete]
                if event[0] == "SLEEP"
            ]
            assert delays
            assert delays[-1] >= (1 if case == "delta-short" else 0.25)
            assert failure is None
            assert kinds[-1] == "GET"
            assert (
                store.read_record(store.session_key("fictional-session"))["phase"]
                == "deleted"
            )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
