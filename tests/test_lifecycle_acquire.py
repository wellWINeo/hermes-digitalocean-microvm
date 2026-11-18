import json
import multiprocessing
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.api import _MicroVMAPI
from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import _config_hash, acquire, cleanup
from hermes_digitalocean_microvm.state import ProfileStore, StateError

OPTIONS = json.loads(Path("tests/fixtures/options-document-derived.json").read_text())


def _server(store, events, posts, states=None, create_response="success"):
    vm = {
        "id": "vm-test-1",
        "name": "",
        "region": "",
        "tags": [],
        "size": {},
        "source": {},
        "state": "running",
    }

    state_sequence = iter(states or ["running"])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            current = store.read_record(store.session_key("fictional-session"))
            observed = (
                dict(
                    vm,
                    name=current["name"],
                    region=current["region"],
                    tags=[current["profile_tag"], current["intent_tag"]],
                    size={"cpu": 1, "memory": 2048},
                    source={"oci_ref": "docker.io/library/python:3.13-slim"},
                )
                if current
                else vm
            )
            if not self.path.endswith("options"):
                observed["state"] = next(state_sequence, "running")
            body = OPTIONS if self.path.endswith("options") else {"microvm": observed}
            events.append(("GET", self.path))
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            current = store.read_record(store.session_key("fictional-session"))
            assert current and current["phase"] == "intent"
            posts.append(body)
            events.append(("POST", body))
            if create_response == "lost":
                self.connection.shutdown(2)
                self.connection.close()
                return
            if create_response == "malformed":
                status, data = 201, b"not-json"
            elif create_response == "malformed-envelope":
                status, data = 201, b'{"microvm":{"id":"vm-known"}}'
            elif isinstance(create_response, int):
                status, data = create_response, b'{"id":"vm-known"}'
            else:
                data = json.dumps(
                    {
                        "microvm": dict(
                            vm,
                            name=body["name"],
                            region=body["region"],
                            tags=body["tags"],
                            size=body["size"],
                            source=body["source"],
                        )
                    }
                ).encode()
                status = 201
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_loopback_acquire_orders_durable_intent_before_single_create(tmp_path):
    events, posts = [], []
    store = ProfileStore(tmp_path / "profile")
    server, thread = _server(store, events, posts)
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        handle = acquire(
            MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
        assert handle.resource_id == "vm-test-1"
        # Simulate abrupt worker exit; graceful context exit cleans up.
        handle._active = False
        handle._stack.close()
        assert [event[0] for event in events] == ["GET", "POST", "GET"]
        assert len(posts) == 1
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize("response", [None, "malformed", 429, 503])
def test_ambiguous_create_is_uncertain_retained_and_not_replayed(tmp_path, response):
    class BrokenCreate:
        def __init__(self):
            self.calls = 0

        def options(self, *, _budget):
            return OPTIONS

        def create(self, payload, *, _budget):
            self.calls += 1
            if isinstance(response, int):
                raise ConnectionError("provider response unavailable")
            if response is None:
                raise ConnectionError("lost response")
            return {"microvm": {"id": "vm-known"}}

    store = ProfileStore(tmp_path / "profile")
    api = BrokenCreate()
    args = {
        "config": MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
        "session_id": "fictional-session",
        "credential": "fictional-token",
        "store": store,
        "api": api,
        "allow_network": True,
        "allow_paid_operations": True,
    }
    with pytest.raises(RuntimeError, match="uncertain") as caught:
        acquire(**args)
    key = store.session_key("fictional-session")
    assert store.read_record(key)["phase"] == "uncertain"
    if response == "malformed":
        assert caught.value.resource_id == "vm-known"
    with pytest.raises(StateError, match="existing session"):
        acquire(**args)
    assert api.calls == 1


@pytest.mark.parametrize(
    "response", ["lost", "malformed", "malformed-envelope", 429, 500, 502, 503, 504]
)
def test_loopback_ambiguous_create_response_is_retained_and_never_replayed(
    tmp_path, response
):
    store = ProfileStore(tmp_path / "profile")
    events, posts = [], []
    server, thread = _server(store, events, posts, create_response=response)
    args = {
        "config": MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
        "session_id": "fictional-session",
        "credential": "fictional-token",
        "store": store,
        "api": _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address),
        "allow_network": True,
        "allow_paid_operations": True,
    }
    try:
        with pytest.raises(RuntimeError, match="uncertain") as caught:
            acquire(**args)
        if response == "malformed-envelope":
            assert caught.value.resource_id == "vm-known"
        key = store.session_key("fictional-session")
        assert store.read_record(key)["phase"] == "uncertain"
        with pytest.raises(StateError, match="existing session"):
            acquire(**args)
        assert len(posts) == 1
        assert [method for method, _ in events].count("POST") == 1
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def _crash_acquire(root, address, crash_point):
    store = ProfileStore(root)
    if crash_point == "before_send":
        reserve = store.reserve

        def reserve_then_exit(*args, **kwargs):
            reserve(*args, **kwargs)
            os._exit(71)

        store.reserve = reserve_then_exit
    elif crash_point == "before_receipt":
        write_record = store.write_record

        def write_record_then_exit(key, record):
            if record.get("phase") == "owned":
                os._exit(72)
            write_record(key, record)

        store.write_record = write_record_then_exit
    try:
        acquire(
            MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=_MicroVMAPI.for_loopback_tests("fictional-token", address),
            allow_network=True,
            allow_paid_operations=True,
        )
    except RuntimeError:
        os._exit(73)
    os._exit(74)


