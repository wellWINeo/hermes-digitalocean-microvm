import hashlib
import ipaddress
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.api import _HTTPStatusError
from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import acquire
from hermes_digitalocean_microvm.state import ProfileStore, StateError

CONFIG = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")


def _owned_store(tmp_path, *, phase="owned"):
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
        "phase": phase,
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
    return store, record


def _vm(record, state):
    return {
        "id": record["id"],
        "name": record["name"],
        "region": record["region"],
        "tags": [record["profile_tag"], record["intent_tag"]],
        "size": {"cpu": record["cpu"], "memory": record["memory_mib"]},
        "source": {"oci_ref": record["image"]},
        "state": state,
    }


class API:
    def __init__(self, vm=None, error=None):
        self.vm, self.error, self.calls = vm, error, []

    def get(self, resource_id, *, _budget):
        self.calls.append(("GET", resource_id))
        if self.error:
            raise self.error
        return {"microvm": self.vm}

    def resume(self, resource_id, *, _budget):
        self.calls.append(("POST resume", resource_id))
        return {}

    def options(self, **kwargs):
        raise AssertionError("recovery must not preflight or create")


@pytest.mark.parametrize(
    "state",
    [
        "creating",
        "resuming",
        "pausing",
        "failed",
        "unknown",
        "deleting",
        "terminated",
        "future-state",
    ],
)
def test_owned_recovery_fails_closed_for_non_running_states(tmp_path, state):
    store, record = _owned_store(tmp_path)
    api = API(_vm(record, state))
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    with pytest.raises(StateError):
        acquire(
            CONFIG,
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
            _clock=lambda: now[0],
            _sleep=sleep,
        )
    assert api.calls[0] == ("GET", record["id"])
    assert not any(call[0] == "POST resume" for call in api.calls)


