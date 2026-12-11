"""
Admin login storage, password hashing and login throttling.
"""

from __future__ import annotations

import json
import os
import secrets
import time
import typing as typ
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 10

_hasher = PasswordHasher()
# Verified against when the user name is unknown, so timing doesn't reveal it.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as file:
        file.write(text)
    os.replace(tmp, path)


def secret_key(data_dir: Path) -> str:
    """The key that signs session cookies, created on first use."""
    path = data_dir / 'session.key'
    if not path.exists():
        _write_private(path, secrets.token_urlsafe(48))
    return path.read_text(encoding='utf-8').strip()


class AdminStore:
    """The admin account, kept as an Argon2 hash in the data folder."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / 'admin.json'
        self.setup_token_path = data_dir / 'setup-token'

    def configured(self) -> bool:
        """True once an admin account exists."""
        return self.path.exists()

    def _read(self) -> dict[str, typ.Any]:
        return json.loads(self.path.read_text(encoding='utf-8'))

    @property
    def username(self) -> str:
        """The admin user name."""
        return str(self._read().get('username', 'admin'))

    def set(self, username: str, password: str) -> None:
        """Create or replace the admin account."""
        check_password(password)
        data = {
            'username': username,
            'hash': _hasher.hash(password),
            'changed': int(time.time()),
        }
        _write_private(self.path, json.dumps(data))
        self.setup_token_path.unlink(missing_ok=True)

    def verify(self, username: str, password: str) -> bool:
        """Check a login. Rehashes the password if Argon2 parameters changed."""
        if not self.configured():
            return False
        data = self._read()
        stored = str(data.get('hash', ''))
        if not secrets.compare_digest(username, str(data.get('username', ''))):
            try:
                _hasher.verify(_DUMMY_HASH, password)
            except VerificationError:
                pass
            return False
        try:
            _hasher.verify(stored, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
        if _hasher.check_needs_rehash(stored):
            data['hash'] = _hasher.hash(password)
            _write_private(self.path, json.dumps(data))
        return True

    def changed_at(self) -> int:
        """When the password last changed, so older sessions can be revoked."""
        if not self.configured():
            return 0
        return int(self._read().get('changed', 0))

    def setup_token(self) -> str:
        """A one-time token needed to create the first admin account. It is
        printed to the log, so only someone with access to the server can
        finish setup."""
        if not self.setup_token_path.exists():
            _write_private(self.setup_token_path, secrets.token_urlsafe(18))
        return self.setup_token_path.read_text(encoding='utf-8').strip()


def check_password(password: str) -> None:
    """Raise ValueError if a new password is too weak."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f'Use at least {MIN_PASSWORD_LENGTH} characters.')


class Throttle:
    """Limits failed logins per client address."""

    def __init__(
        self, max_failures: int = 5, window: float = 300.0, lockout: float = 300.0
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self.lockout = lockout
        self._failures: dict[str, list[float]] = {}
        self._locked: dict[str, float] = {}

    def locked_for(self, client: str) -> float:
        """Seconds until this client may try again (0 if not locked)."""
        until = self._locked.get(client, 0.0)
        remaining = until - time.monotonic()
        if remaining <= 0:
            self._locked.pop(client, None)
            return 0.0
        return remaining

    def failure(self, client: str) -> None:
        """Record a failed attempt."""
        now = time.monotonic()
        recent = [t for t in self._failures.get(client, []) if now - t < self.window]
        recent.append(now)
        self._failures[client] = recent
        if len(recent) >= self.max_failures:
            self._locked[client] = now + self.lockout
            self._failures.pop(client, None)
        if len(self._failures) > 10000:
            self._failures.clear()

    def success(self, client: str) -> None:
        """Forget failures after a good login."""
        self._failures.pop(client, None)
