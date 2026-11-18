import os

import pytest

from hermes_digitalocean_microvm.state import ProfileStore, StateError


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "profile"
    root.mkdir(mode=0o700)
    os.chmod(root, 0o700)
    return ProfileStore(root)


def record(phase="intent"):
    return {"schema_version": 1, "phase": phase}


@pytest.mark.parametrize("point", ["write", "file_fsync", "replace", "directory_fsync"])
def test_atomic_write_failure_is_recoverable_and_never_silently_succeeds(
    store, monkeypatch, point
):
    key = "a" * 64
    real_fsync, real_replace = os.fsync, os.replace

    def fail_write(*args, **kwargs):
        raise OSError("injected")

    def fail_fsync(fd):
        if point == "file_fsync" and os.fstat(fd).st_mode & 0o170000 == 0o100000:
            raise OSError("injected")
        if point == "directory_fsync" and os.fstat(fd).st_mode & 0o170000 == 0o040000:
            raise OSError("injected")
        return real_fsync(fd)

    def fail_replace(*args, **kwargs):
        if point == "replace":
            raise OSError("injected")
        return real_replace(*args, **kwargs)

    if point == "write":
        monkeypatch.setattr(os, "write", fail_write)
    if point in ("file_fsync", "directory_fsync"):
        monkeypatch.setattr(os, "fsync", fail_fsync)
    if point == "replace":
        monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(StateError, match="state write failed"):
        store.write_record(key, record())
    # No persistence error may be interpreted as permission to dispatch or release capacity.
    assert store.read_record(key) is None or store.read_record(key)["phase"] == "intent"


def test_directory_fsync_uncertainty_keeps_deleted_slot_reserved_in_process(
    store, monkeypatch
):
    key = store.session_key("fictional-session")
    store.reserve("fictional-session", record("delete_pending"), 1)
    real_fsync = os.fsync

    def fail_directory_fsync(fd):
        if os.fstat(fd).st_mode & 0o170000 == 0o040000:
            raise OSError("injected")
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_directory_fsync)
    with pytest.raises(StateError, match="state write failed"):
        store.write_record(key, record("deleted"))
    monkeypatch.setattr(os, "fsync", real_fsync)
    with pytest.raises(StateError, match="capacity"):
        store.reserve("fictional-session-two", record(), 1)


def test_reopened_store_keeps_capacity_after_directory_fsync_failure(
    store, monkeypatch
):
    session = "fictional-session"
    store.reserve(session, record("delete_pending"), 1)
    key = store.session_key(session)
    real_fsync = os.fsync

    def fail_directory_fsync(fd):
        if os.fstat(fd).st_mode & 0o170000 == 0o040000:
            raise OSError("injected")
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_directory_fsync)
    with pytest.raises(StateError):
        store.write_record(key, record("deleted"))
    monkeypatch.setattr(os, "fsync", real_fsync)
    reopened = ProfileStore(store.root)
    with pytest.raises(StateError, match="capacity"):
        reopened.reserve("fictional-session-two", record(), 1)


def test_zero_and_short_os_writes_are_handled(store, monkeypatch):
    key = "b" * 64
    real_write = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: 0)
    with pytest.raises(StateError, match="state write failed"):
        store.write_record(key, record())
    monkeypatch.setattr(os, "write", lambda fd, data: real_write(fd, data[:7]))
    store.write_record(key, record())
    assert store.read_record(key) == record()


def test_record_limit_preserves_tombstones_and_refuses_new_slot(store):
    for i in range(store.MAX_RECORDS):
        store.write_record(f"{i:064x}", record("deleted"))
    with pytest.raises(StateError, match="record limit"):
        store.write_record("f" * 64, record())
    assert len(os.listdir(store._records_fd)) == store.MAX_RECORDS


def test_reservation_failure_does_not_free_capacity(store, monkeypatch):
    store.reserve("session-one", record(), 1)
    key = store.session_key("session-two")
    with pytest.raises(StateError, match="capacity"):
        store.reserve("session-two", record(), 1)
    assert store.read_record(key) is None
    assert store.read_record(store.session_key("session-one"))["phase"] == "intent"