@pytest.mark.parametrize(
    ("crash_point", "expected_posts"),
    [("before_send", 0), ("after_send", 1), ("before_receipt", 1)],
)
def test_controller_exit_retains_intent_and_never_replays_create(
    tmp_path, crash_point, expected_posts
):
    store = ProfileStore(tmp_path / "profile")
    events, posts = [], []
    server, thread = _server(
        store,
        events,
        posts,
        create_response="lost" if crash_point == "after_send" else "success",
    )
    context = multiprocessing.get_context("fork")
    process = context.Process(
        target=_crash_acquire,
        args=(str(tmp_path / "profile"), server.server_address, crash_point),
    )
    try:
        process.start()
        process.join(10)
        if process.is_alive():
            process.kill()
            process.join()
        assert process.exitcode in {71, 72, 73}
        key = store.session_key("fictional-session")
        assert store.read_record(key)["phase"] in {"intent", "uncertain"}
        with pytest.raises(StateError, match="existing session"):
            acquire(
                MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=_MicroVMAPI.for_loopback_tests(
                    "fictional-token", server.server_address
                ),
                allow_network=True,
                allow_paid_operations=True,
            )
        assert len(posts) == expected_posts
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def _capacity_race_worker(root, session, options, barrier, release, events):
    store = ProfileStore(root)
    reserve = store.reserve

    def synchronized_reserve(*args, **kwargs):
        barrier.wait(timeout=8)
        result = reserve(*args, **kwargs)
        events.put(("reserved", session))
        return result

    store.reserve = synchronized_reserve

    class InjectedAPI:
        def options(self, *, _budget):
            return options

        def create(self, payload, *, _budget):
            events.put(("create", session))
            if not release.wait(8):
                raise RuntimeError("test parent did not release create")
            return {
                "microvm": {
                    "id": f"vm-{session}",
                    "name": payload["name"],
                    "region": payload["region"],
                    "tags": payload["tags"],
                    "size": payload["size"],
                    "source": payload["source"],
                    "state": "running",
                }
            }

        def get(self, resource_id, *, _budget):
            key = store.session_key(session)
            record = store.read_record(key)
            return {
                "microvm": {
                    "id": resource_id,
                    "name": record["name"],
                    "region": record["region"],
                    "tags": [record["profile_tag"], record["intent_tag"]],
                    "size": {"cpu": record["cpu"], "memory": record["memory_mib"]},
                    "source": {"oci_ref": record["image"]},
                    "state": "running",
                }
            }

    try:
        handle = acquire(
            MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1", capacity=2),
            session_id=session,
            credential="fictional-token",
            store=store,
            api=InjectedAPI(),
            allow_network=True,
            allow_paid_operations=True,
        )
        # Simulate abandonment: release only the local lock, preserving ownership.
        handle._active = False
        handle._stack.close()
        events.put(("outcome", session, "acquired"))
    except (ValueError, StateError) as exc:
        if "capacity" in str(exc).lower():
            events.put(("outcome", session, "rejected"))
        else:
            events.put(("error", session, type(exc).__name__, str(exc)))
    except Exception as exc:  # noqa: BLE001 — worker boundary must report any fixture failure to parent.
        events.put(("error", session, type(exc).__name__, str(exc)))


