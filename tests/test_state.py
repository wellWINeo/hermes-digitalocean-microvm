from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from hermes_digitalocean_microvm.state import ProfileStore, StateError


def test_bootstrap_is_concurrent_private_and_versioned(tmp_path: Path) -> None:
    root = tmp_path / "profile"
    with ThreadPoolExecutor(max_workers=8) as workers:
        list(workers.map(lambda _: ProfileStore(root), range(8)))
    store = ProfileStore(root)
    assert root.stat().st_mode & 0o777 == 0o700
    assert (root / "profile.json").stat().st_mode & 0o777 == 0o600
    assert store.identity["schema_version"] == 1
    assert len(store.identity["profile_id"]) == 32
    assert len(store.identity["key"]) == 64


def test_record_round_trip_and_atomic_directory_relative_write(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    record = {"schema_version": 1, "phase": "intent", "intent": "x"}
    store.write_record("a" * 64, record)
    assert store.read_record("a" * 64) == record
    assert list((tmp_path / "profile" / "records").iterdir()) == [
        tmp_path / "profile" / "records" / ("a" * 64 + ".json")
    ]
    assert (
        tmp_path / "profile" / "records" / ("a" * 64 + ".json")
    ).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "mode", "foreign-owner"])
def test_rejects_unsafe_profile_file(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "profile"
    ProfileStore(root)
    target = root / "profile.json"
    if kind == "symlink":
        target.unlink()
        target.symlink_to(root / "missing")
    elif kind == "hardlink":
        os.link(target, root / "extra")
    elif kind == "mode":
        target.chmod(0o644)
    else:
        from hermes_digitalocean_microvm import state

        original = os.geteuid
        state.os.geteuid = lambda: original() + 1
        try:
            with pytest.raises(StateError):
                ProfileStore(root)
        finally:
            state.os.geteuid = original
        return
    with pytest.raises(StateError):
        ProfileStore(root)


def test_rejects_symlink_root_and_unsafe_directory_modes(tmp_path: Path) -> None:
    actual = tmp_path / "actual"
    actual.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(actual)
    with pytest.raises(StateError):
        ProfileStore(link)
    actual.chmod(0o755)
    with pytest.raises(StateError):
        ProfileStore(actual)


def test_unknown_schema_malformed_json_size_and_count_fail_closed(
    tmp_path: Path,
) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.write_record("b" * 64, {"schema_version": 1, "phase": "intent"})
    path = store.records_path / ("b" * 64 + ".json")
    path.write_text('{"schema_version":2}', encoding="utf-8")
    with pytest.raises(StateError):
        store.read_record("b" * 64)
    path.write_text('{"schema_version":true}', encoding="utf-8")
    with pytest.raises(StateError):
        store.read_record("b" * 64)
    path.write_text("{", encoding="utf-8")
    with pytest.raises(StateError):
        store.read_record("b" * 64)
    path.write_bytes(b" " * (ProfileStore.MAX_RECORD_BYTES + 1))
    with pytest.raises(StateError):
        store.read_record("b" * 64)
    path.unlink()
    for index in range(ProfileStore.MAX_RECORDS):
        record_path = store.records_path / f"{index:064x}.json"
        record_path.write_text('{"schema_version":1}', encoding="utf-8")
        record_path.chmod(0o600)
    with pytest.raises(StateError):
        store.write_record("c" * 64, {"schema_version": 1})


def test_rejects_duplicate_json_keys_and_tmp_root(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    (store.records_path / ("d" * 64 + ".json")).write_text(
        '{"schema_version":1,"schema_version":1}', encoding="utf-8"
    )
    with pytest.raises(StateError):
        store.read_record("d" * 64)
    with pytest.raises(StateError):
        ProfileStore(Path("/tmp") / "forbidden")
