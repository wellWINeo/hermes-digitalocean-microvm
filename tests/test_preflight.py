import json
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.preflight import (
    create_after_preflight,
)


@pytest.fixture
def options():
    return json.loads(
        (Path(__file__).parent / "fixtures/options-document-derived.json").read_text()
    )


def test_options_pass_and_create_callable_called_only_after_gates(options):
    config = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")
    created = []
    assert (
        create_after_preflight(
            config, lambda: options, lambda: created.append(True) or "ok"
        )
        == "ok"
    )
    assert created == [True]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda o: o["features"].pop(1),
        lambda o: o["features"].append(dict(o["features"][0])),
        lambda o: o["features"][0].update(enabled=1),
        lambda o: o["sizes"][0].update(available=False),
        lambda o: o["sizes"][0].update(cpu=True),
        lambda o: o["sizes"][0].update(memory="2048"),
        lambda o: o["sizes"][0].update(disk=True),
        lambda o: o["sizes"][0].update(regions=[1]),
        lambda o: o["features"].append({"name": "exec_pty"}),
        lambda o: o["features"].append({"name": "exec_pty", "enabled": False}),
        lambda o: o.update(features=None),
        lambda o: o.update(account_limits={"max_total_count": 1}),
        lambda o: o["sizes"][0].update(regions=[]),
        lambda o: o["account_limits"].update(max_idle_timeout_seconds=10),
        lambda o: o["account_limits"].update(max_memory_bytes=1),
    ],
)
def test_every_invalid_preflight_gate_sends_zero_create(options, mutation):
    config = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")
    mutation(options)
    calls = []
    with pytest.raises((TypeError, ValueError)):
        create_after_preflight(config, lambda: options, lambda: calls.append("POST"))
    assert calls == []


def test_capacity_gate_sends_zero_create(options):
    config = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1", capacity=1)
    calls = []
    with pytest.raises(ValueError):
        create_after_preflight(
            config, lambda: options, lambda: calls.append("POST"), active_count=1
        )
    assert calls == []
