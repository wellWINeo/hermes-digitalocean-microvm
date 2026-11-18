import hashlib
import json

import pytest

from hermes_digitalocean_microvm.config import MicroVMConfig
from hermes_digitalocean_microvm.lifecycle import acquire, cleanup
from hermes_digitalocean_microvm.state import ProfileStore, StateError

CONFIG = MicroVMConfig("docker.io/library/python:3.13-slim", "mkc1")


def _record(
    store, session="fictional-session", credential="fictional-token", phase="owned"
):
    binding = store.binding_record(session, credential)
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
        "id": "vm-owned-1",
    }
    store.reserve(session, record, CONFIG.capacity)
    return record


def _vm(record, *, resource_id="vm-owned-1", state="running"):
    return {
        "id": resource_id,
        "name": record["name"],
        "region": record["region"],
        "tags": [record["profile_tag"], record["intent_tag"]],
        "size": {"cpu": record["cpu"], "memory": record["memory_mib"]},
        "source": {"oci_ref": record["image"]},
        "state": state,
    }


class AuthorityAPI:
    def __init__(self, vm):
        self.vm = vm
        self.calls = []

    def get(self, resource_id, *, _budget):
        self.calls.append(("GET", resource_id))
        return {"microvm": self.vm}

    def delete(self, resource_id, *, _budget):
        self.calls.append(("DELETE", resource_id))

    def resume(self, resource_id, *, _budget):
        self.calls.append(("RESUME", resource_id))

    def list(self, *args, **kwargs):
        self.calls.append(("LIST",))
        return {"microvms": [self.vm]}

    def options(self, **kwargs):
        pytest.fail("existing intent must not fall through to create")


@pytest.mark.parametrize("operation", ["cleanup", "resume"])
def test_foreign_id_with_copied_name_and_tags_is_quarantined_before_mutation(
    tmp_path, operation
):
    store = ProfileStore(tmp_path / "profile")
    record = _record(store)
    api = AuthorityAPI(
        _vm(
            record,
            resource_id="vm-foreign",
            state="paused" if operation == "resume" else "running",
        )
    )
    if operation == "cleanup":
        with pytest.raises((RuntimeError, StateError), match="identity conflict"):
            cleanup(
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
            )
    else:
        with pytest.raises(StateError, match="identity conflict"):
            acquire(
                CONFIG,
                session_id="fictional-session",
                credential="fictional-token",
                store=store,
                api=api,
                allow_network=True,
                allow_paid_operations=True,
            )
    assert api.calls == [("GET", "vm-owned-1")]
    assert store.read_record(record["session_key"])["phase"] == "conflict"


def test_cross_session_cleanup_cannot_mutate_existing_session_resource(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    record = _record(store)
    api = AuthorityAPI(_vm(record))
    with pytest.raises(StateError):
        cleanup(
            session_id="other-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
        )
    assert api.calls == []


def test_cross_credential_acquire_cannot_resume_existing_session_resource(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    record = _record(store)
    api = AuthorityAPI(_vm(record, state="paused"))
    with pytest.raises(StateError):
        acquire(
            CONFIG,
            session_id="fictional-session",
            credential="other-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
    assert api.calls == []


def test_cross_profile_call_has_no_mutation_authority(tmp_path):
    owner = ProfileStore(tmp_path / "owner")
    record = _record(owner)
    other = ProfileStore(tmp_path / "other")
    api = AuthorityAPI(_vm(record))
    with pytest.raises(StateError):
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=other,
            api=api,
            allow_network=True,
        )
    assert api.calls == []


def test_create_receipt_identity_mismatch_is_uncertain_and_never_deleted(tmp_path):
    from pathlib import Path

    OPTIONS = json.loads(
        Path("tests/fixtures/options-document-derived.json").read_text()
    )

    class Mismatch(AuthorityAPI):
        def options(self, *, _budget):
            return OPTIONS

        def create(self, payload, *, _budget):
            intent_record = store.read_record(store.session_key("new-session"))
            receipt = _vm(intent_record)
            receipt["name"] = "foreign-name"
            return {"microvm": receipt}

    store = ProfileStore(tmp_path / "profile")
    api = Mismatch({})
    with pytest.raises(RuntimeError, match="uncertain"):
        acquire(
            CONFIG,
            session_id="new-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
            allow_paid_operations=True,
        )
    key = store.session_key("new-session")
    assert store.read_record(key)["phase"] == "uncertain"
    assert not any(call[0] in {"DELETE", "RESUME", "LIST", "GET"} for call in api.calls)


def test_list_candidate_cannot_authorize_delete_or_resume(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    record = _record(store, phase="uncertain")
    candidate = _vm(record, resource_id="vm-candidate", state="paused")
    api = AuthorityAPI(candidate)
    with pytest.raises(StateError):
        cleanup(
            session_id="fictional-session",
            credential="fictional-token",
            store=store,
            api=api,
            allow_network=True,
        )
    with pytest.raises(StateError):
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