def test_two_workers_respect_minimum_account_capacity_atomically(tmp_path):
    options = json.loads(json.dumps(OPTIONS))
    options["account_limits"]["max_total_count"] = 1
    root = str(tmp_path / "profile")
    ProfileStore(root)
    ctx = multiprocessing.get_context("spawn")
    barrier, release, events = ctx.Barrier(2), ctx.Event(), ctx.Queue()
    workers = [
        ctx.Process(
            target=_capacity_race_worker,
            args=(root, f"fictional-session-{i}", options, barrier, release, events),
        )
        for i in range(2)
    ]
    try:
        for worker in workers:
            worker.start()
        decisions = []
        while sum(item[0] in {"reserved", "outcome"} for item in decisions) < 2:
            item = events.get(timeout=8)
            decisions.append(item)
            if item[0] == "error":
                pytest.fail(f"worker fixture error: {item!r}")
        release.set()
        observed = list(decisions)
        creates = sum(item[0] == "create" for item in decisions)
        outcomes = [item[2] for item in decisions if item[0] == "outcome"]
        while len(outcomes) < 2:
            item = events.get(timeout=8)
            observed.append(item)
            if item[0] == "create":
                creates += 1
            elif item[0] == "outcome":
                outcomes.append(item[2])
            elif item[0] == "error":
                pytest.fail(f"worker fixture error: {item!r}")
        assert creates == 1
        assert sorted(outcomes) == ["acquired", "rejected"]
        records = list((Path(root) / "records").glob("*.json"))
        assert len(records) == 1
        assert json.loads(records[0].read_text())["phase"] == "owned"
    finally:
        release.set()
        for worker in workers:
            worker.join(8)
            if worker.is_alive():
                worker.terminate()
                worker.join(5)
        assert [worker.exitcode for worker in workers] == [0, 0]


