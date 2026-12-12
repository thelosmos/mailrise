"""
User accounts and roles, password hashing and login throttling.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
import typing as typ
from dataclasses import asdict, dataclass, field
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 10

_logger = logging.getLogger(__name__)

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


ROLES = ('viewer', 'editor', 'admin')
ROLE_LABELS = {
    'viewer': 'Viewer',
    'editor': 'Editor',
    'admin': 'Admin',
}
SOURCES = {
    'local': 'Password',
    'oidc': 'Single sign-on',
    'header': 'Proxy header',
}
_NAME_FORBIDDEN = set('/\\<>"\'`')


def role_at_least(role: typ.Optional[str], needed: str) -> bool:
    """True if `role` grants at least what `needed` does."""
    if role not in ROLES:
        return False
    return ROLES.index(role) >= ROLES.index(needed)


def check_username(name: str) -> None:
    """Raise ValueError if a user name is not usable."""
    if not name or len(name) > 128:
        raise ValueError('Enter a user name of at most 128 characters.')
    if any(c.isspace() or c in _NAME_FORBIDDEN or not c.isprintable() for c in name):
        raise ValueError('Use a user name without spaces, quotes or slashes.')


@dataclass
class User:
    """One account of the web interface.

    Attributes:
        name: The user name, also shown in the header.
        role: viewer, editor or admin.
        source: How the user signs in: local (password), oidc or header.
        role_from: "groups" when the role comes from the identity provider's
            groups at each sign-in, "manual" when an admin set it.
        disabled: Disabled users cannot sign in.
        email: The email address from single sign-on, if any.
        changed: When the password, role or status last changed; sessions
            from before it are signed out.
        created: When the account was created.
        last_login: When the user last signed in.
    """

    name: str
    role: str = 'viewer'
    source: str = 'local'
    role_from: str = 'manual'
    disabled: bool = False
    email: str = ''
    changed: int = 0
    created: int = 0
    last_login: int = 0
    hash: str = field(default='', repr=False)

    @property
    def has_password(self) -> bool:
        """True for an account that signs in with a password."""
        return self.source == 'local' and bool(self.hash)

    def to_json(self) -> dict[str, typ.Any]:
        """The stored form."""
        data = asdict(self)
        data.pop('name')
        if not data['hash']:
            data.pop('hash')
        return data

    @classmethod
    def from_json(cls, name: str, data: dict[str, typ.Any]) -> User:
        """Read a stored user, ignoring unknown keys."""
        known = {f for f in cls.__dataclass_fields__}  # pylint: disable=no-member
        values = {k: v for k, v in data.items() if k in known and k != 'name'}
        user = cls(name=name, **values)
        if user.role not in ROLES:
            user.role = 'viewer'
        return user


class UserStore:
    """The accounts of the web interface, kept in users.json in the data
    folder. Passwords are stored as Argon2 hashes."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / 'users.json'
        self.legacy_path = data_dir / 'admin.json'
        self.setup_token_path = data_dir / 'setup-token'
        self._lock = threading.RLock()
        self._migrate()

    def _migrate(self) -> None:
        """Turn the single admin account of earlier versions into the first
        user, with the admin role."""
        if self.path.exists() or not self.legacy_path.exists():
            return
        data = json.loads(self.legacy_path.read_text(encoding='utf-8'))
        now = int(time.time())
        user = User(
            name=str(data.get('username', 'admin')),
            role='admin',
            hash=str(data.get('hash', '')),
            changed=int(data.get('changed', 0)),
            created=int(data.get('changed', now)),
        )
        self._save({user.name: user})
        self.legacy_path.replace(self.legacy_path.with_suffix('.json.migrated'))
        _logger.info('Moved admin account "%s" to users.json', user.name)

    def _load(self) -> dict[str, User]:
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding='utf-8'))
        users = data.get('users', {}) if isinstance(data, dict) else {}
        return {
            str(name): User.from_json(str(name), value)
            for name, value in users.items()
            if isinstance(value, dict)
        }

    def _save(self, users: dict[str, User]) -> None:
        data = {'version': 1, 'users': {n: u.to_json() for n, u in users.items()}}
        _write_private(self.path, json.dumps(data, indent=1))

    def configured(self) -> bool:
        """True once any account exists."""
        with self._lock:
            return bool(self._load())

    def all(self) -> list[User]:
        """Every account, sorted by name."""
        with self._lock:
            return sorted(self._load().values(), key=lambda u: u.name.casefold())

    def get(self, name: str) -> typ.Optional[User]:
        """The account with this name, if there is one."""
        with self._lock:
            return self._load().get(name)

    def active_admins(self, users: typ.Optional[dict[str, User]] = None) -> int:
        """How many enabled admins there are."""
        with self._lock:
            users = users if users is not None else self._load()
            return sum(
                1 for u in users.values() if u.role == 'admin' and not u.disabled
            )

    def add_local(self, name: str, password: str, role: str) -> User:
        """Create an account that signs in with a password."""
        check_username(name)
        check_password(password)
        if role not in ROLES:
            raise ValueError('Choose a role.')
        with self._lock:
            users = self._load()
            if name in users:
                raise ValueError(f'There is already a user named "{name}".')
            now = int(time.time())
            user = User(
                name=name, role=role, hash=_hasher.hash(password), changed=now,
                created=now,
            )
            users[name] = user
            self._save(users)
        self.setup_token_path.unlink(missing_ok=True)
        return user

    def add_external(self, name: str, role: str, source: str) -> User:
        """Create a single sign-on account before its first sign-in, with a
        role chosen by an admin."""
        check_username(name)
        if role not in ROLES or source not in ('oidc', 'header'):
            raise ValueError('Choose a role and how the user signs in.')
        with self._lock:
            users = self._load()
            if name in users:
                raise ValueError(f'There is already a user named "{name}".')
            now = int(time.time())
            user = User(name=name, role=role, source=source, changed=now, created=now)
            users[name] = user
            self._save(users)
            return user

    def update(
        self,
        name: str,
        *,
        role: typ.Optional[str] = None,
        disabled: typ.Optional[bool] = None,
        password: typ.Optional[str] = None,
    ) -> User:
        """Change an account. Refuses to leave no enabled admin."""
        with self._lock:
            users = self._load()
            user = users.get(name)
            if user is None:
                raise ValueError(f'There is no user named "{name}".')
            if role is not None:
                if role not in ROLES:
                    raise ValueError('Choose a role.')
                user.role = role
                user.role_from = 'manual'
            if disabled is not None:
                user.disabled = disabled
            if password is not None:
                if user.source != 'local':
                    raise ValueError(
                        'This user signs in through single sign-on and has no '
                        'password here.'
                    )
                check_password(password)
                user.hash = _hasher.hash(password)
            if self.active_admins(users) == 0:
                raise ValueError(
                    'Keep at least one enabled admin, or nobody could manage '
                    'users and sign-in settings.'
                )
            user.changed = int(time.time())
            self._save(users)
            return user

    def delete(self, name: str) -> None:
        """Remove an account. Refuses to remove the last enabled admin."""
        with self._lock:
            users = self._load()
            if users.pop(name, None) is None:
                return
            if self.active_admins(users) == 0:
                raise ValueError('You cannot delete the last enabled admin.')
            self._save(users)

    def verify(self, name: str, password: str) -> typ.Optional[User]:
        """Check a password login. Returns the user, or None. Rehashes the
        password if the Argon2 parameters changed."""
        user = self.get(name)
        if user is None or not user.has_password:
            try:
                _hasher.verify(_DUMMY_HASH, password)
            except VerificationError:
                pass
            return None
        try:
            _hasher.verify(user.hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return None
        if user.disabled:
            return None
        if _hasher.check_needs_rehash(user.hash):
            with self._lock:
                users = self._load()
                if name in users:
                    users[name].hash = _hasher.hash(password)
                    self._save(users)
        return user

    def signed_in(self, name: str) -> None:
        """Note a successful sign-in."""
        with self._lock:
            users = self._load()
            if name in users:
                users[name].last_login = int(time.time())
                self._save(users)

    def external_login(
        self,
        name: str,
        source: str,
        role: typ.Optional[str],
        email: str = '',
    ) -> User:
        """Sign in a user that the identity provider or proxy vouched for.

        `role` is the role their groups map to, or None when no group
        matched. A new user needs a role. A known user whose role came from
        groups gets the new role, and is refused when no group matches any
        more; a role an admin set by hand is kept when no group matches.
        Raises PermissionError with a message for the user when refused.
        """
        check_username(name)
        with self._lock:
            users = self._load()
            user = users.get(name)
            now = int(time.time())
            if user is None:
                if role is None:
                    raise PermissionError(
                        f'"{name}" has no access to MsgFlock. Ask an admin to '
                        'add you to a MsgFlock group or to the Users page.'
                    )
                user = User(
                    name=name, role=role, source=source, role_from='groups',
                    changed=now, created=now,
                )
                users[name] = user
                _logger.info('Created %s user "%s" as %s', source, name, role)
            else:
                if user.source == 'local':
                    raise PermissionError(
                        f'"{name}" is a password account here, so it cannot '
                        'sign in through single sign-on. An admin can rename '
                        'or delete it.'
                    )
                if user.disabled:
                    raise PermissionError(f'The user "{name}" is disabled.')
                if role is not None:
                    if role != user.role or user.role_from != 'groups':
                        user.role = role
                        user.role_from = 'groups'
                        user.changed = now
                elif user.role_from == 'groups':
                    raise PermissionError(
                        f'"{name}" is no longer in a MsgFlock group.'
                    )
                user.source = source
            if email:
                user.email = email
            user.last_login = now
            self._save(users)
            return user

    def reset_admin(self, name: str, password: str) -> None:
        """Create or reset a local admin from the environment, as a way back
        in when nobody can sign in."""
        check_username(name)
        check_password(password)
        with self._lock:
            users = self._load()
            now = int(time.time())
            user = users.get(name) or User(name=name, created=now)
            user.source = 'local'
            user.role = 'admin'
            user.role_from = 'manual'
            user.disabled = False
            user.hash = _hasher.hash(password)
            user.changed = now
            users[name] = user
            self._save(users)
        self.setup_token_path.unlink(missing_ok=True)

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
