import json
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.payload import create_payload

FIXTURES = Path(__file__).parent / "fixtures"


def test_create_payload_matches_document_derived_security_fixture_exactly():
    expected = json.loads((FIXTURES / "create-body-document-derived.json").read_text())
    config = MicroVMConfig(
        image="docker.io/library/python:3.13-slim",
        region="mkc1",
        egress=("api.example.com", "*.example.org", "8.8.8.8"),
    )

    actual = create_payload(
        config,
        name="hm-" + "a" * 32,
        profile_tag="hm-profile-" + "b" * 32,
        intent_tag="hm-intent-" + "a" * 32,
    )

    assert actual == expected
    assert actual["networking"] == "public"
    assert actual["ingress"] is False
    assert actual["egress_policy"] == {
        "default_action": "deny",
        "rules": [
            {"domain": "api.example.com"},
            {"domain": "*.example.org"},
            {"ip": "8.8.8.8"},
        ],
        "credentials": [],
    }
    assert actual["insights_enablement"] == {
        "metrics": False,
        "logs": False,
        "traces": False,
    }
    assert not {
        "environment",
        "vpc_uuid",
        "checkpoint_id",
        "ports",
        "identifiers",
    }.intersection(actual)


def test_fixture_classes_are_separate_and_provenance_is_embedded():
    raw = json.loads((FIXTURES / "upstream-egress-create.json").read_text())
    options = json.loads((FIXTURES / "options-document-derived.json").read_text())
    lifecycle = json.loads((FIXTURES / "lifecycle-document-derived.json").read_text())
    composed = json.loads((FIXTURES / "create-body-document-derived.json").read_text())
    provenance = (FIXTURES / "PROVENANCE.md").read_text()

    assert raw["egress_policy"]["rules"][-1] == {"ip": "203.0.113.5"}
    assert raw["egress_policy"]["credentials"][0]["secret"] == "<your-api-key>"
    assert (
        "credentials" not in composed["egress_policy"]
        or composed["egress_policy"]["credentials"] == []
    )
    assert (
        options["features"]
        and lifecycle["microvm"]["id"] == "fixture-id-not-a-live-resource"
    )
    assert "not captured API traffic" in provenance
    assert "tests do not access this external cache" in provenance
    assert all(
        f"{name}." in provenance
        for name in (
            "do-api",
            "do-egress",
            "do-lifecycle",
            "do-exec",
            "do-files",
            "do-pause",
            "do-limits",
            "do-net",
        )
    )


def test_create_payload_rejects_user_controlled_identity_values():
    config = MicroVMConfig(image="docker.io/library/python:3.13-slim", region="mkc1")
    with pytest.raises(ValueError):
        create_payload(
            config,
            name="hm-private-user",
            profile_tag="hm-profile-" + "b" * 32,
            intent_tag="hm-intent-" + "a" * 32,
        )