def test_account_limit_rejects_before_loopback_create(tmp_path, monkeypatch):
    options = json.loads(json.dumps(OPTIONS))
    options["account_limits"]["max_total_count"] = 1
    monkeypatch.setitem(globals(), "OPTIONS", options)
    store = ProfileStore(tmp_path / "profile")
    seed_config = MicroVMConfig(
        "docker.io/library/python:3.13-slim", "mkc1", capacity=2
    )
    seed_record = {
        **store.binding_record("fictional-existing-session", "fictional-token"),
        **store.new_intent(),
        "schema_version": 1,
        "phase": "intent",
        "config_hash": _config_hash(seed_config),
        "region": seed_config.region,
        "image": seed_config.image,
        "cpu": seed_config.cpu,
        "memory_mib": seed_config.memory_mib,
    }
    with store.session_lock("fictional-existing-session"):
        store.reserve("fictional-existing-session", seed_record, 2)

    events, posts = [], []
    server, thread = _server(store, events, posts)
    handle = None
    error = None
    try:
        try:
            handle = acquire(
                MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1", capacity=2),
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=_MicroVMAPI.for_loopback_tests(
                    "fictional-token", server.server_address
                ),
                allow_network=True,
                allow_paid_operations=True,
            )
        except (RuntimeError, StateError, ValueError) as exc:
            error = exc
        assert posts == [], "account capacity must reject before HTTP POST"
        assert error is not None, "account capacity must reject acquisition"
        assert "capacity" in str(error).lower()
        assert store.read_record(store.session_key("fictional-session")) is None
    finally:
        if handle is not None:
            handle._active = False
            handle._stack.close()
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize(
    ("case", "expected_rejection"),
    [
        ({"insights_enablement": {"metrics": True}}, True),
        ({"insights_enablement": {"logs": True}}, True),
        ({"insights_enablement": {"traces": True}}, True),
        ({"egress_policy": {"default_action": "allow"}}, True),
        ({"egress_policy": {"rules": [{"domain": "unexpected.example"}]}}, True),
        (
            {
                "egress_policy": {
                    "credentials": [
                        {
                            "host": "api.example.com",
                            "path_prefix": "/v1",
                            "scheme": "bearer",
                        }
                    ]
                }
            },
            True,
        ),
        ({}, False),
        ({"complete": True}, False),
        (
            {
                "complete": True,
                "egress_policy": {
                    "default_action": "deny",
                    "rules": [{"domain": "api.example.com"}],
                },
            },
            False,
        ),
    ],
    ids=[
        "metrics",
        "logs",
        "traces",
        "allow-egress",
        "extra-domain",
        "egress-credential",
        "unexposed-fields",
        "complete-policy",
        "complete-allowlisted-egress",
    ],
)
def test_fresh_acquire_rejects_get_security_policy_contradictions(
    tmp_path, case, expected_rejection, request
):
    events, posts = [], []
    store = ProfileStore(tmp_path / "profile")
    vm = {"id": "vm-policy-1", "state": "running"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append(("GET", self.path))
            if self.path.endswith("/options"):
                status, body = 200, OPTIONS
            elif events and any(method == "DELETE" for method, _ in events):
                status, body = 404, {}
            else:
                payload = posts[0]
                observed = {
                    **vm,
                    "name": payload["name"],
                    "tags": payload["tags"],
                    "region": payload["region"],
                    "size": payload["size"],
                    "source": payload["source"],
                }
                if case.get("complete"):
                    observed.update(
                        egress_policy=payload["egress_policy"],
                        insights_enablement=payload["insights_enablement"],
                    )
                elif case:
                    observed.update(
                        egress_policy={**payload["egress_policy"]},
                        insights_enablement={**payload["insights_enablement"]},
                    )
                    for key, value in case.items():
                        if key == "egress_policy" or key == "insights_enablement":
                            observed[key].update(value)
                status, body = 200, {"microvm": observed}
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            posts.append(payload)
            events.append(("POST", self.path))
            data = json.dumps({"microvm": {**vm, **payload}}).encode()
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
    api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
    handle = None
    error = None
    try:
        try:
            handle = acquire(
                MicroVMConfig(
                    "docker.io/library/python:3.13-slim",
                    "mkc1",
                    egress=("api.example.com",)
                    if request.node.callspec.id
                    in {
                        "egress-credential",
                        "complete-allowlisted-egress",
                    }
                    else (),
                ),
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
            )
        except (RuntimeError, StateError, ValueError) as exc:
            error = exc
        assert len(posts) == 1
        assert posts[0]["name"]
        assert [method for method, _ in events[:3]] == ["GET", "POST", "GET"]
        if expected_rejection:
            assert handle is None, (
                "contradictory GET security policy must not return a handle"
            )
            assert error is not None
            assert type(error) in {RuntimeError, StateError, ValueError}
            assert "fictional-token" not in str(error)
            assert [method for method, _ in events].count("DELETE") == 1
            assert events[-1][0] == "GET"
            record = store.read_record(store.session_key("fictional-session"))
            assert record["phase"] == "deleted"
            assert record["id"] == "vm-policy-1"
        else:
            assert error is None
            assert handle is not None
            handle.cleanup()
            assert [method for method, _ in events].count("DELETE") == 1
            assert (
                store.read_record(store.session_key("fictional-session"))["phase"]
                == "deleted"
            )
    finally:
        if handle is not None and handle._active:
            handle._active = False
            handle._stack.close()
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize(
    ("scenario", "initial_state", "expected_creates"),
    [("paused", "paused", 0), ("resuming", "resuming", 0), ("creating", "creating", 1)],
    ids=["owned-paused-control", "owned-resuming", "newly-created"],
)
def test_get_policy_contradiction_rejected_during_transition(
    tmp_path, scenario, initial_state, expected_creates
):
    config = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")
    store = ProfileStore(tmp_path / "profile")
    session_id = "fictional-session"
    credential = "fictional-token"
    if scenario != "creating":
        intent = store.new_intent()
        record = {
            **store.binding_record(session_id, credential),
            **intent,
            "schema_version": 1,
            "phase": "owned",
            "config_hash": _config_hash(config),
            "region": config.region,
            "image": config.image,
            "cpu": config.cpu,
            "memory_mib": config.memory_mib,
            "id": "vm-test-1",
        }
        with store.session_lock(session_id):
            store.reserve(session_id, record, config.capacity)

    events, posts = [], []
    cleanup_check = {"enabled": False}
    cleanup_policy_observations = []

    class Handler(BaseHTTPRequestHandler):
        def _respond(self, status, body):
            data = b"" if status == 204 else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def do_GET(self):
            events.append(("GET", self.path))
            if self.path.endswith("/options"):
                self._respond(200, OPTIONS)
                return
            if any(method == "DELETE" for method, _ in events):
                self._respond(404, {})
                return
            if scenario == "creating" and not posts:
                pytest.fail("resource GET occurred before POST create")
            resource_gets = sum(
                method == "GET" and not path.endswith("/options")
                for method, path in events
            )
            expose_bad_policy = resource_gets == 1 or cleanup_check["enabled"]
            receipt = posts[0] if posts else record
            observed = {
                "id": "vm-test-1",
                "name": receipt["name"],
                "region": receipt["region"],
                "tags": receipt["tags"]
                if posts
                else [receipt["profile_tag"], receipt["intent_tag"]],
                "size": receipt["size"]
                if posts
                else {"cpu": receipt["cpu"], "memory": receipt["memory_mib"]},
                "source": receipt["source"] if posts else {"oci_ref": receipt["image"]},
                "state": initial_state,
            }
            if expose_bad_policy:
                observed["insights_enablement"] = {
                    "metrics": True,
                    "logs": False,
                    "traces": False,
                }
                observed["egress_policy"] = {
                    "default_action": "deny",
                    "rules": [],
                }
            else:
                observed["state"] = "running"
            cleanup_policy_observations.append(
                bool("insights_enablement" in observed and "egress_policy" in observed)
            )
            self._respond(200, {"microvm": observed})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length)) if length else {}
            events.append(("POST", self.path))
            if self.path.endswith("/resume"):
                self._respond(204, {})
                return
            posts.append(payload)
            self._respond(
                201,
                {
                    "microvm": {
                        "id": "vm-test-1",
                        "name": payload["name"],
                        "region": payload["region"],
                        "tags": payload["tags"],
                        "size": payload["size"],
                        "source": payload["source"],
                        "state": "creating",
                    }
                },
            )

        def do_DELETE(self):
            events.append(("DELETE", self.path))
            cleanup_check["enabled"] = True
            self._respond(204, {})

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    handle = None
    error = None
    api = _MicroVMAPI.for_loopback_tests(credential, server.server_address)
    try:
        try:
            handle = acquire(
                config,
                session_id=session_id,
                credential=credential,
                store=store,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
                _sleep=lambda _: None,
            )
        except (RuntimeError, StateError, ValueError) as exc:
            error = exc
        assert (
            sum(
                method == "POST" and path.endswith("/resume") for method, path in events
            )
            == 0
        )
        assert len(posts) == expected_creates
        assert handle is None, "contradictory transition GET policy returned a handle"
        assert error is not None, "contradictory transition GET policy was accepted"
        assert "policy" in str(error).lower() or "insight" in str(error).lower()
        key = store.session_key(session_id)
        if scenario == "creating":
            delete_events = [
                (method, path) for method, path in events if method == "DELETE"
            ]
            assert delete_events == [("DELETE", "/v2/microvms/vm-test-1")]
            assert events[-1] == ("GET", "/v2/microvms/vm-test-1")
            assert store.read_record(key)["phase"] == "deleted"
        else:
            assert not any(method == "DELETE" for method, _ in events)
            assert store.read_record(key)["phase"] == "owned"
            cleanup_check["enabled"] = True
            cleanup(
                session_id=session_id,
                credential=credential,
                store=store,
                api=api,
                allow_network=True,
            )
            delete_events = [
                (method, path) for method, path in events if method == "DELETE"
            ]
            assert delete_events == [("DELETE", "/v2/microvms/vm-test-1")]
            assert cleanup_policy_observations[-1] is True
            assert events[-1] == ("GET", "/v2/microvms/vm-test-1")
            assert store.read_record(key)["phase"] == "deleted"
    finally:
        if handle is not None:
            handle._active = False
            handle._stack.close()
        server.shutdown()
        thread.join()
        server.server_close()


def test_intent_fsync_failure_sends_no_create(tmp_path, monkeypatch):
    posts = []
    store = ProfileStore(tmp_path / "profile")
    server, thread = _server(store, [], posts)
    real_fsync = os.fsync

    def fail_intent_directory(fd):
        if os.fstat(fd).st_ino == os.fstat(store._uncertain_fd).st_ino:
            raise OSError("injected")
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_intent_directory)
    try:
        with pytest.raises(StateError):
            acquire(
                MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=_MicroVMAPI.for_loopback_tests(
                    "fictional-token", server.server_address
                ),
                allow_network=True,
                allow_paid_operations=True,
            )
        assert posts == []
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
