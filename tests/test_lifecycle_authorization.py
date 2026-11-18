import json
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import acquire
from hermes_digitalocean_microvm.state import ProfileStore

OPTIONS = json.loads(Path("tests/fixtures/options-document-derived.json").read_text())
CONFIG = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")


class NoNetworkAPI:
    calls = 0

    def options(self, *, _budget):
        self.calls += 1
        return OPTIONS


def test_authorization_defaults_deny_before_api_or_state(tmp_path):
    api = NoNetworkAPI()
    store = ProfileStore(tmp_path / "profile")
    for gates in ({}, {"allow_network": True}, {"allow_paid_operations": True}):
        with pytest.raises(PermissionError):
            acquire(
                CONFIG,
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                **gates,
            )
    assert api.calls == 0
    assert not list((store.root / "records").glob("*.json"))


@pytest.mark.parametrize("credential", [None, ""])
def test_missing_credentials_fail_before_api_or_state(tmp_path, credential):
    api = NoNetworkAPI()
    store = ProfileStore(tmp_path / "profile")
    with pytest.raises(ValueError, match="credential required"):
        acquire(
            CONFIG,
            session_id="fictional-session",
            credential=credential,
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
    assert api.calls == 0
    assert not list((store.root / "records").glob("*.json"))


def test_lifecycle_poll_attempts_are_bounded_even_if_clock_stalls(tmp_path):
    class API(NoNetworkAPI):
        def create(self, payload, *, _budget):
            self.record = payload
            return {
                "microvm": {
                    "id": "vm-test-1",
                    "name": payload["name"],
                    "region": "mkc1",
                    "tags": payload["tags"],
                    "size": payload["size"],
                    "source": payload["source"],
                    "state": "creating",
                }
            }

        def get(self, resource_id, *, _budget):
            self.calls += 1
            return {
                "microvm": {
                    "id": resource_id,
                    "name": self.record["name"],
                    "region": "mkc1",
                    "tags": self.record["tags"],
                    "size": self.record["size"],
                    "source": self.record["source"],
                    "state": "creating",
                }
            }

    api = API()
    with pytest.raises(RuntimeError, match="attempt limit"):
        acquire(
            CONFIG,
            session_id="fictional-session",
            credential="fictional-token",
            store=ProfileStore(tmp_path / "profile"),
            api=api,
            allow_network=True,
            allow_paid_operations=True,
            _clock=lambda: 0.0,
            _sleep=lambda _delay: None,
        )
    assert api.calls == 101  # one options request plus exactly 100 GET polls