def test_missing_owned_id_fails_without_replacement(tmp_path):
    store, record = _owned_store(tmp_path)
    api = API(error=_HTTPStatusError(404))
    with pytest.raises(StateError, match="missing"):
        acquire(
            CONFIG,
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
    assert api.calls == [("GET", record["id"])]


def test_identity_mismatch_is_quarantined_without_replacement(tmp_path):
    store, record = _owned_store(tmp_path)
    vm = _vm(record, "running")
    vm["name"] = "foreign-name"
    api = API(vm)
    with pytest.raises(StateError, match="conflict"):
        acquire(
            CONFIG,
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
    assert store.read_record(record["session_key"])["phase"] == "conflict"
    assert api.calls == [("GET", record["id"])]


def test_deleted_tombstone_and_changed_config_never_create_or_attach(tmp_path):
    store, record = _owned_store(tmp_path, phase="deleted")
    api = API(_vm(record, "running"))
    with pytest.raises(StateError, match="unresolved"):
        acquire(
            CONFIG,
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
    assert api.calls == []

    store2, record2 = _owned_store(tmp_path / "other")
    changed = MicroVMConfig(CONFIG.image, CONFIG.region, cpu=2, memory_mib=4096)
    api2 = API(_vm(record2, "running"))
    with pytest.raises(StateError, match="configuration changed"):
        acquire(
            changed,
            session_id="fictional-session",
            credential="fictional-token",
            store=store2,
            api=api2,
            allow_network=True,
            allow_paid_operations=True,
        )
    assert api2.calls == []


@pytest.mark.parametrize("recovery", [False, True], ids=["fresh", "recovery"])
def test_real_http_lifecycle_poll_backoff(tmp_path, recovery):
    from hermes_digitalocean_microvm.api import _MicroVMAPI

    store, _record = (
        _owned_store(tmp_path, phase="owned")
        if recovery
        else (ProfileStore(tmp_path / "profile"), None)
    )
    history = []
    remaining_states = ["creating"] * 5 + ["running"]

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status, value=None):
            data = b"" if value is None else json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def do_GET(self):
            history.append(("GET", self.path))
            if self.path == "/v2/microvms/options":
                self._reply(
                    200,
                    json.loads(
                        Path("tests/fixtures/options-document-derived.json").read_text()
                    ),
                )
                return
            current = store.read_record(store.session_key("fictional-session"))
            state = remaining_states.pop(0) if remaining_states else "running"
            self._reply(200, {"microvm": _vm(current, state)})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            history.append(("POST", self.path))
            if self.path.endswith("/resume"):
                self._reply(204)
                return
            assert (
                store.read_record(store.session_key("fictional-session"))["phase"]
                == "intent"
            )
            vm = {
                "id": "vm-test-1",
                "name": body["name"],
                "region": body["region"],
                "tags": body["tags"],
                "size": body["size"],
                "source": body["source"],
                "state": "creating",
            }
            self._reply(201, {"microvm": vm})

        def do_DELETE(self):
            history.append(("DELETE", self.path))
            self._reply(204)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    assert ipaddress.ip_address(server.server_address[0]).is_loopback
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    now, sleeps = [0.0], []

    def sleep(seconds):
        sleeps.append(seconds)
        history.append(("SLEEP", seconds))
        now[0] += seconds

    api = _MicroVMAPI(
        "fictional-token",
        _connection_factory=lambda: socket.create_connection(
            server.server_address, timeout=10
        ),
        _clock=lambda: now[0],
        _sleep=sleep,
    )
    try:
        handle = acquire(
            CONFIG,
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
            _clock=lambda: now[0],
            _sleep=sleep,
        )
        assert handle.resource_id == "vm-test-1"
        handle._active = False
        handle._stack.close()
        assert sleeps == [0.25, 0.5, 1.0, 2.0, 2.0]
        assert [entry[0] for entry in history].count("POST") == (0 if recovery else 1)
        assert [entry[0] for entry in history].count("DELETE") == 0
        poll_positions = [
            i
            for i, entry in enumerate(history)
            if entry[0] == "GET" and entry[1] == "/v2/microvms/vm-test-1"
        ]
        sleep_positions = [i for i, entry in enumerate(history) if entry[0] == "SLEEP"]
        assert len(poll_positions) == 6
        assert all(
            a < s < b
            for a, s, b in zip(poll_positions, sleep_positions, poll_positions[1:])
        )
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


@pytest.mark.parametrize("recovery", [False, True], ids=["fresh", "recovery"])
def test_real_http_poll_backoff_clips_to_shared_deadline(
    tmp_path, monkeypatch, recovery
):
    from hermes_digitalocean_microvm import lifecycle
    from hermes_digitalocean_microvm.api import _MicroVMAPI, _OperationBudget

    store, record = (
        _owned_store(tmp_path, phase="owned")
        if recovery
        else (ProfileStore(tmp_path / "profile"), None)
    )
    history = []

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, value=None):
            data = b"" if value is None else json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def do_GET(self):
            history.append(("GET", self.path))
            if self.path == "/v2/microvms/options":
                self.reply(
                    200,
                    json.loads(
                        Path("tests/fixtures/options-document-derived.json").read_text()
                    ),
                )
            else:
                current = store.read_record(store.session_key("fictional-session"))
                self.reply(200, {"microvm": _vm(current, "creating")})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            history.append(("POST", self.path))
            if self.path.endswith("/resume"):
                self.reply(204)
            else:
                self.reply(
                    201,
                    {
                        "microvm": {
                            "id": "vm-test-1",
                            "name": body["name"],
                            "region": body["region"],
                            "tags": body["tags"],
                            "size": body["size"],
                            "source": body["source"],
                            "state": "creating",
                        }
                    },
                )

        def do_DELETE(self):
            history.append(("DELETE", self.path))
            self.reply(204)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    assert ipaddress.ip_address(server.server_address[0]).is_loopback
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    now, sleeps = [0.0], []
    original_budget = _OperationBudget
    budgets = []

    def limited_budget(deadline):
        budget = original_budget(min(deadline, 0.6))
        budgets.append(budget)
        return budget

    monkeypatch.setattr(lifecycle, "_OperationBudget", limited_budget)

    def sleep(seconds):
        sleeps.append(seconds)
        history.append(("SLEEP", seconds))
        now[0] += seconds

    api = _MicroVMAPI(
        "fictional-token",
        _connection_factory=lambda: socket.create_connection(
            server.server_address, timeout=10
        ),
        _clock=lambda: now[0],
        _sleep=sleep,
    )
    try:
        with pytest.raises((RuntimeError, StateError), match="deadline|budget"):
            acquire(
                CONFIG,
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
                _clock=lambda: now[0],
                _sleep=sleep,
            )
        assert len(budgets) == 1 and now[0] == pytest.approx(0.6)
        assert sleeps == [0.25, pytest.approx(0.35)]
        assert not any(
            entry[0] in {"POST", "DELETE"} and entry[1].endswith("/resume")
            for entry in history
        )
        requests = [
            entry
            for entry in history
            if entry[0] == "GET" and entry[1] != "/v2/microvms/options"
        ]
        assert len(requests) == 2
        if recovery:
            assert store.read_record(record["session_key"])["phase"] == "owned"
        else:
            assert (
                store.read_record(store.session_key("fictional-session"))["phase"]
                == "delete_pending"
            )
    finally:
        server.shutdown()
        worker.join()
        server.server_close()
