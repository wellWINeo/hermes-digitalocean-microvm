import json
from pathlib import Path

import pytest
from test_lifecycle_acquire import _server

from hermes_digitalocean_microvm.api import _MicroVMAPI
from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import acquire
from hermes_digitalocean_microvm.state import ProfileStore

OPTIONS = json.loads(Path("tests/fixtures/options-document-derived.json").read_text())


class API:
    def __init__(self, states):
        self.states = iter(states)
        self.get_ids = []

    def options(self, *, _budget):
        return OPTIONS

    def create(self, payload, *, _budget):
        self.record = payload
        return {"microvm": self.vm("creating")}

    def get(self, resource_id, *, _budget):
        self.get_ids.append(resource_id)
        return {"microvm": self.vm(next(self.states, "creating"))}

    def vm(self, state):
        return {
            "id": "vm-test-1",
            "name": self.record["name"],
            "region": self.record["region"],
            "tags": self.record["tags"],
            "size": self.record["size"],
            "source": self.record["source"],
            "state": state,
        }


def test_acquire_polls_creating_to_running_using_documented_state(tmp_path):
    api = API(["creating", "running"])
    now = [0.0]
    sleeps = []

    def sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    handle = acquire(
        MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
        session_id="fictional-session",
        credential="fictional-token",
        store=ProfileStore(tmp_path / "profile"),
        api=api,
        allow_network=True,
        allow_paid_operations=True,
        _clock=lambda: now[0],
        _sleep=sleep,
    )
    assert handle.microvm["state"] == "running"
    handle._active = False
    handle._stack.close()  # Simulate abrupt worker exit.
    assert api.get_ids == ["vm-test-1", "vm-test-1"]
    assert sleeps == [0.25]


def test_loopback_acquire_polls_creating_to_running(tmp_path):
    events, posts = [], []
    store = ProfileStore(tmp_path / "profile")
    server, thread = _server(store, events, posts, ["creating", "running"])
    try:
        handle = acquire(
            MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=_MicroVMAPI.for_loopback_tests(
                "fictional-token", server.server_address
            ),
            allow_network=True,
            allow_paid_operations=True,
            _sleep=lambda _delay: None,
        )
        assert handle.microvm["state"] == "running"
        handle._active = False
        handle._stack.close()  # Simulate abrupt worker exit.
        assert [kind for kind, _ in events] == ["GET", "POST", "GET", "GET"]
        assert len(posts) == 1
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_acquire_polling_stops_at_injected_lifecycle_deadline(tmp_path, monkeypatch):
    api = API(["creating"] * 3)
    now = [179.0]
    sleeps = []
    store = ProfileStore(tmp_path / "profile")
    original_budget = acquire.__globals__["_OperationBudget"]
    budgets = []

    def bounded_budget(deadline):
        budget = original_budget(min(deadline, 180.0))
        budgets.append(budget)
        return budget

    monkeypatch.setattr(
        "hermes_digitalocean_microvm.lifecycle._OperationBudget", bounded_budget
    )

    def sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    with pytest.raises(RuntimeError, match="lifecycle deadline"):
        acquire(
            MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
            _clock=lambda: now[0],
            _sleep=sleep,
        )
    assert sleeps == [0.25, 0.5, 0.25]
    assert now[0] == 180.0
    assert api.get_ids == ["vm-test-1"] * 3
    assert len(budgets) == 1
    binding = store.binding_record("fictional-session", "fictional-token")
    assert store.read_record(binding["session_key"])["id"] == "vm-test-1"
    assert store.read_record(binding["session_key"])["phase"] == "delete_pending"


def test_acquire_polling_stops_at_attempt_limit(tmp_path):
    api = API(["creating"])
    store = ProfileStore(tmp_path / "profile")
    with pytest.raises(RuntimeError, match="attempt limit"):
        acquire(
            MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
            _clock=lambda: 0.0,
            _sleep=lambda _delay: None,
        )
    assert api.get_ids == ["vm-test-1"] * 100
    binding = store.binding_record("fictional-session", "fictional-token")
    record = store.read_record(binding["session_key"])
    assert record["id"] == "vm-test-1"
    assert record["phase"] == "delete_pending"


def test_acquire_fails_on_identity_contradiction_while_polling(tmp_path):
    api = API(["creating"])
    original = api.get

    def wrong_identity(resource_id, *, _budget):
        result = original(resource_id, _budget=_budget)
        result["microvm"]["region"] = "wrong-region"
        return result

    api.get = wrong_identity
    with pytest.raises(RuntimeError, match="identity mismatch"):
        acquire(
            MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1"),
            session_id="fictional-session",
            credential="fictional-token",
            store=ProfileStore(tmp_path / "profile"),
            api=api,
            allow_network=True,
            allow_paid_operations=True,
            _clock=lambda: 0.0,
            _sleep=lambda _delay: None,
        )
