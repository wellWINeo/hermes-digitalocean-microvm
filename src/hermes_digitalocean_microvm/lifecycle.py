"""Minimal owned acquisition path; no automatic create replay or cleanup."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any, Self

from .api import (
    _HTTPStatusError,
    _MicroVMAPI,
    _OperationBudget,
    _retry_after_seconds,
)
from .config import MicroVMConfig, normalize_egress
from .payload import create_payload
from .preflight import validate_options
from .state import ProfileStore, StateError


@dataclass(frozen=True)
class RecoveryCandidate:
    resource_id: str
    name: str
    region: str
    state: str | None


@dataclass(frozen=True)
class ReconciliationResult:
    outcome: str
    candidates: tuple[RecoveryCandidate, ...]
    complete: bool


class CreateUncertainError(RuntimeError):
    """A create may have reached the provider; this intent cannot be replayed."""

    def __init__(self, resource_id: str | None = None) -> None:
        self.resource_id = resource_id
        suffix = f"; known ID {resource_id}" if resource_id else ""
        super().__init__(f"create outcome uncertain{suffix}")


@dataclass(repr=False)
class OwnedHandle:
    """Exclusive handle for a durably recorded exact MicroVM identity."""

    resource_id: str
    microvm: dict[str, Any]
    _stack: ExitStack
    _store: ProfileStore | None = None
    _session_id: str | None = None
    _credential: str | None = None
    _api: _MicroVMAPI | None = None
    _budget: _OperationBudget | None = None
    _active: bool = True

    def __repr__(self) -> str:
        return f"OwnedHandle(resource_id={self.resource_id!r})"

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if not self._active:
            return
        try:
            self.cleanup()
        except Exception:
            if exc is None:
                raise
            try:
                exc.add_note(
                    "owned cleanup failed; durable reservation remains pending confirmation"
                )
            except AttributeError:
                pass
        finally:
            self._active = False
            self._stack.close()

    def cleanup(self) -> None:
        if not self._active:
            raise StateError("owned handle is closed")
        if not all(
            (self._store, self._session_id, self._credential, self._api, self._budget)
        ):
            raise StateError("handle cleanup context unavailable")
        try:
            _cleanup_locked(
                self._store,
                self._session_id,
                self._credential,
                self._api,
                _OperationBudget(time.monotonic() + 180),
            )
        finally:
            self._active = False
            self._stack.close()


def reconcile_uncertain(
    session_id: str,
    credential: str,
    store: ProfileStore,
    api: _MicroVMAPI,
    *,
    allow_network: bool = False,
) -> ReconciliationResult:
    """Read-only bounded discovery; list matches never confer ownership."""
    if allow_network is not True:
        raise PermissionError("network access not authorized")
    if not isinstance(credential, str) or not credential:
        raise ValueError("credential required")
    binding = store.binding_record(session_id, credential)
    key = binding["session_key"]
    with store.session_lock(session_id):
        record = store.read_record(key)
        if record is None or store.has_uncertainty(key):
            raise StateError("session durability is uncertain")
        store.assert_binding(record, session_id, credential)
        if record.get("phase") not in {"intent", "uncertain"}:
            raise StateError("session has no unresolved create intent")
        try:
            items, complete = api.list_all(
                region=record["region"],
                name=record["name"],
                tag_name=record["intent_tag"],
                _budget=_OperationBudget(time.monotonic() + 60.0),
            )
        except (RuntimeError, ValueError, OSError):
            return ReconciliationResult("incomplete", (), False)
    if not complete:
        return ReconciliationResult("incomplete", (), False)
    matches = [item for item in items if _matches(item, record)]
    candidates: list[RecoveryCandidate] = []
    for item in matches[:10]:
        resource_id, name, region, state = (
            item.get("id"),
            item.get("name"),
            item.get("region"),
            item.get("state"),
        )
        if (
            not isinstance(resource_id, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", resource_id)
            or not isinstance(name, str)
            or len(name) > 256
            or not isinstance(region, str)
            or len(region) > 32
        ):
            return ReconciliationResult("incomplete", (), False)
        candidates.append(
            RecoveryCandidate(
                resource_id,
                name,
                region,
                state if isinstance(state, str) and len(state) <= 64 else None,
            )
        )
    if not matches:
        outcome = "not_found_unresolved"
    elif len(matches) == 1:
        outcome = "candidate_unverified"
    else:
        outcome = "ambiguous"
    return ReconciliationResult(outcome, tuple(candidates), True)


def acquire(
    config: MicroVMConfig,
    *,
    session_id: str,
    credential: str,
    store: ProfileStore,
    api: _MicroVMAPI,
    allow_network: bool = False,
    allow_paid_operations: bool = False,
    _clock: Callable[[], float] = time.monotonic,
    _sleep: Callable[[float], None] = time.sleep,
) -> OwnedHandle:
    """Acquire once after durable intent; refuses implicit reuse or replacement."""
    if allow_network is not True:
        raise PermissionError("network access not authorized")
    if allow_paid_operations is not True:
        raise PermissionError("paid operation not authorized")
    if not isinstance(credential, str) or not credential:
        raise ValueError("credential required")
    binding = store.binding_record(session_id, credential)
    stack = ExitStack()
    stack.enter_context(store.session_lock(session_id))
    cleanup_record: dict[str, Any] | None = None
    try:
        key = binding["session_key"]
        budget = _OperationBudget(_clock() + 180)
        existing = store.read_record(key)
        if existing is not None:
            if store.has_uncertainty(key):
                raise StateError("session durability is uncertain")
            store.assert_binding(existing, session_id, credential)
            expected_hash = _config_hash(config)
            if (
                existing.get("phase") != "owned"
                or existing.get("config_hash") != expected_hash
            ):
                raise StateError(
                    "existing session is unresolved or configuration changed"
                )
            stored_id = existing.get("id")
            if not isinstance(stored_id, str):
                raise StateError("owned session has no recorded resource ID")
            resume_sent = 0
            resume_retry_delay = 0.0
            recovery_attempts = 0
            poll_delay = 0.25
            while True:
                if recovery_attempts >= 100:
                    raise StateError(
                        "recorded resource transition attempt limit exceeded"
                    )
                recovery_attempts += 1
                try:
                    observed = api.get(stored_id, _budget=budget).get("microvm")
                except _HTTPStatusError as exc:
                    if exc.status == 404:
                        raise StateError("recorded resource is missing") from None
                    raise
                if not isinstance(observed, dict) or not _matches(observed, existing):
                    try:
                        store.write_record(key, {**existing, "phase": "conflict"})
                    finally:
                        raise StateError(
                            "recorded resource identity conflict"
                        ) from None
                _validate_returned_policy(observed, config)
                state = observed.get("state")
                if state == "running":
                    return OwnedHandle(
                        stored_id,
                        observed,
                        stack,
                        store,
                        session_id,
                        credential,
                        api,
                        budget,
                    )
                if state == "paused":
                    if resume_sent >= 3:
                        raise StateError(
                            "recorded resource remains paused after resume retries"
                        )
                    if resume_sent:
                        delay = resume_retry_delay
                        if delay > budget.deadline - _clock():
                            raise StateError("resume retry deadline exceeded")
                        _sleep(delay)
                    resume_sent += 1
                    try:
                        api.resume(stored_id, _budget=budget)
                    except _HTTPStatusError as exc:
                        if exc.status not in {429, 500, 502, 503, 504}:
                            raise StateError("resume request rejected") from None
                        resume_retry_delay = _resume_retry_delay(exc.retry_after)
                        if resume_retry_delay > budget.deadline - _clock():
                            raise StateError("resume retry deadline exceeded") from None
                    except RuntimeError:
                        # A lost mutation response is resolved only by exact-ID GET.
                        resume_retry_delay = 0.25
                    continue
                if state in {"creating", "resuming", "pausing"}:
                    remaining = budget.deadline - _clock()
                    if remaining <= 0:
                        raise StateError(
                            "recorded resource transition deadline exceeded"
                        )
                    _sleep(min(poll_delay, remaining))
                    poll_delay = min(poll_delay * 2, 2.0)
                    continue
                if state in {
                    "failed",
                    "unknown",
                    "terminating",
                    "terminated",
                    "deleting",
                }:
                    raise StateError("recorded resource is not recoverable")
                raise StateError("recorded resource has an unsupported state")
        options = api.options(_budget=budget)
        active_count = store.active_count()
        validate_options(config, options, active_count=active_count)
        intent = store.new_intent()
        config_hash = _config_hash(config)
        record = {
            **binding,
            **intent,
            "schema_version": 1,
            "phase": "intent",
            "config_hash": config_hash,
            "region": config.region,
            "image": config.image,
            "cpu": config.cpu,
            "memory_mib": config.memory_mib,
        }
        store.reserve(
            session_id,
            record,
            min(config.capacity, options["account_limits"]["max_total_count"]),
        )
        try:
            receipt = api.create(
                create_payload(
                    config,
                    name=intent["name"],
                    profile_tag=intent["profile_tag"],
                    intent_tag=intent["intent_tag"],
                ),
                _budget=budget,
            )
        except Exception:  # noqa: BLE001 - every create failure is ambiguous
            _mark_uncertain(store, key, record)
            raise CreateUncertainError() from None
        vm = receipt.get("microvm") if isinstance(receipt, dict) else None
        known_id = vm.get("id") if isinstance(vm, dict) else None
        if not isinstance(known_id, str) or not known_id:
            known_id = None
        if not isinstance(vm, dict) or not _matches(vm, record):
            _mark_uncertain(store, key, record)
            raise CreateUncertainError(known_id) from None
        owned = {**record, "phase": "owned", "id": vm["id"]}
        try:
            store.write_record(key, owned)
        except StateError:
            raise RuntimeError(
                f"receipt persistence failed; known ID {vm['id']}"
            ) from None
        cleanup_record = owned
        poll_attempts = 0
        poll_delay = 0.25
        while True:
            if _clock() >= budget.deadline:
                store.write_record(key, {**owned, "phase": "delete_pending"})
                cleanup_record = None
                raise RuntimeError(
                    "resource did not reach running before lifecycle deadline"
                ) from None
            if poll_attempts >= 100:
                store.write_record(key, {**owned, "phase": "delete_pending"})
                cleanup_record = None
                raise RuntimeError(
                    "resource did not reach running before lifecycle attempt limit"
                ) from None
            poll_attempts += 1
            observed = api.get(vm["id"], _budget=budget).get("microvm")
            if not isinstance(observed, dict) or not _matches(observed, owned):
                raise RuntimeError("owned resource identity mismatch") from None
            _validate_returned_policy(observed, config)
            state = observed.get("state")
            if state == "running":
                return OwnedHandle(
                    vm["id"],
                    observed,
                    stack,
                    store,
                    session_id,
                    credential,
                    api,
                    budget,
                )
            if state not in {"creating", "resuming"}:
                raise RuntimeError(
                    "resource entered an unexpected state; owned reservation retained"
                ) from None
            remaining = budget.deadline - _clock()
            if remaining <= 0:
                store.write_record(key, {**owned, "phase": "delete_pending"})
                cleanup_record = None
                raise RuntimeError(
                    "resource did not reach running before lifecycle deadline"
                ) from None
            _sleep(min(poll_delay, remaining))
            poll_delay = min(poll_delay * 2, 2.0)
    except BaseException as original:
        if cleanup_record is not None:
            try:
                _cleanup_locked(store, session_id, credential, api, budget)
            except RuntimeError as cleanup_error:
                try:
                    original.add_note(
                        "owned cleanup failed; durable reservation retained pending confirmation"
                    )
                    original.add_note(
                        f"cleanup error category: {type(cleanup_error).__name__}"
                    )
                except AttributeError:
                    pass
        stack.close()
        raise


def cleanup(
    *,
    session_id: str,
    credential: str,
    store: ProfileStore,
    api: _MicroVMAPI,
    allow_network: bool = False,
    _clock: Callable[[], float] = time.monotonic,
) -> None:
    """Delete only a durable exact owned ID; network authorization is sufficient."""
    if allow_network is not True:
        raise PermissionError("network access not authorized")
    if not isinstance(credential, str) or not credential:
        raise ValueError("credential required")
    budget = _OperationBudget(_clock() + 180)
    with store.session_lock(session_id):
        _cleanup_locked(store, session_id, credential, api, budget)


def _cleanup_locked(
    store: ProfileStore,
    session_id: str,
    credential: str,
    api: _MicroVMAPI,
    budget: _OperationBudget,
) -> None:
    key = store.session_key(session_id)
    uncertain = store.has_uncertainty(key)
    record = store.read_record(key)
    if record is None:
        raise StateError("no durable owned record")
    store.assert_binding(record, session_id, credential)
    phase = record.get("phase")
    absence_recorded = store.has_cleanup_absence(key)
    if phase == "deleted" and not uncertain:
        return
    if uncertain and not absence_recorded:
        raise StateError("session durability is uncertain")
    if phase not in {"owned", "delete_pending", "deleted"}:
        raise StateError("record is not cleanup-authorized")
    resource_id = record.get("id")
    if not isinstance(resource_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", resource_id
    ):
        raise StateError("invalid recorded resource ID")
    try:
        observed = api.get(resource_id, _budget=budget).get("microvm")
    except _HTTPStatusError as exc:
        if exc.status != 404:
            raise RuntimeError("cleanup confirmation failed") from None
        store.confirm_cleanup_absence(key)
        store.write_record(key, {**record, "phase": "deleted"})
        return
    if not isinstance(observed, dict) or not _matches(observed, record):
        store.write_record(key, {**record, "phase": "conflict"})
        raise StateError("recorded resource identity conflict")
    if uncertain:
        raise StateError("session durability is uncertain; cleanup remains pending")
    if phase == "owned":
        record = {**record, "phase": "delete_pending"}
        store.write_record(key, record)
    for deletion_attempt in range(3):
        retryable = False
        busy_400 = False
        retry_delay = 0.25 * (2**deletion_attempt)
        try:
            api.delete(resource_id, _budget=budget)
        except _HTTPStatusError as exc:
            retryable = exc.status in {400, 429, 500, 502, 503, 504}
            busy_400 = exc.status == 400
            if retryable:
                retry_delay = _retry_after_seconds(
                    exc.retry_after,
                    time.time(),
                    fallback=retry_delay,
                )
            if not retryable:
                raise RuntimeError(
                    "cleanup deletion failed; deletion remains pending"
                ) from None
        except RuntimeError:
            # A lost response is ambiguous: only same-ID GET can resolve it.
            retryable = True
        for observation in range(100):
            try:
                result = api.get(resource_id, _budget=budget)
            except _HTTPStatusError as exc:
                if exc.status == 404:
                    store.confirm_cleanup_absence(key)
                    store.write_record(key, {**record, "phase": "deleted"})
                    return
                raise RuntimeError(
                    "cleanup confirmation failed; deletion remains pending"
                ) from None
            except RuntimeError:
                raise RuntimeError(
                    "cleanup confirmation failed; deletion remains pending"
                ) from None
            observed = result.get("microvm")
            if not isinstance(observed, dict) or not _matches(observed, record):
                store.write_record(key, {**record, "phase": "conflict"})
                raise StateError("recorded resource identity conflict")
            state = observed.get("state")
            if retryable:
                if busy_400 and state not in {"creating", "running"}:
                    raise RuntimeError(
                        "unexpected delete rejection; deletion remains pending"
                    )
                if deletion_attempt == 2:
                    raise RuntimeError(
                        "cleanup retries exhausted; deletion remains pending"
                    )
                remaining = budget.deadline - time.monotonic()
                if retry_delay > remaining:
                    raise RuntimeError(
                        "cleanup retry deadline exceeded; deletion remains pending"
                    )
                if budget.attempts >= 100 or remaining <= 0:
                    raise RuntimeError(
                        "cleanup budget exhausted; deletion remains pending"
                    )
                if retry_delay:
                    time.sleep(retry_delay)
                break
            if deletion_attempt == 2:
                raise RuntimeError("resource still exists; deletion remains pending")
            if observation == 99:
                raise RuntimeError("resource still exists; deletion remains pending")
            time.sleep(
                min(
                    0.25 * (2 ** min(observation, 3)),
                    max(0, budget.deadline - time.monotonic()),
                )
            )
        if time.monotonic() >= budget.deadline or budget.attempts >= 100:
            raise RuntimeError("cleanup budget exhausted; deletion remains pending")
    raise RuntimeError("cleanup retries exhausted; deletion remains pending")


def _resume_retry_delay(value: str | None) -> float:
    return _retry_after_seconds(value, time.time(), fallback=0.25)


def _config_hash(config: MicroVMConfig) -> str:
    immutable = {
        "image": config.image,
        "region": config.region,
        "cpu": config.cpu,
        "memory_mib": config.memory_mib,
        "idle_timeout_seconds": config.idle_timeout_seconds,
        "egress": config.egress,
    }
    canonical = json.dumps(immutable, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _mark_uncertain(store: ProfileStore, key: str, record: dict[str, Any]) -> None:
    try:
        store.write_record(key, {**record, "phase": "uncertain"})
    except StateError:
        # The already durable intent still occupies capacity on persistence failure.
        pass


def _validate_returned_policy(vm: dict[str, Any], config: MicroVMConfig) -> None:
    """Reject contradictions in policy fields the provider actually returned."""
    policy = vm.get("egress_policy")
    if policy is not None:
        if not isinstance(policy, dict):
            raise StateError("security policy response malformed")
        action = policy.get("default_action")
        if action is not None and action != "deny":
            raise StateError("security policy egress default contradicts configuration")
        credentials = policy.get("credentials")
        if credentials is not None and (
            not isinstance(credentials, list) or credentials
        ):
            raise StateError("security policy credentials contradict configuration")
        rules = policy.get("rules")
        if rules is not None:
            try:
                if not isinstance(rules, list) or len(rules) > 50:
                    raise ValueError
                expected = normalize_egress(config.egress)
                actual: list[dict[str, str]] = []
                for rule in rules:
                    if not isinstance(rule, dict):
                        raise TypeError
                    selectors = [key for key in ("domain", "ip") if key in rule]
                    if len(selectors) != 1 or not isinstance(rule[selectors[0]], str):
                        raise ValueError
                    permission = rule.get("action", rule.get("permission", "allow"))
                    if permission != "allow":
                        raise ValueError
                    normalized = normalize_egress((rule[selectors[0]],))
                    actual.extend(normalized)
                if sorted(tuple(sorted(x.items())) for x in actual) != sorted(
                    tuple(sorted(x.items())) for x in expected
                ):
                    raise ValueError
            except (TypeError, ValueError):
                raise StateError(
                    "security policy egress rules contradict configuration"
                ) from None
    insights = vm.get("insights_enablement")
    if insights is not None:
        if not isinstance(insights, dict):
            raise StateError("security policy telemetry response malformed")
        for key in ("metrics", "logs", "traces"):
            if key in insights and insights[key] is not False:
                raise StateError("security policy telemetry contradicts configuration")


def _matches(vm: dict[str, Any], record: dict[str, Any]) -> bool:
    tags = vm.get("tags")
    size = vm.get("size")
    source = vm.get("source")
    return (
        isinstance(vm.get("id"), str)
        and vm.get("id") == record.get("id", vm.get("id"))
        and bool(vm["id"])
        and vm.get("name") == record["name"]
        and isinstance(tags, list)
        and record["profile_tag"] in tags
        and record["intent_tag"] in tags
        and vm.get("region") == record["region"]
        and isinstance(source, dict)
        and source.get("oci_ref") == record["image"]
        and isinstance(size, dict)
        and type(size.get("cpu")) is int
        and size.get("cpu") == record["cpu"]
        and type(size.get("memory")) is int
        and size.get("memory") == record["memory_mib"]
    )
