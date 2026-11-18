from __future__ import annotations

import multiprocessing
import time
from pathlib import Path

from hermes_digitalocean_microvm.state import ProfileStore, StateError


def _reserve(root: str, session: str, capacity: int, barrier, results) -> None:
    store = ProfileStore(root)
    barrier.wait()
    try:
        with store.session_lock(session):
            store.reserve(session, {"schema_version": 1, "phase": "intent"}, capacity)
        results.put("reserved")
    except StateError:
        results.put("rejected")


def _hold_session(root: str, session: str, ready) -> None:
    store = ProfileStore(root)
    with store.session_lock(session):
        ready.set()
        time.sleep(1.5)


def test_independent_workers_race_last_capacity_slot(tmp_path: Path) -> None:
    root = str(tmp_path / "profile")
    ProfileStore(root)
    ctx = multiprocessing.get_context("spawn")
    barrier, results = ctx.Barrier(2), ctx.Queue()
    workers = [
        ctx.Process(target=_reserve, args=(root, f"s{i}", 1, barrier, results))
        for i in range(2)
    ]
    for worker in workers:
        worker.start()
    outcomes = sorted(results.get(timeout=8) for _ in workers)
    for worker in workers:
        worker.join(8)
        assert worker.exitcode == 0
    assert outcomes == ["rejected", "reserved"]
    records = list((Path(root) / "records").glob("*.json"))
    assert len(records) == 1


def test_same_session_worker_lock_is_bounded_and_process_death_releases_it(
    tmp_path: Path,
) -> None:
    root = str(tmp_path / "profile")
    store = ProfileStore(root)
    ctx = multiprocessing.get_context("spawn")
    ready = ctx.Event()
    worker = ctx.Process(target=_hold_session, args=(root, "same", ready))
    worker.start()
    assert ready.wait(5)
    started = time.monotonic()
    try:
        try:
            with store.session_lock("same"):
                assert False, "contended lock unexpectedly acquired"
        except StateError:
            pass
        assert time.monotonic() - started <= 1.3
    finally:
        worker.terminate()
        worker.join(5)
    with store.session_lock("same"):
        assert True


def test_unresolved_reservation_survives_process_death(tmp_path: Path) -> None:
    root = tmp_path / "profile"
    store = ProfileStore(root)
    with store.session_lock("session"):
        store.reserve("session", {"schema_version": 1, "phase": "uncertain"}, 1)
    assert len(list((root / "records").glob("*.json"))) == 1
    with store.session_lock("other"):
        try:
            store.reserve("other", {"schema_version": 1, "phase": "intent"}, 1)
        except StateError:
            pass
        else:
            assert False, "unresolved reservation did not consume capacity"
