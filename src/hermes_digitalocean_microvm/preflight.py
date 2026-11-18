"""Strict offline options validation and create gate."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .config import MicroVMConfig

_REQUIRED_FEATURES = ("exec_pty", "file_transfer", "egress_policy")


def validate_options(
    config: MicroVMConfig, options: Mapping[str, Any], *, active_count: int = 0
) -> None:
    """Fail closed on missing capabilities, selected size/region, or limits."""
    if not isinstance(options, Mapping):
        raise TypeError("invalid options")
    features = options.get("features")
    if not isinstance(features, list):
        raise TypeError("invalid feature list")
    observed: dict[str, bool] = {}
    for item in features:
        if (
            not isinstance(item, Mapping)
            or not isinstance(item.get("name"), str)
            or type(item.get("enabled")) is not bool
        ):
            raise ValueError("invalid feature entry")
        name = item["name"]
        if name in observed:
            raise ValueError("duplicate feature entry")
        observed[name] = item["enabled"]
    for name in _REQUIRED_FEATURES:
        if observed.get(name) is not True:
            raise ValueError("required capability unavailable")

    sizes = options.get("sizes")
    if not isinstance(sizes, list):
        raise TypeError("invalid sizes")
    matching = []
    for size in sizes:
        if not isinstance(size, Mapping):
            raise TypeError("invalid size entry")
        cpu = size.get("cpu")
        memory_mib = size.get("memory")
        if (
            type(cpu) is int
            and type(memory_mib) is int
            and cpu == config.cpu
            and memory_mib == config.memory_mib
        ):
            matching.append(size)
    if len(matching) != 1:
        raise ValueError("requested size unavailable or ambiguous")
    size = matching[0]
    if type(size.get("available")) is not bool or size["available"] is not True:
        raise ValueError("requested size unavailable")
    regions = size.get("regions")
    if (
        not isinstance(regions, list)
        or any(not isinstance(r, str) for r in regions)
        or config.region not in regions
    ):
        raise ValueError("requested region unavailable")
    disk_gib = size.get("disk")
    if type(disk_gib) is not int or disk_gib <= 0:
        raise ValueError("invalid disk limit")

    limits = options.get("account_limits")
    if not isinstance(limits, Mapping):
        raise TypeError("invalid account limits")
    total = limits.get("max_total_count")
    memory = limits.get("max_memory_bytes")
    disk = limits.get("max_disk_bytes")
    idle = limits.get("max_idle_timeout_seconds")
    if any(
        type(value) is not int or value <= 0 for value in (total, memory, disk, idle)
    ):
        raise TypeError("invalid account limits")
    if type(active_count) is not int or active_count < 0:
        raise ValueError("invalid active count")
    if config.idle_timeout_seconds > idle:
        raise ValueError("idle timeout exceeds account limit")
    if config.memory_mib * 1024**2 > memory or disk_gib * 1024**3 > disk:
        raise ValueError("requested resources exceed account limits")
    if active_count >= min(config.capacity, total):
        raise ValueError("local resource capacity exhausted")


def create_after_preflight(
    config: MicroVMConfig,
    fetch_options: Callable[[], Mapping[str, Any]],
    create: Callable[[], Any],
    *,
    active_count: int = 0,
) -> Any:
    """Fetch fresh options; invoke create exactly once only after all gates pass."""
    options = fetch_options()
    validate_options(config, options, active_count=active_count)
    return create()
