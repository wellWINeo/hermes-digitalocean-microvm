"""Validated, non-secret configuration for the MicroVM controller."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

_SIZE_PAIRS = {(1, 2048), (2, 4096), (8, 16384), (16, 32768)}
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_REGION = re.compile(r"[a-z0-9]{2,32}\Z")
_IMAGE_COMPONENT = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")


@dataclass(frozen=True, slots=True)
class MicroVMConfig:
    """Only non-secret settings for one ephemeral MicroVM profile."""

    image: str
    region: str
    cpu: int = 1
    memory_mib: int = 2048
    idle_timeout_seconds: int = 300
    egress: tuple[str, ...] = ()
    capacity: int = 1

    def __post_init__(self) -> None:
        if (
            not isinstance(self.image, str)
            or len(self.image) > 2048
            or not _valid_image(self.image)
        ):
            raise ValueError("invalid image reference")
        if not isinstance(self.region, str) or not _REGION.fullmatch(self.region):
            raise ValueError("invalid region")
        for key, value in (("cpu", self.cpu), ("memory_mib", self.memory_mib)):
            if type(value) is not int:
                raise ValueError(f"invalid {key}")
        if (self.cpu, self.memory_mib) not in _SIZE_PAIRS:
            raise ValueError("unsupported CPU/memory pair")
        if (
            type(self.idle_timeout_seconds) is not int
            or not 30 <= self.idle_timeout_seconds <= 14400
        ):
            raise ValueError("invalid idle timeout")
        if type(self.capacity) is not int or not 1 <= self.capacity <= 16:
            raise ValueError("invalid capacity")
        if not isinstance(self.egress, tuple):
            raise TypeError("egress must be a tuple")
        normalize_egress(self.egress)


def _valid_image(value: str) -> bool:
    if (
        not value
        or any(ord(char) < 33 or ord(char) == 127 for char in value)
        or "?" in value
        or "#" in value
        or "://" in value
    ):
        return False
    if value.count("@") > 1:
        return False
    if "@" in value:
        value, digest = value.rsplit("@", 1)
        if not _DIGEST.fullmatch(digest):
            return False
    else:
        digest = ""
    if not value or value.startswith("/") or value.endswith("/"):
        return False
    components = value.split("/")
    if any(not part or part in {".", ".."} for part in components):
        return False
    first = components[0]
    registry_candidate = first.partition(":")[0]
    if len(components) > 1 and (
        "." in registry_candidate or registry_candidate == "localhost" or ":" in first
    ):
        registry, separator, port = first.partition(":")
        labels = registry.split(".")
        if (
            not registry
            or any(not _DNS_LABEL.fullmatch(label) for label in labels)
            or (separator and (not port.isdigit() or not 1 <= int(port) <= 65535))
        ):
            return False
        components = components[1:]
    if not components:
        return False
    leaf = components[-1]
    if not digest and ":" in leaf:
        leaf, tag = leaf.rsplit(":", 1)
        if (
            not tag
            or len(tag) > 128
            or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", tag)
        ):
            return False
    elif ":" in leaf:
        return False
    return all(_IMAGE_COMPONENT.fullmatch(part) for part in [*components[:-1], leaf])


def normalize_egress(destinations: tuple[str, ...]) -> tuple[dict[str, str], ...]:
    """Validate and canonicalize a bounded allowlist without resolving DNS."""
    if not isinstance(destinations, tuple):
        raise TypeError("egress must be a tuple")
    if len(destinations) > 50:
        raise ValueError("too many egress destinations")
    rules: list[dict[str, str]] = []
    seen: set[str] = set()
    for destination in destinations:
        if (
            not isinstance(destination, str)
            or not destination
            or len(destination) > 253
        ):
            raise ValueError("invalid egress destination")
        try:
            address = ipaddress.ip_address(destination)
        except ValueError:
            address = None
        if address is not None:
            if (
                not isinstance(address, ipaddress.IPv4Address)
                or not address.is_global
                or address.is_multicast
            ):
                raise ValueError("egress IP must be public IPv4")
            key = str(address)
            rule = {"ip": key}
        else:
            host = destination.lower()
            wildcard = host.startswith("*.")
            suffix = host[2:] if wildcard else host
            labels = suffix.split(".")
            # Reject non-canonical numeric forms (integer, octal, hex, shorthand).
            numericish = all(
                re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|0[0-7]*|[0-9]+)", x) for x in labels
            )
            if (
                not host.isascii()
                or len(labels) < 2
                or numericish
                or any(not _DNS_LABEL.fullmatch(label) for label in labels)
                or suffix == "localhost"
                or suffix.endswith((".localhost", ".local", ".internal"))
                or suffix == "metadata.google.internal"
            ):
                raise ValueError("invalid egress hostname")
            key = ("*." if wildcard else "") + suffix
            rule = {"domain": key}
        if key not in seen:
            seen.add(key)
            rules.append(rule)
    return tuple(rules)
