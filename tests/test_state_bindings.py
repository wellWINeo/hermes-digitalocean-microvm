from __future__ import annotations

import json
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.state import ProfileStore, StateError


def test_hmac_namespaces_bind_session_and_credential_without_persisting_inputs(
    tmp_path: Path,
) -> None:
    store = ProfileStore(tmp_path / "profile")
    session = "../Zoë/alex@example.invalid"
    credential = "fictional-controller-token-123"
    session_key = store.session_key(session)
    credential_binding = store.credential_binding(credential)
    assert len(session_key) == 64 and len(credential_binding) == 64
    record = store.binding_record(session, credential)
    store.write_record(session_key, record)
    encoded = (tmp_path / "profile" / "records" / f"{session_key}.json").read_text()
    state_text = (tmp_path / "profile" / "profile.json").read_text() + encoded
    assert session not in state_text and credential not in state_text
    assert "alex" not in state_text and "example.invalid" not in state_text
    assert store.assert_binding(record, session, credential) is None


def test_session_namespace_is_bounded_hmac_and_separates_profiles(
    tmp_path: Path,
) -> None:
    first = ProfileStore(tmp_path / "one")
    second = ProfileStore(tmp_path / "two")
    assert first.session_key("../x") != first.session_key("x")
    assert first.session_key("same") != second.session_key("same")
    assert first.credential_binding("token-a") != first.credential_binding("token-b")
    for bad in ("", "x" * 1025, "\ud800"):
        with pytest.raises(StateError):
            first.session_key(bad)


def test_binding_rejects_other_profile_session_or_credential(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "one")
    other = ProfileStore(tmp_path / "two")
    record = store.binding_record("session-a", "token-a")
    for candidate, session, credential in (
        (record, "session-b", "token-a"),
        (record, "session-a", "token-b"),
        (
            {**record, "profile_id": other.identity["profile_id"]},
            "session-a",
            "token-a",
        ),
    ):
        with pytest.raises(StateError):
            store.assert_binding(candidate, session, credential)


def test_opaque_intent_namespace_is_random_and_personal_data_free(
    tmp_path: Path,
) -> None:
    store = ProfileStore(tmp_path / "profile")
    one = store.new_intent()
    two = store.new_intent()
    assert one != two
    assert len(one["intent_nonce"]) == 32
    assert one["name"] == f"hm-{one['intent_nonce']}"
    assert one["profile_tag"] == f"hm-profile-{store.identity['profile_id']}"
    assert one["intent_tag"] == f"hm-intent-{one['intent_nonce']}"
    assert "@" not in json.dumps(one)
