"""Restricted API adapter with bounded, deadline-aware HTTP/1.1 framing."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import selectors
import socket
import ssl
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urlsplit

_ORIGIN = "api.digitalocean.com"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_MAX_BODY = 1_048_576
_MAX_HEADERS = 32_768
_MAX_FIELDS = 100
_MAX_REQUEST = 1_048_576
_MAX_DNS_OUTPUT = 16_384
_DNS_HELPER = "import socket,sys; h=sys.argv[1]; seen=set(); [seen.add(x[4][0]) for x in socket.getaddrinfo(h,None,type=socket.SOCK_STREAM) if x[4][0] not in seen]; print('\\n'.join(list(seen)[:8]))"


class _HTTPStatusError(RuntimeError):
    def __init__(self, status: int, retry_after: str | None = None):
        self.status = status
        self.retry_after = retry_after
        super().__init__(f"MicroVM API request failed (HTTP {status})")


def _retry_after_seconds(
    value: str | None, wall_time: float, fallback: float = 0.25
) -> float:
    if value is None:
        return fallback
    if re.fullmatch(r"[0-9]+", value):
        try:
            number = int(value)
            return float(number)
        except (ValueError, OverflowError):
            return float("inf")
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        delay = date.timestamp() - wall_time
        return delay if delay > 0 else fallback
    except (TypeError, ValueError, OverflowError):
        return fallback


@dataclass
class _OperationBudget:
    """Shared monotonic deadline, attempt counter and response-byte budget."""

    deadline: float
    attempts: int = 0
    response_bytes: int = 0


def _resolve_dns(host: str, *, timeout: float) -> list[str]:
    if not isinstance(host, str) or not host or len(host) > 253:
        raise ValueError("invalid resolver hostname")
    if not 0 < timeout <= 10:
        raise ValueError("invalid resolver timeout")
    env = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", _DNS_HELPER, host],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        shell=False,
        env=env,
    )
    assert process.stdout is not None
    output = bytearray()
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError("DNS resolver timed out")
                chunk = os.read(
                    process.stdout.fileno(),
                    min(4096, _MAX_DNS_OUTPUT + 1 - len(output)),
                )
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > _MAX_DNS_OUTPUT:
                    raise ValueError("DNS resolver output exceeds limit")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("DNS resolver timed out")
        process.wait(timeout=remaining)
        if process.returncode != 0:
            raise OSError("DNS resolution failed")
        addresses = output.decode("ascii").splitlines()
        if len(addresses) > 8 or any(not _is_ip(address) for address in addresses):
            raise ValueError("invalid DNS resolver output")
        return list(dict.fromkeys(addresses))
    except BaseException:
        if process.poll() is None:
            process.kill()
        process.wait()
        raise


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _check_depth(value: object, depth: int = 0) -> None:
    if depth > 32:
        raise ValueError("JSON nesting limit exceeded")
    if isinstance(value, dict):
        for child in value.values():
            _check_depth(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check_depth(child, depth + 1)


class _Reader:
    def __init__(self, sock: socket.socket, deadline: float):
        self.sock, self.deadline, self.buf = sock, deadline, bytearray()

    def _recv(self) -> None:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        self.sock.settimeout(remaining)
        chunk = self.sock.recv(8192)
        if not chunk:
            raise ConnectionError
        self.buf.extend(chunk)

    def line(self, limit: int) -> bytes:
        while True:
            pos = self.buf.find(b"\r\n")
            if pos >= 0:
                if pos + 2 > limit:
                    raise ValueError
                result = bytes(self.buf[:pos])
                del self.buf[: pos + 2]
                return result
            if len(self.buf) >= limit:
                raise ValueError
            self._recv()

    def exact(self, size: int) -> bytes:
        while len(self.buf) < size:
            self._recv()
        result = bytes(self.buf[:size])
        del self.buf[:size]
        return result


def _read_response(
    sock: socket.socket, deadline: float
) -> tuple[int, dict[str, str], bytes]:
    reader = _Reader(sock, deadline)
    status = reader.line(8192).decode("ascii")
    match = re.fullmatch(r"HTTP/1\.[01] ([0-9]{3})(?: [^\r\n]*)?", status)
    if not match:
        raise ValueError
    code = int(match.group(1))
    headers: dict[str, str] = {}
    total = 0
    while True:
        line = reader.line(_MAX_HEADERS)
        total += len(line) + 2
        if total > _MAX_HEADERS:
            raise ValueError
        if not line:
            break
        if line[:1] in (b" ", b"\t") or b":" not in line:
            raise ValueError
        name, value = line.split(b":", 1)
        key = name.decode("ascii").lower()
        if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9a-z-]+", key) or key in headers:
            raise ValueError
        headers[key] = value.decode("latin-1").strip()
        if len(headers) > _MAX_FIELDS:
            raise ValueError
    if headers.get("content-encoding", "identity").lower() != "identity":
        raise ValueError
    transfer, length = headers.get("transfer-encoding"), headers.get("content-length")
    if transfer is not None:
        if transfer.lower() != "chunked" or length is not None:
            raise ValueError
        body = bytearray()
        while True:
            size_line = reader.line(128).split(b";", 1)[0]
            if not re.fullmatch(rb"[0-9A-Fa-f]+", size_line):
                raise ValueError
            size = int(size_line, 16)
            if size > _MAX_BODY - len(body):
                raise ValueError
            if size == 0:
                while reader.line(8192):
                    pass
                break
            body.extend(reader.exact(size))
            if reader.exact(2) != b"\r\n":
                raise ValueError
        return code, headers, bytes(body)
    if length is not None:
        if not re.fullmatch(r"[0-9]+", length):
            raise ValueError
        size = int(length)
        if size > _MAX_BODY:
            raise ValueError
        return code, headers, reader.exact(size)
    # Close-delimited response: read only to cap+1 and never wait past deadline.
    body = bytearray(reader.buf)
    reader.buf.clear()
    while len(body) <= _MAX_BODY:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        sock.settimeout(remaining)
        chunk = sock.recv(min(8192, _MAX_BODY + 1 - len(body)))
        if not chunk:
            return code, headers, bytes(body)
        body.extend(chunk)
    raise ValueError


class _MicroVMAPI:
    """Internal endpoint surface; alternate connections are loopback-test-only."""

    def __init__(
        self,
        token: str,
        *,
        _connection_factory: Callable | None = None,
        _clock: Callable[[], float] = time.monotonic,
        _wall_clock: Callable[[], float] = time.time,
        _sleep: Callable[[float], None] = time.sleep,
    ):
        if (
            not isinstance(token, str)
            or not token
            or len(token) > 4096
            or not token.isascii()
            or any(ord(char) < 33 or ord(char) > 126 for char in token)
        ):
            raise ValueError("invalid API credential")
        self.__token = token
        self.__factory = _connection_factory
        self.__request_deadline = 30.0
        self.__clock, self.__wall, self.__sleep = _clock, _wall_clock, _sleep

    @classmethod
    def from_credential_source(cls, source: Callable[[], str]) -> _MicroVMAPI:
        if not callable(source):
            raise TypeError("invalid credential source")
        failure: RuntimeError | None = None
        token: object = None
        try:
            token = source()
        except Exception:  # noqa: BLE001 - source exceptions are deliberately opaque
            failure = RuntimeError("credential source unavailable")
        if failure is not None:
            failure.__context__ = None
            raise failure from None
        if not isinstance(token, str):
            raise TypeError("invalid API credential")
        return cls(token)

    @classmethod
    def for_loopback_tests(cls, token: str, address: tuple[str, int]) -> _MicroVMAPI:
        host, port = address
        if (
            not ipaddress.ip_address(host).is_loopback
            or type(port) is not int
            or not 1 <= port <= 65535
        ):
            raise ValueError("test connection must be loopback")
        return cls(
            token,
            _connection_factory=lambda: socket.create_connection(
                (host, port), timeout=10
            ),
        )

    def options(self, *, _budget: _OperationBudget | None = None) -> dict[str, object]:
        return self.__request(
            "GET", "/v2/microvms/options", expected=(200,), _budget=_budget
        )

    def list(
        self,
        *,
        region: str | None = None,
        name: str | None = None,
        page: int = 1,
        tag_name: str | None = None,
        _budget: _OperationBudget | None = None,
    ) -> dict[str, object]:
        if type(page) is not int or page < 1 or page > 10:
            raise ValueError("invalid page")
        query: list[tuple[str, str]] = []
        if region is not None:
            query.append(("region", region))
        if name is not None:
            query.append(("name", name))
        if tag_name is not None:
            query.append(("tag_name", tag_name))
        query.extend((("page", str(page)), ("per_page", "100")))
        return self.__request(
            "GET", "/v2/microvms?" + urlencode(query), expected=(200,), _budget=_budget
        )

    def list_all(
        self,
        *,
        region: str | None = None,
        name: str | None = None,
        tag_name: str | None = None,
        _budget: _OperationBudget | None = None,
    ) -> tuple[list[dict[str, object]], bool]:
        items: list[dict[str, object]] = []
        seen_links: set[str] = set()
        seen_ids: set[str] = set()
        deadline = self.__clock() + 60.0
        budget = _budget or _OperationBudget(deadline)
        budget.deadline = min(budget.deadline, deadline)
        for page in range(1, 11):
            if budget.attempts >= 100 or self.__clock() >= budget.deadline:
                return items, False
            try:
                response = self.list(
                    region=region,
                    name=name,
                    tag_name=tag_name,
                    page=page,
                    _budget=budget,
                )
            except RuntimeError:
                return items, False
            values = response.get("microvms")
            links = response.get("links")
            meta = response.get("meta")
            total = meta.get("total") if isinstance(meta, dict) else None
            if (
                not isinstance(values, list)
                or len(values) > 100
                or not isinstance(links, dict)
                or not isinstance(meta, dict)
                or type(total) is not int
                or total < 0
                or len(items) + len(values) > 1000
                or len(values) > total - len(items)
            ):
                return items, False
            for item in values:
                if not isinstance(item, dict):
                    return items, False
                resource_id = item.get("id")
                if (
                    not isinstance(resource_id, str)
                    or not _ID.fullmatch(resource_id)
                    or resource_id in seen_ids
                ):
                    return items, False
                seen_ids.add(resource_id)
            items.extend(values)
            try:
                has_next = _valid_next_link(links, "/v2/microvms")
                key = links.get("pages", {}).get("next") if has_next else None
                if has_next and key in seen_links:
                    return items, False
                if has_next:
                    seen_links.add(key)
            except (TypeError, ValueError):
                return items, False
            if not has_next:
                return items, len(items) == total
        return items, False

    def get(
        self, resource_id: str, *, _budget: _OperationBudget | None = None
    ) -> dict[str, object]:
        return self.__request(
            "GET",
            f"/v2/microvms/{self.__validate_id(resource_id)}",
            expected=(200,),
            _budget=_budget,
        )

    def create(
        self, payload: dict[str, object], *, _budget: _OperationBudget | None = None
    ) -> dict[str, object]:
        return self.__request(
            "POST", "/v2/microvms", payload, expected=(201,), _budget=_budget
        )

    def resume(
        self, resource_id: str, *, _budget: _OperationBudget | None = None
    ) -> dict[str, object]:
        return self.__request(
            "POST",
            f"/v2/microvms/{self.__validate_id(resource_id)}/resume",
            {},
            expected=tuple(range(200, 300)),
            _budget=_budget,
        )

    def delete(
        self, resource_id: str, *, _budget: _OperationBudget | None = None
    ) -> None:
        self.__request(
            "DELETE",
            f"/v2/microvms/{self.__validate_id(resource_id)}",
            expected=(204, 404),
            _budget=_budget,
        )

    @staticmethod
    def __validate_id(resource_id: str) -> str:
        if not isinstance(resource_id, str) or not _ID.fullmatch(resource_id):
            raise ValueError("invalid MicroVM ID")
        return resource_id

    def __request(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        *,
        expected: tuple[int, ...],
        _budget: _OperationBudget | None = None,
    ) -> dict[str, object]:
        retries = 3 if method == "GET" else 1
        request_deadline = self.__clock() + self.__request_deadline
        deadline = (
            min(request_deadline, _budget.deadline) if _budget else request_deadline
        )
        for attempt in range(retries):
            if attempt and self.__clock() >= deadline:
                raise RuntimeError("MicroVM API retry deadline exceeded") from None
            if _budget is not None:
                if _budget.attempts >= 100 or self.__clock() >= deadline:
                    raise RuntimeError("MicroVM API retry budget exceeded") from None
                _budget.attempts += 1
            try:
                return self.__single_request(
                    method,
                    path,
                    body,
                    expected=expected,
                    _timeout=min(self.__request_deadline, deadline - self.__clock()),
                    _budget=_budget,
                )
            except _Retryable as response:
                if attempt + 1 == retries:
                    raise RuntimeError("MicroVM API retry limit exceeded") from None
                if _budget is not None and _budget.attempts >= 100:
                    raise RuntimeError("MicroVM API retry budget exceeded") from None
                self._retry_index = attempt
                delay = self.__retry_delay(response.retry_after)
                if delay > deadline - self.__clock():
                    raise RuntimeError("MicroVM API retry deadline exceeded") from None
                self.__sleep(delay)
            except RuntimeError:
                raise
        raise RuntimeError("MicroVM API retry limit exceeded")

    def __retry_delay(self, value: str | None) -> float:
        if value is None:
            return (0.25, 0.5)[min(getattr(self, "_retry_index", 0), 1)]
        return _retry_after_seconds(value, self.__wall(), 0.25)

    def __single_request(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        *,
        expected: tuple[int, ...],
        _timeout: float | None = None,
        _budget: _OperationBudget | None = None,
    ) -> dict[str, object]:
        encoded = (
            json.dumps(body, separators=(",", ":")).encode()
            if body is not None
            else b""
        )
        if len(encoded) > _MAX_REQUEST or len(path) > 8192:
            raise ValueError("request exceeds limit")
        headers = {
            "Host": _ORIGIN,
            "Authorization": f"Bearer {self.__token}",
            "Accept": "application/json",
            "Connection": "close",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(encoded))
        wire = (
            f"{method} {path} HTTP/1.1\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
            + "\r\n"
        ).encode("ascii") + encoded
        if len(wire) > _MAX_REQUEST:
            raise ValueError("request exceeds limit")
        sock = None
        deadline = time.monotonic() + min(
            self.__request_deadline, _timeout or self.__request_deadline
        )
        try:
            if self.__factory:
                sock = self.__factory()
            else:
                addresses = _resolve_dns(
                    _ORIGIN, timeout=min(10, deadline - time.monotonic())
                )
                last_error: OSError | None = None
                for address in addresses:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    try:
                        raw = socket.create_connection(
                            (address, 443), timeout=min(10, remaining)
                        )
                        sock = ssl.create_default_context().wrap_socket(
                            raw, server_hostname=_ORIGIN
                        )
                        break
                    except OSError as exc:
                        last_error = exc
                if sock is None:
                    raise last_error or OSError("connection failed")
            while wire:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                sock.settimeout(remaining)
                sent = sock.send(wire)
                if sent <= 0:
                    raise ConnectionError
                wire = wire[sent:]
            status, _response_headers, raw = _read_response(sock, deadline)
            if _budget is not None:
                _budget.response_bytes += len(raw)
                if _budget.response_bytes > 10 * 1_048_576:
                    raise ValueError
            if status not in expected:
                if method == "GET" and status in (429, 502, 503, 504):
                    raise _Retryable(_response_headers.get("retry-after"))
                raise _HTTPStatusError(status, _response_headers.get("retry-after"))
            if status == 204 or path.endswith("/resume"):
                return {}
            if not raw:
                raise ValueError
            parsed = json.loads(raw, object_pairs_hook=_unique_object)
            if not isinstance(parsed, dict):
                raise TypeError
            _check_depth(parsed)
            if _contains_credential(parsed, self.__token):
                raise ValueError
            # Validate known envelope identities before returning provider data.
            envelope = parsed.get("microvm")
            if isinstance(envelope, dict) and "id" in envelope:
                response_id = envelope["id"]
                if not isinstance(response_id, str) or not _ID.fullmatch(response_id):
                    raise ValueError
                requested = re.fullmatch(r"/v2/microvms/([^/?]+)(?:/resume)?", path)
                if (
                    requested
                    and requested.group(1) != "options"
                    and response_id != requested.group(1)
                ):
                    raise ValueError
            elif method == "GET" and re.fullmatch(
                r"/v2/microvms/(?!options(?:$|/))[^/?]+", path
            ):
                raise ValueError
            return parsed
        except (http.client.HTTPException, OSError, TimeoutError, ConnectionError):
            if method == "GET":
                raise _Retryable(None) from None
            raise RuntimeError("MicroVM API transport or response failure") from None
        except (TypeError, ValueError, UnicodeError, json.JSONDecodeError):
            raise RuntimeError("MicroVM API transport or response failure") from None
        finally:
            if sock is not None:
                sock.close()


def _contains_credential(value: object, token: str) -> bool:
    if isinstance(value, str):
        return token in value
    if isinstance(value, dict):
        return any(
            _contains_credential(key, token) or _contains_credential(child, token)
            for key, child in value.items()
        )
    if isinstance(value, list):
        return any(_contains_credential(child, token) for child in value)
    return False


class _Retryable(Exception):
    def __init__(self, retry_after: str | None):
        self.retry_after = retry_after


def _valid_next_link(links: object, current_url: str) -> bool:
    if not isinstance(links, dict):
        raise TypeError("malformed pagination links")
    if set(links) - {"pages"}:
        raise ValueError("malformed pagination links")
    pages = links.get("pages", {})
    if not isinstance(pages, dict) or set(pages) - {"next", "prev", "last", "first"}:
        raise TypeError("malformed pagination links")
    nxt = pages.get("next")
    if nxt in (None, ""):
        return False
    if not isinstance(nxt, str) or len(nxt) > 8192 or any(ord(c) < 32 for c in nxt):
        raise ValueError("malformed pagination link")
    parsed = urlsplit(nxt)
    if (parsed.scheme or parsed.netloc) and (
        parsed.scheme != "https"
        or parsed.netloc.lower() != "api.digitalocean.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
    ):
        raise ValueError("cross-origin pagination link")
    if parsed.path not in ("", current_url) or parsed.fragment:
        raise ValueError("cross-origin pagination link")
    from urllib.parse import parse_qs

    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    if "page" not in query or any(len(values) != 1 for values in query.values()):
        raise ValueError("malformed pagination link")
    page = query["page"][0]
    if not page.isdecimal() or int(page) < 1 or len(page) > 12:
        raise ValueError("malformed pagination link")
    return True
