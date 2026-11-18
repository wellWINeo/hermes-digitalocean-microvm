"""Exact, fail-closed create request construction."""

from __future__ import annotations

import re

from .config import MicroVMConfig, normalize_egress

_OPAQUE_TAG = re.compile(r"hm-(?:profile|intent)-[0-9a-f]{32}\Z")
_NAME = re.compile(r"hm-[0-9a-f]{32}\Z")


def create_payload(
    config: MicroVMConfig, *, name: str, profile_tag: str, intent_tag: str
) -> dict[str, object]:
    """Build only the reviewed immutable security payload; reject raw identifiers."""
    if (
        not _NAME.fullmatch(name)
        or not _OPAQUE_TAG.fullmatch(profile_tag)
        or not _OPAQUE_TAG.fullmatch(intent_tag)
    ):
        raise ValueError("invalid opaque ownership marker")
    if not profile_tag.startswith("hm-profile-") or not intent_tag.startswith(
        "hm-intent-"
    ):
        raise ValueError("invalid ownership marker type")
    return {
        "name": name,
        "region": config.region,
        "size": {"cpu": config.cpu, "memory": config.memory_mib},
        "source": {"oci_ref": config.image},
        "networking": "public",
        "ingress": False,
        "auto_resume": True,
        "auto_pause": {"idle_timeout": f"{config.idle_timeout_seconds}s"},
        "egress_policy": {
            "default_action": "deny",
            "rules": list(normalize_egress(config.egress)),
            "credentials": [],
        },
        "insights_enablement": {"metrics": False, "logs": False, "traces": False},
        "tags": ["hermes-domicrovm", profile_tag, intent_tag],
    }
