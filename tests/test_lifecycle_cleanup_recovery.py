import json
import multiprocessing
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from test_lifecycle_cleanup import CONFIG

from hermes_digitalocean_microvm.api import (
    _HTTPStatusError,
    _MicroVMAPI,
    _OperationBudget,
)
from hermes_digitalocean_microvm.lifecycle import OwnedHandle, cleanup
from hermes_digitalocean_microvm.state import ProfileStore, StateError


def seed(store, phase="delete_pending"):
    session = "restart-session"
    credential = "fictional-token"
    binding = store.binding_record(session, credential)
    intent = store.new_intent()
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": phase,
        "region": "mkc1",
        "image": CONFIG.image,
        "cpu": 1,
        "memory_mib": 2048,
        "id": "vm-recorded-exactly",
    }
    store.reserve(session, record, 1)
    return session, credential, intent, record


def vm(intent):
    return {
        "id": "vm-recorded-exactly",
        "name": intent["name"],
        "tags": [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": CONFIG.image},
        "size": {"cpu": 1, "memory": 2048},
        "state": "running",
    }


def test_restart_retries_delete_pending_using_only_recorded_id(tmp_path):
    root = tmp_path / "profile"
    store = ProfileStore(root)
    session, credential, intent, _record = seed(store)
    del store
    store = ProfileStore(root)  # Simulate a fresh controller/store after restart.
    events = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append(("GET", self.path))
            if len(events) == 1:
                body, status = json.dumps({"microvm": vm(intent)}).encode(), 200
            else:
                body, status = b"", 404
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            events.append(("DELETE", self.path))
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = _MicroVMAPI.for_loopback_tests(credential, server.server_address)
        cleanup(
            session_id=session,
            credential=credential,
            store=store,
            api=api,
            allow_network=True,
        )
        assert [event[0] for event in events] == ["GET", "DELETE", "GET"]
        assert all(event[1].endswith("vm-recorded-exactly") for event in events)
        assert store.read_record(store.session_key(session))["phase"] == "deleted"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_get_404_tombstone_write_failure_can_be_retried(tmp_path, monkeypatch):
    root = tmp_path / "profile"
    store = ProfileStore(root)
    session, credential, _intent, _record = seed(store)
    del store
    store = ProfileStore(root)

    class API:
        def get(self, resource_id, *, _budget):
            assert resource_id == "vm-recorded-exactly"
            raise _HTTPStatusError(404)

    original = store._atomic_write
    fail = True

    def fail_once(dir_fd, name, record, limit):
        nonlocal fail
        if fail and name.endswith(".json") and record.get("phase") == "deleted":
            fail = False
            raise OSError("injected filesystem failure")
        return original(dir_fd, name, record, limit)

    monkeypatch.setattr(store, "_atomic_write", fail_once)
    with pytest.raises(StateError, match="state write failed"):
        cleanup(
            session_id=session,
            credential=credential,
            store=store,
            api=API(),
            allow_network=True,
        )
    del store
    store = ProfileStore(root)
    cleanup(
        session_id=session,
        credential=credential,
        store=store,
        api=API(),
        allow_network=True,
    )
    assert store.read_record(store.session_key(session))["phase"] == "deleted"


def test_absence_marker_failure_does_not_tombstone_and_reopens_for_retry(
    tmp_path, monkeypatch
):
    root = tmp_path / "profile"
    store = ProfileStore(root)
    session, credential, _intent, _record = seed(store)
    original = store.confirm_cleanup_absence

    def fail_marker(_key):
        raise StateError("cleanup confirmation persistence failed")

    monkeypatch.setattr(store, "confirm_cleanup_absence", fail_marker)

    class API:
        def get(self, resource_id, *, _budget):
            assert resource_id == "vm-recorded-exactly"
            raise _HTTPStatusError(404)

    with pytest.raises(StateError, match="confirmation persistence failed"):
        cleanup(
            session_id=session,
            credential=credential,
            store=store,
            api=API(),
            allow_network=True,
        )
    assert store.read_record(store.session_key(session))["phase"] == "delete_pending"
    del store
    store = ProfileStore(root)
    monkeypatch.setattr(store, "confirm_cleanup_absence", original)
    cleanup(
        session_id=session,
        credential=credential,
        store=store,
        api=API(),
        allow_network=True,
    )
    assert store.read_record(store.session_key(session))["phase"] == "deleted"


def _probe_session_lock(root, session, result):
    with ProfileStore(root).session_lock(session):
        result.put("acquired")


def test_handle_cleanup_error_is_reported_and_releases_process_lock(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    session, credential, _intent, _record = seed(store, "owned")

    class FailingAPI:
        def get(self, *_args, **_kwargs):
            raise RuntimeError("safe failure")

    from contextlib import ExitStack

    stack = ExitStack()
    stack.enter_context(store.session_lock(session))
    handle = OwnedHandle(
        "vm-recorded-exactly",
        {},
        stack,
        store,
        session,
        credential,
        FailingAPI(),
        _OperationBudget(9999999999.0),
    )
    with pytest.raises(RuntimeError, match="safe failure"):
        handle.cleanup()
    # A separately spawned owner must acquire the released flock.
    context = multiprocessing.get_context("spawn")
    result = context.Queue()
    worker = context.Process(
        target=_probe_session_lock, args=(str(tmp_path / "profile"), session, result)
    )
    worker.start()
    assert result.get(timeout=5) == "acquired"
    worker.join(5)
    assert worker.exitcode == 0
    assert not handle._active


def test_normal_context_exit_attempts_and_confirms_owned_cleanup(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    session, credential, _intent, _record = seed(store, "owned")

    class GoneAPI:
        calls = 0

        def get(self, resource_id, *, _budget):
            self.calls += 1
            assert resource_id == "vm-recorded-exactly"
            raise _HTTPStatusError(404)

    from contextlib import ExitStack

    api = GoneAPI()
    stack = ExitStack()
    stack.enter_context(store.session_lock(session))
    handle = OwnedHandle(
        "vm-recorded-exactly",
        {},
        stack,
        store,
        session,
        credential,
        api,
        _OperationBudget(time.monotonic() - 1000),
    )
    with handle:
        pass
    assert api.calls == 1
    assert store.read_record(store.session_key(session))["phase"] == "deleted"


def test_explicit_handle_cleanup_uses_fresh_bounded_budget_after_long_use(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    session, credential, _intent, _record = seed(store, "owned")

    class GoneAPI:
        def get(self, resource_id, *, _budget):
            assert resource_id == "vm-recorded-exactly"
            now = time.monotonic()
            assert now < _budget.deadline <= now + 180
            raise _HTTPStatusError(404)

    from contextlib import ExitStack

    stack = ExitStack()
    stack.enter_context(store.session_lock(session))
    handle = OwnedHandle(
        "vm-recorded-exactly",
        {},
        stack,
        store,
        session,
        credential,
        GoneAPI(),
        _OperationBudget(time.monotonic() - 1000),
    )
    handle.cleanup()
    assert store.read_record(store.session_key(session))["phase"] == "deleted"
    assert not handle._active


def test_context_exit_preserves_body_error_and_releases_lock_without_network(tmp_path):
    """Legacy name; graceful context exit now attempts owned cleanup."""
    store = ProfileStore(tmp_path / "profile")
    session, credential, _intent, _record = seed(store, "owned")

    class FailingAPI:
        def get(self, *_args, **kwargs):
            budget = kwargs["_budget"]
            assert budget.deadline > time.monotonic()
            assert budget.deadline - time.monotonic() <= 180
            raise RuntimeError("safe cleanup failure")

    from contextlib import ExitStack

    stack = ExitStack()
    stack.enter_context(store.session_lock(session))
    handle = OwnedHandle(
        "vm-recorded-exactly",
        {},
        stack,
        store,
        session,
        credential,
        FailingAPI(),
        _OperationBudget(9999999999.0),
    )
    with pytest.raises(ValueError, match="original body failure") as caught, handle:
        raise ValueError("original body failure")
    assert any("cleanup failed" in note for note in caught.value.__notes__)
    assert all("provider-private" not in note for note in caught.value.__notes__)
    with store.session_lock(session):
        assert not handle._active
