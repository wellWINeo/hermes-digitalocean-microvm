import pytest

from hermes_digitalocean_microvm.config import MicroVMConfig, normalize_egress


def test_configuration_defaults_are_offline_and_non_secret(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "socket.create_connection", lambda *args, **kwargs: calls.append(args)
    )
    config = MicroVMConfig(image="docker.io/library/python:3.13-slim", region="mkc1")

    assert config.cpu == 1
    assert config.memory_mib == 2048
    assert config.idle_timeout_seconds == 300
    assert config.egress == ()
    assert config.capacity == 1
    assert calls == []


def test_configuration_rejects_unsupported_and_credential_bearing_values():
    import pytest

    for settings in (
        {"image": "https://user:secret@example.com/image", "region": "mkc1"},
        {"image": "docker.io/example/image:latest", "region": "MKC1"},
        {"image": "docker.io/example/image:latest", "region": "mkc1", "cpu": True},
        {
            "image": "docker.io/example/image:latest",
            "region": "mkc1",
            "cpu": 4,
            "memory_mib": 8192,
        },
        {"image": "docker.io/example/image:latest", "region": "mkc1", "capacity": 17},
    ):
        with pytest.raises((TypeError, ValueError)):
            MicroVMConfig(**settings)


def test_configuration_rejects_wrong_types_modes_unknown_keys_and_bounds():
    import pytest

    valid = {"image": "docker.io/library/python:3.13-slim", "region": "mkc1"}
    for changes in (
        {"region": None},
        {"image": 123},
        {"egress": ["api.example.com"]},
        {"idle_timeout_seconds": True},
        {"idle_timeout_seconds": 29},
        {"idle_timeout_seconds": 14401},
        {"capacity": 0},
        {"capacity": 1.5},
        {"memory_mib": 2048.0},
        {"cpu": 1.0},
    ):
        with pytest.raises((TypeError, ValueError)):
            MicroVMConfig(**(valid | changes))

    for unsafe in (
        {"vpc": "vpc-fictional"},
        {"vm_id": "vm-fictional"},
        {"persistent": True},
        {"egress_default_action": "allow"},
        {"ingress": True},
        {"environment": {"TOKEN": "fictional"}},
        {"credential": "fictional-token"},
    ):
        with pytest.raises(TypeError):
            MicroVMConfig(**(valid | unsafe))


def test_configuration_rejects_malformed_or_credential_bearing_image_and_region():
    import pytest

    for image in (
        "",
        "https://user:fictional-secret@example.com/image",
        "docker.io/user:fictional-secret@example.com/image",
        "docker.io/repo/image?token=fictional-secret",
        "docker.io/repo/image#fragment",
        "docker.io/repo/../image",
        "docker.io/repo/image@sha256:bad",
        "bad!.example/repo:tag",
        "x" * 2049,
    ):
        with pytest.raises(ValueError):
            MicroVMConfig(image=image, region="mkc1")
    for region in ("", "MKC1", "a" * 33, "mkc1/other", "mkc1:443"):
        with pytest.raises(ValueError):
            MicroVMConfig(image="docker.io/library/python:3.13-slim", region=region)


def test_unqualified_tagged_images_remain_valid():
    assert MicroVMConfig(image="ubuntu:24.04", region="mkc1").image == "ubuntu:24.04"
    assert (
        MicroVMConfig(image="python:3.13-slim", region="mkc1").image
        == "python:3.13-slim"
    )


@pytest.mark.parametrize("image", ("my.app", "my.app:1.0"))
def test_dotted_familiar_images_remain_valid(image):
    assert MicroVMConfig(image=image, region="mkc1").image == image


@pytest.mark.parametrize("image", ("localhost", "localhost:1.0"))
def test_localhost_familiar_images_are_not_registry_only(image):
    assert MicroVMConfig(image=image, region="mkc1").image == image


def test_egress_serializes_only_exact_hosts_wildcards_and_public_ipv4():
    assert normalize_egress(("api.example.com", "*.example.org", "8.8.8.8")) == (
        {"domain": "api.example.com"},
        {"domain": "*.example.org"},
        {"ip": "8.8.8.8"},
    )


def test_egress_rejects_unsafe_destinations_without_echoing_input():
    import pytest

    for value in (
        "127.0.0.1",
        "169.254.169.254",
        "10.1.2.3",
        "203.0.113.5",
        "localhost",
        "metadata.google.internal",
        "https://secret@example.com",
        "example.com:443",
        "example.com/path",
        "10.0.0.0/8",
        "::1",
        "example.localhost",
        "0177.0.0.1",
        "2130706433",
        "*.com",
        "*api.example.com",
        "*.*.example.com",
        "192.0.2.1",
        "198.51.100.1",
        "240.0.0.1",
        "224.0.0.1",
        "239.255.255.255",
        "255.255.255.255",
        "metadata",
        "metadata.google.internal.",
        "a" * 254,
    ):
        with pytest.raises(ValueError):
            normalize_egress((value,))


def test_egress_normalization_is_bounded_deduplicated_and_never_resolves(monkeypatch):
    import socket

    import pytest

    def no_dns(*args, **kwargs):
        raise AssertionError("egress validation attempted DNS")

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    assert normalize_egress(
        ("API.Example.COM", "api.example.com", "*.example.org")
    ) == (
        {"domain": "api.example.com"},
        {"domain": "*.example.org"},
    )
    assert normalize_egress(("8.8.8.8", "8.8.8.8")) == ({"ip": "8.8.8.8"},)
    with pytest.raises(ValueError):
        normalize_egress(tuple(f"host{i}.example.com" for i in range(51)))
    with pytest.raises(ValueError):
        normalize_egress(("a" * 250 + ".com",))
