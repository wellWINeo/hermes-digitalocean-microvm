"""Private, bounded profile state using pinned directory-relative operations."""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import secrets
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class StateError(RuntimeError):
    """State cannot be safely read or durably updated."""


class ProfileStore:
    MAX_RECORD_BYTES = 16 * 1024
    MAX_RECORDS = 1024
    _PROFILE_FILE = "profile.json"

    def __init__(self, root: str | Path) -> None:
        requested = Path(root)
        if not requested.is_absolute() or self._under_tmp(requested):
            raise StateError("unsafe profile root")
        self.root = requested
        self._check_path(requested, create=True)
        self._dirfd = os.open(requested, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self._check_dir_fd(self._dirfd)
        if not self._exists("records"):
            try:
                os.mkdir("records", mode=0o700, dir_fd=self._dirfd)
            except FileExistsError:
                pass
        if not self._exists("locks"):
            try:
                os.mkdir("locks", mode=0o700, dir_fd=self._dirfd)
            except FileExistsError:
                pass
        self._locks_fd = os.open(
            "locks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self._dirfd
        )
        self._check_dir_fd(self._locks_fd)
        self.records_path = requested / "records"
        if not self._exists("uncertain"):
            try:
                os.mkdir("uncertain", mode=0o700, dir_fd=self._dirfd)
            except FileExistsError:
                pass
        self._uncertain_fd = os.open(
            "uncertain",
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            dir_fd=self._dirfd,
        )
        self._check_dir_fd(self._uncertain_fd)
        self._records_fd = os.open(
            "records", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self._dirfd
        )
        self._check_dir_fd(self._records_fd)
        lockfd = os.open(
            ".bootstrap.lock",
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
            dir_fd=self._dirfd,
        )
        try:
            self._check_file_fd(lockfd)
            fcntl.flock(lockfd, fcntl.LOCK_EX)
            if self._exists(self._PROFILE_FILE):
                self.identity = self._read_profile()
            else:
                self.identity = {
                    "schema_version": 1,
                    "profile_id": secrets.token_hex(16),
                    "key": secrets.token_hex(32),
                }
                self._atomic_write(
                    self._dirfd,
                    self._PROFILE_FILE,
                    self.identity,
                    self.MAX_RECORD_BYTES,
                )
            fcntl.flock(lockfd, fcntl.LOCK_UN)
        finally:
            os.close(lockfd)
        os.fsync(self._dirfd)

    @staticmethod
    def _under_tmp(path: Path) -> bool:
        absolute = Path(os.path.abspath(path))
        return absolute == Path("/tmp") or Path("/tmp") in absolute.parents

    @staticmethod
    def _check_path(path: Path, *, create: bool) -> None:
        current = Path(path.anchor)
        for part in path.parts[1:]:
            current /= part
            try:
                info = current.lstat()
            except FileNotFoundError:
                if not create:
                    raise StateError("profile path missing") from None
                try:
                    current.mkdir(mode=0o700)
                except FileExistsError:
                    pass
                info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise StateError("unsafe profile path")
            if current == path and (
                info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700
            ):
                raise StateError("unsafe profile directory")

    @staticmethod
    def _check_dir_fd(fd: int) -> None:
        info = os.fstat(fd)
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700
        ):
            raise StateError("unsafe state directory")

    @staticmethod
    def _check_file_fd(fd: int) -> None:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise StateError("unsafe state file")

    def _exists(self, name: str) -> bool:
        try:
            os.stat(name, dir_fd=self._dirfd, follow_symlinks=False)
            return True
        except FileNotFoundError:
            return False

    def _read_profile(self) -> dict[str, Any]:
        try:
            fd = os.open(
                self._PROFILE_FILE, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self._dirfd
            )
            try:
                self._check_file_fd(fd)
                data = os.read(fd, self.MAX_RECORD_BYTES + 1)
            finally:
                os.close(fd)
            value = self._parse(data)
            if (
                not isinstance(value, dict)
                or type(value.get("schema_version")) is not int
                or value["schema_version"] != 1
                or not isinstance(value.get("profile_id"), str)
                or len(value["profile_id"]) != 32
                or any(char not in "0123456789abcdef" for char in value["profile_id"])
                or not isinstance(value.get("key"), str)
                or len(value["key"]) != 64
                or any(char not in "0123456789abcdef" for char in value["key"])
            ):
                raise StateError("unsupported profile state")
            return value
        except StateError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError):
            raise StateError("invalid profile state") from None

    @classmethod
    def _parse(cls, data: bytes) -> Any:
        if len(data) > cls.MAX_RECORD_BYTES:
            raise StateError("state record too large")

        def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in items:
                if key in result:
                    raise ValueError("duplicate key")
                result[key] = value
            return result

        try:
            value = json.loads(data.decode("utf-8"), object_pairs_hook=pairs)
            if (
                not isinstance(value, dict)
                or type(value.get("schema_version")) is not int
                or value["schema_version"] != 1
            ):
                raise ValueError("schema")
            return value
        except (UnicodeError, ValueError, TypeError):
            raise StateError("invalid state record") from None

    @staticmethod
    def _atomic_write(dirfd: int, name: str, value: dict[str, Any], cap: int) -> None:
        data = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()
        if len(data) > cap:
            raise StateError("state record too large")
        temp = ".write-" + secrets.token_hex(16)
        fd = -1
        try:
            fd = os.open(
                temp,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=dirfd,
            )
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError("zero-length state write")
                view = view[written:]
            os.fsync(fd)
            os.close(fd)
            fd = -1
            os.replace(temp, name, src_dir_fd=dirfd, dst_dir_fd=dirfd)
            os.fsync(dirfd)
        except OSError:
            if fd >= 0:
                os.close(fd)
            try:
                os.unlink(temp, dir_fd=dirfd)
            except OSError:
                pass
            raise StateError("state write failed") from None

    @staticmethod
    def _record_name(key: str) -> str:
        if len(key) != 64 or any(char not in "0123456789abcdef" for char in key):
            raise StateError("invalid record key")
        return key + ".json"

    @staticmethod
    def _session_bytes(session_id: str) -> bytes:
        if not isinstance(session_id, str) or not session_id:
            raise StateError("invalid session identifier")
        try:
            encoded = session_id.encode("utf-8")
        except UnicodeEncodeError:
            raise StateError("invalid session identifier") from None
        if len(encoded) > 1024:
            raise StateError("invalid session identifier")
        return encoded

    def _derive(self, domain: bytes, value: bytes) -> str:
        key = bytes.fromhex(self.identity["key"])
        message = domain + b"\\0" + value
        return hmac.new(key, message, hashlib.sha256).hexdigest()

    def session_key(self, session_id: str) -> str:
        return self._derive(
            b"hermes-do-microvm/session/v1", self._session_bytes(session_id)
        )

    def credential_binding(self, credential: str) -> str:
        if not isinstance(credential, str) or not credential or len(credential) > 4096:
            raise StateError("invalid credential binding input")
        try:
            encoded = credential.encode("utf-8")
        except UnicodeEncodeError:
            raise StateError("invalid credential binding input") from None
        return self._derive(b"hermes-do-microvm/credential/v1", encoded)

    def binding_record(self, session_id: str, credential: str) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "profile_id": self.identity["profile_id"],
            "session_key": self.session_key(session_id),
            "credential_binding": self.credential_binding(credential),
        }

    def assert_binding(
        self, record: dict[str, Any], session_id: str, credential: str
    ) -> None:
        expected = self.binding_record(session_id, credential)
        if any(record.get(field) != value for field, value in expected.items()):
            raise StateError("ownership binding mismatch")

    def new_intent(self) -> dict[str, str]:
        nonce = secrets.token_hex(16)
        return {
            "intent_nonce": nonce,
            "name": f"hm-{nonce}",
            "profile_tag": f"hm-profile-{self.identity['profile_id']}",
            "intent_tag": f"hm-intent-{nonce}",
        }

    def read_record(self, key: str) -> dict[str, Any] | None:
        name = self._record_name(key)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self._records_fd)
        except FileNotFoundError:
            return None
        try:
            self._check_file_fd(fd)
            data = os.read(fd, self.MAX_RECORD_BYTES + 1)
        except OSError:
            raise StateError("unsafe state record") from None
        finally:
            os.close(fd)
        value = self._parse(data)
        return value

    @contextmanager
    def _profile_lock(self) -> Iterator[None]:
        fd = os.open(
            ".profile.lock",
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
            dir_fd=self._dirfd,
        )
        try:
            self._check_file_fd(fd)
            deadline = time.monotonic() + 1.0
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise StateError("profile busy") from None
                    time.sleep(min(0.01, max(0, deadline - time.monotonic())))
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    @contextmanager
    def session_lock(self, session_id: str) -> Iterator[None]:
        key = self.session_key(session_id)
        name = key + ".lock"
        with self._profile_lock():
            try:
                fd = os.open(
                    name,
                    os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=self._locks_fd,
                )
                os.close(fd)
                os.fsync(self._locks_fd)
                if len(os.listdir(self._locks_fd)) > self.MAX_RECORDS:
                    os.unlink(name, dir_fd=self._locks_fd)
                    os.fsync(self._locks_fd)
                    raise StateError("session slot limit reached")
            except FileExistsError:
                pass
            info = os.stat(name, dir_fd=self._locks_fd, follow_symlinks=False)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600
            ):
                raise StateError("unsafe session lock")
        fd = os.open(name, os.O_RDWR | os.O_NOFOLLOW, dir_fd=self._locks_fd)
        try:
            self._check_file_fd(fd)
            deadline = time.monotonic() + 1.0
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise StateError("session busy") from None
                    time.sleep(min(0.01, max(0, deadline - time.monotonic())))
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def active_count(self) -> int:
        """Count reservations conservatively without acquiring session locks."""
        with self._profile_lock():
            return self._active_count_locked()

    def _active_count_locked(self) -> int:
        entries = os.listdir(self._records_fd)
        if len(entries) > self.MAX_RECORDS:
            raise StateError("state record limit reached")
        used = 0
        for item in entries:
            if not item.endswith(".json"):
                raise StateError("unexpected state entry")
            key = item[:-5]
            uncertain = self._uncertain(key)
            record = self.read_record(key)
            if uncertain or record is None or record.get("phase") != "deleted":
                used += 1
        return used

    def reserve(self, session_id: str, record: dict[str, Any], capacity: int) -> None:
        if type(capacity) is not int or not 1 <= capacity <= 16:
            raise StateError("invalid capacity")
        key = self.session_key(session_id)
        with self._profile_lock():
            existing = self.read_record(key)
            if existing is None:
                if self._active_count_locked() >= capacity:
                    raise StateError("profile capacity reached")
            else:
                raise StateError("session reservation already exists")
            self.write_record(key, record)

    def write_record(self, key: str, record: dict[str, Any]) -> None:
        name = self._record_name(key)
        if (
            not isinstance(record, dict)
            or type(record.get("schema_version")) is not int
            or record["schema_version"] != 1
        ):
            raise StateError("unsupported state record")
        if self.read_record(key) is None:
            count = 0
            for item in os.listdir(self._records_fd):
                if not item.endswith(".json"):
                    raise StateError("unexpected state entry")
                info = os.stat(item, dir_fd=self._records_fd, follow_symlinks=False)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600
                ):
                    raise StateError("unsafe state record")
                count += 1
            if count >= self.MAX_RECORDS:
                raise StateError("state record limit reached")
        marker = key + ".pending"
        try:
            try:
                marker_fd = os.open(
                    marker,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=self._uncertain_fd,
                )
            except FileExistsError:
                marker_fd = -1
            if marker_fd >= 0:
                try:
                    self._check_file_fd(marker_fd)
                    os.fsync(marker_fd)
                finally:
                    os.close(marker_fd)
                os.fsync(self._uncertain_fd)
            self._atomic_write(self._records_fd, name, record, self.MAX_RECORD_BYTES)
        except (OSError, StateError):
            raise StateError("state write failed") from None
        try:
            os.unlink(marker, dir_fd=self._uncertain_fd)
            os.fsync(self._uncertain_fd)
        except OSError:
            # The record is durable; any surviving marker only over-reserves capacity.
            pass

    def has_uncertainty(self, key: str) -> bool:
        """Return whether a pending marker makes the record non-authoritative."""
        return self._uncertain(key)

    def confirm_cleanup_absence(self, key: str) -> None:
        """Durably remember an exact recorded-ID GET 404 before tombstone write."""
        marker = key + ".absence"
        try:
            fd = os.open(
                marker,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=self._uncertain_fd,
            )
        except FileExistsError:
            return
        except OSError:
            raise StateError("cleanup confirmation persistence failed") from None
        try:
            self._check_file_fd(fd)
            os.fsync(fd)
        except OSError:
            raise StateError("cleanup confirmation persistence failed") from None
        finally:
            os.close(fd)
        try:
            os.fsync(self._uncertain_fd)
        except OSError:
            raise StateError("cleanup confirmation persistence failed") from None

    def has_cleanup_absence(self, key: str) -> bool:
        try:
            info = os.stat(
                key + ".absence", dir_fd=self._uncertain_fd, follow_symlinks=False
            )
        except FileNotFoundError:
            return False
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise StateError("unsafe cleanup confirmation")
        return True

    def _uncertain(self, key: str) -> bool:
        try:
            info = os.stat(
                key + ".pending", dir_fd=self._uncertain_fd, follow_symlinks=False
            )
        except FileNotFoundError:
            return False
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise StateError("unsafe uncertainty marker")
        return True
