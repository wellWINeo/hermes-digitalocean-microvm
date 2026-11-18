import json
import os
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.api import _MicroVMAPI
from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import OwnedHandle, acquire, cleanup
from hermes_digitalocean_microvm.state import ProfileStore, StateError

OPTIONS = json.loads(Path("tests/fixtures/options-document-derived.json").read_text())


def _server(events):
    vm = {
        "id": "vm-test-1",
        "name": "",
        "region": "",
        "tags": [],
        "size": {},
        "source": {},
        "state": "running",
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append(("GET", self.path))
            body = OPTIONS if self.path.endswith("options") else {"microvm": vm}
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            events.append(("POST", self.path))
            vm.update(
                name=body["name"],
                region=body["region"],
                tags=body["tags"],
                size=body["size"],
                source=body["source"],
            )
            data = json.dumps({"microvm": vm}).encode()
            self.send_response(201)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_DELETE(self):
            events.append(("DELETE", self.path))
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_owned_handle_repr_does_not_expose_credential():
    sentinel = "fictional-secret-sentinel"
    handle = OwnedHandle("vm-fictional", {}, ExitStack(), _credential=sentinel)
    assert sentinel not in repr(handle)


def test_owned_receipt_directory_fsync_failure_does_not_delete_or_release(
    tmp_path, monkeypatch
):
    store = ProfileStore(tmp_path / "profile")
    events = []
    server, thread = _server(events)
    fired = False
    real_fsync = os.fsync
    key = store.session_key("fictional-session")

    def fail_receipt_directory(fd):
        nonlocal fired
        info = os.fstat(fd)
        current = store.read_record(key)
        if (
            not fired
            and info.st_ino == os.fstat(store._records_fd).st_ino
            and current is not None
            and current.get("phase") == "owned"
        ):
            fired = True
            raise OSError("injected receipt directory fsync failure")
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_receipt_directory)
    api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
    try:
        with pytest.raises(
            RuntimeError, match="receipt persistence failed; known ID vm-test-1"
        ) as caught:
            acquire(
                MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
            )
        assert fired
        assert "known ID vm-test-1" in str(caught.value)
        assert [method for method, _ in events].count("POST") == 1
        assert [method for method, _ in events].count("DELETE") == 0
        assert store.read_record(key)["phase"] == "owned"
        assert [method for method, _ in events].count("GET") == 1
        monkeypatch.setattr(os, "fsync", real_fsync)
        reopened = ProfileStore(tmp_path / "profile")
        assert reopened.read_record(key)["phase"] == "owned"
        with pytest.raises(StateError):
            cleanup(
                session_id="fictional-session",
                credential="fictional-token",
                store=reopened,
                api=api,
                allow_network=True,
            )
        assert not any(method == "DELETE" for method, _ in events)
        with pytest.raises(StateError):
            acquire(
                MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
                session_id="fictional-session",
                credential="fictional-token",
                store=reopened,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
            )
        assert not any(method == "DELETE" for method, _ in events)
    finally:
        monkeypatch.setattr(os, "fsync", real_fsync)
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize("operation", ["cleanup", "acquire"])
def test_delete_pending_marker_blocks_remote_mutation(tmp_path, monkeypatch, operation):
    store = ProfileStore(tmp_path / "profile")
    events = []
    server, thread = _server(events)
    api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
    config = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")
    key = store.session_key("fictional-session")
    try:
        handle = acquire(
            config,
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
        # Simulate abrupt controller exit; graceful context exit now cleans up.
        handle._active = False
        handle._stack.close()
        events.clear()
        record = store.read_record(key)
        real_fsync = os.fsync
        fired = False

        def fail_after_marker_replace(fd):
            nonlocal fired
            if (
                not fired
                and os.fstat(fd).st_ino == os.fstat(store._records_fd).st_ino
                and store.read_record(key).get("phase") == "delete_pending"
            ):
                fired = True
                raise OSError("injected marker directory fsync failure")
            return real_fsync(fd)

        monkeypatch.setattr(os, "fsync", fail_after_marker_replace)
        with pytest.raises(StateError):
            store.write_record(key, {**record, "phase": "delete_pending"})
        monkeypatch.setattr(os, "fsync", real_fsync)
        reopened = ProfileStore(tmp_path / "profile")
        assert reopened.read_record(key)["phase"] == "delete_pending"
        if operation == "cleanup":
            with pytest.raises(StateError):
                cleanup(
                    session_id="fictional-session",
                    credential="fictional-token",
                    store=reopened,
                    api=api,
                    allow_network=True,
                )
        else:
            with pytest.raises(StateError):
                acquire(
                    config,
                    session_id="fictional-session",
                    credential="fictional-token",
                    store=reopened,
                    api=api,
                    allow_network=True,
                    allow_paid_operations=True,
                )
        assert not events
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
