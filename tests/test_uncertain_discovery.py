import pytest

from hermes_digitalocean_microvm.lifecycle import reconcile_uncertain
from hermes_digitalocean_microvm.state import ProfileStore, StateError


class API:
    def __init__(self, pages, complete=True):
        self.pages, self.complete = pages, complete
        self.calls = []

    def list_all(self, **filters):
        self.calls.append(filters)
        return self.pages, self.complete


def setup(tmp_path):
    store = ProfileStore(tmp_path / "profile")
    binding = store.binding_record("fictional-session", "fictional-token")
    intent = store.new_intent()
    record = {
        **binding,
        **intent,
        "schema_version": 1,
        "phase": "uncertain",
        "region": "mkc1",
        "image": "docker.io/library/python:3.13-slim",
        "cpu": 1,
        "memory_mib": 2048,
    }
    store.reserve("fictional-session", record, 1)
    return store, intent


def vm(intent, *, name=None, tags=None, resource_id="vm-one"):
    return {
        "id": resource_id,
        "name": name or intent["name"],
        "tags": tags or [intent["profile_tag"], intent["intent_tag"]],
        "region": "mkc1",
        "source": {"oci_ref": "docker.io/library/python:3.13-slim"},
        "size": {"cpu": 1, "memory": 2048},
    }


def test_uncertain_discovery_zero_one_multiple_and_substring_candidates(tmp_path):
    store, intent = setup(tmp_path)
    cases = [
        ([], "not_found_unresolved"),
        ([vm(intent)], "candidate_unverified"),
        ([vm(intent), vm(intent, resource_id="vm-two")], "ambiguous"),
        (
            [vm(intent, name="prefix-" + intent["name"] + "-suffix")],
            "not_found_unresolved",
        ),
    ]
    for values, outcome in cases:
        api = API(values)
        result = reconcile_uncertain(
            "fictional-session", "fictional-token", store, api, allow_network=True
        )
        assert result.outcome == outcome
        assert result.complete is True
        assert {k: v for k, v in api.calls[0].items() if k != "_budget"} == {
            "region": "mkc1",
            "name": intent["name"],
            "tag_name": intent["intent_tag"],
        }
        assert (
            store.read_record(store.session_key("fictional-session"))["phase"]
            == "uncertain"
        )


def test_uncertain_discovery_forged_marker_and_incomplete_enumeration_fail_closed(
    tmp_path,
):
    store, intent = setup(tmp_path)
    forged = vm(
        intent,
        tags=[intent["profile_tag"], intent["intent_tag"]],
        resource_id="vm-forged",
    )
    forged["name"] = "near-" + intent["name"]
    result = reconcile_uncertain(
        "fictional-session", "fictional-token", store, API([forged]), allow_network=True
    )
    assert result.outcome == "not_found_unresolved"
    assert result.candidates == ()
    incomplete = reconcile_uncertain(
        "fictional-session",
        "fictional-token",
        store,
        API([vm(intent)], complete=False),
        allow_network=True,
    )
    assert incomplete.outcome == "incomplete"
    assert incomplete.candidates == ()
    assert incomplete.complete is False


def test_repeated_discovery_can_find_a_later_candidate_without_adopting(tmp_path):
    store, intent = setup(tmp_path)
    first = reconcile_uncertain(
        "fictional-session", "fictional-token", store, API([]), allow_network=True
    )
    later = reconcile_uncertain(
        "fictional-session",
        "fictional-token",
        store,
        API([vm(intent)]),
        allow_network=True,
    )
    assert first.outcome == "not_found_unresolved"
    assert later.outcome == "candidate_unverified"
    assert later.candidates[0].resource_id == "vm-one"
    assert (
        store.read_record(store.session_key("fictional-session"))["phase"]
        == "uncertain"
    )


def test_uncertain_discovery_never_mutates_or_releases_reservation(tmp_path):
    store, intent = setup(tmp_path)
    api = API([vm(intent)])
    reconcile_uncertain(
        "fictional-session", "fictional-token", store, api, allow_network=True
    )
    assert (
        store.read_record(store.session_key("fictional-session"))["phase"]
        == "uncertain"
    )
    with pytest.raises(StateError, match="reservation already exists"):
        store.reserve("fictional-session", {"phase": "intent"}, 1)
