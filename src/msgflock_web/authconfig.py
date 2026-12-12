"""
Sign-in settings: password login, OpenID Connect single sign-on, trusted
proxy headers and the mapping of groups to roles.

Settings are kept in auth.json in the data folder and edited by admins in the
web interface. Any setting can also be set with an environment variable,
which then wins and is shown as locked in the interface.
"""

from __future__ import annotations

import ipaddress
import json
import os
import typing as typ
from dataclasses import dataclass
from pathlib import Path

from msgflock_web.auth import ROLES, _write_private


@dataclass(frozen=True)
class Option:
    """One sign-in setting.

    Attributes:
        key: The key in auth.json and the form field name.
        env: The environment variable that overrides it.
        kind: "bool", "text", "secret" or "choice".
        default: The value when neither the file nor the environment sets it.
        label: The label in the interface.
    """

    key: str
    env: str
    kind: str
    default: typ.Any
    label: str


OPTIONS: tuple[Option, ...] = (
    Option('local_login', 'MSGFLOCK_WEB_LOCAL_LOGIN', 'bool', True,
           'Allow sign-in with a password'),
    Option('oidc_enabled', 'MSGFLOCK_WEB_OIDC', 'bool', False,
           'Enable OpenID Connect single sign-on'),
    Option('oidc_name', 'MSGFLOCK_WEB_OIDC_NAME', 'text', 'single sign-on',
           'Provider name on the sign-in button'),
    Option('oidc_issuer', 'MSGFLOCK_WEB_OIDC_ISSUER', 'text', '',
           'Issuer URL'),
    Option('oidc_client_id', 'MSGFLOCK_WEB_OIDC_CLIENT_ID', 'text', '',
           'Client ID'),
    Option('oidc_client_secret', 'MSGFLOCK_WEB_OIDC_CLIENT_SECRET', 'secret', '',
           'Client secret'),
    Option('oidc_scopes', 'MSGFLOCK_WEB_OIDC_SCOPES', 'text',
           'openid profile email groups', 'Scopes'),
    Option('oidc_username_claim', 'MSGFLOCK_WEB_OIDC_USERNAME_CLAIM', 'text',
           'preferred_username', 'User name claim'),
    Option('oidc_groups_claim', 'MSGFLOCK_WEB_OIDC_GROUPS_CLAIM', 'text', 'groups',
           'Groups claim'),
    Option('oidc_redirect_url', 'MSGFLOCK_WEB_OIDC_REDIRECT_URL', 'text', '',
           'Redirect URL (leave empty to use the address in the browser)'),
    Option('header_enabled', 'MSGFLOCK_WEB_HEADER_AUTH', 'bool', False,
           'Trust user and group headers from a reverse proxy'),
    Option('header_user', 'MSGFLOCK_WEB_HEADER_USER', 'text', 'Remote-User',
           'User name header'),
    Option('header_groups', 'MSGFLOCK_WEB_HEADER_GROUPS', 'text', 'Remote-Groups',
           'Groups header'),
    Option('header_email', 'MSGFLOCK_WEB_HEADER_EMAIL', 'text', 'Remote-Email',
           'Email header'),
    Option('header_proxies', 'MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES', 'text', '',
           'Trusted proxy addresses'),
    Option('header_logout_url', 'MSGFLOCK_WEB_HEADER_LOGOUT_URL', 'text', '',
           'Sign-out URL of the proxy'),
    Option('admin_groups', 'MSGFLOCK_WEB_ADMIN_GROUPS', 'text', '',
           'Admin groups'),
    Option('editor_groups', 'MSGFLOCK_WEB_EDITOR_GROUPS', 'text', '',
           'Editor groups'),
    Option('viewer_groups', 'MSGFLOCK_WEB_VIEWER_GROUPS', 'text', '',
           'Viewer groups'),
    Option('default_role', 'MSGFLOCK_WEB_DEFAULT_ROLE', 'choice', '',
           'Role for users in none of these groups'),
)
BY_KEY = {o.key: o for o in OPTIONS}
TRUE = ('1', 'true', 'yes', 'on')
FALSE = ('0', 'false', 'no', 'off')


def _parse(option: Option, value: typ.Any) -> typ.Any:
    if option.kind == 'bool':
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in TRUE:
            return True
        if text in FALSE or text == '':
            return False
        raise ValueError(f'{option.env} must be on or off, not "{value}".')
    text = str(value).strip()
    if option.kind == 'choice' and text not in ('',) + ROLES:
        raise ValueError(f'{option.env} must be viewer, editor, admin or empty.')
    return text


def split_list(text: str) -> list[str]:
    """Split a comma- or space-separated list."""
    return [p for p in text.replace(',', ' ').split() if p]


def split_groups(text: str) -> list[str]:
    """Split a list of group names on commas and pipes. Names may contain
    spaces."""
    return [p.strip() for p in text.replace('|', ',').split(',') if p.strip()]


def parse_networks(
    text: str,
) -> list[typ.Union[ipaddress.IPv4Network, ipaddress.IPv6Network]]:
    """Parse a list of IP addresses and CIDR ranges. Raises ValueError."""
    networks = []
    for part in split_list(text):
        try:
            networks.append(ipaddress.ip_network(part, strict=False))
        except ValueError as exc:
            raise ValueError(
                f'"{part}" is not an IP address or CIDR range, such as '
                '172.18.0.0/16.'
            ) from exc
    return networks


def ip_in(address: str, networks: typ.Iterable[typ.Any]) -> bool:
    """True if `address` is in one of the networks."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in networks if ip.version == net.version)


class AuthConfig:
    """Reads and saves sign-in settings, with environment overrides."""

    def __init__(
        self, data_dir: Path, environ: typ.Optional[typ.Mapping[str, str]] = None
    ) -> None:
        self.path = data_dir / 'auth.json'
        self.environ = os.environ if environ is None else environ

    def _file(self) -> dict[str, typ.Any]:
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}

    def overridden(self, key: str) -> bool:
        """True when an environment variable sets this setting."""
        return BY_KEY[key].env in self.environ

    def get(self, key: str) -> typ.Any:
        """The effective value of a setting."""
        option = BY_KEY[key]
        if option.env in self.environ:
            return _parse(option, self.environ[option.env])
        stored = self._file()
        if key in stored:
            try:
                return _parse(option, stored[key])
            except ValueError:
                return option.default
        return option.default

    def values(self) -> dict[str, typ.Any]:
        """Every effective setting."""
        return {o.key: self.get(o.key) for o in OPTIONS}

    def env_errors(self) -> list[str]:
        """Problems with the environment variables, to show admins."""
        errors = []
        for option in OPTIONS:
            if option.env in self.environ:
                try:
                    _parse(option, self.environ[option.env])
                except ValueError as exc:
                    errors.append(str(exc))
        return errors

    def overrides(self) -> list[dict[str, str]]:
        """The settings that environment variables set, for display. Secret
        values are never included, only whether they are set."""
        shown = []
        for option in OPTIONS:
            if option.env not in self.environ:
                continue
            raw = self.environ[option.env]
            if option.kind == 'secret':
                value = 'set' if raw else 'empty'
            elif option.kind == 'bool':
                try:
                    value = 'on' if _parse(option, raw) else 'off'
                except ValueError:
                    value = f'invalid ({raw})'
            else:
                value = raw.strip() or '(empty)'
            shown.append({'env': option.env, 'label': option.label, 'value': value})
        return shown

    def save(self, form: typ.Mapping[str, typ.Any]) -> list[str]:
        """Validate and store the settings from the admin form. Settings set
        by the environment are left alone. A blank secret keeps the stored
        one. Returns error messages; nothing is saved if there are any."""
        stored = self._file()
        new = dict(stored)
        errors: list[str] = []
        for option in OPTIONS:
            if self.overridden(option.key):
                continue
            if option.kind == 'bool':
                new[option.key] = str(form.get(option.key, '')) in TRUE
                continue
            value = str(form.get(option.key, '')).strip()
            if option.kind == 'secret':
                if form.get(option.key + '_clear'):
                    new[option.key] = ''
                elif value:
                    new[option.key] = value
                continue
            try:
                new[option.key] = _parse(option, value)
            except ValueError as exc:
                errors.append(str(exc))
        merged = {o.key: o.default for o in OPTIONS}
        merged.update(new)
        for option in OPTIONS:
            if self.overridden(option.key):
                merged[option.key] = self.get(option.key)
        errors += check(merged)
        if not errors:
            _write_private(self.path, json.dumps(new, indent=1))
        return errors


def check(values: dict[str, typ.Any]) -> list[str]:
    """Check that a set of effective settings makes sense."""
    errors = []
    if values['oidc_enabled']:
        issuer = str(values['oidc_issuer'])
        if not issuer.startswith(('https://', 'http://')):
            errors.append('Enter the issuer URL of your OpenID Connect provider.')
        if not values['oidc_client_id']:
            errors.append('Enter the client ID from your OpenID Connect provider.')
        if 'openid' not in split_list(str(values['oidc_scopes'])):
            errors.append('The scopes must include "openid".')
        redirect = str(values['oidc_redirect_url'])
        if redirect and not redirect.startswith(('https://', 'http://')):
            errors.append('The redirect URL must start with https://.')
    if values['header_enabled']:
        if not values['header_user']:
            errors.append('Enter the name of the user name header.')
        try:
            if not parse_networks(str(values['header_proxies'])):
                errors.append(
                    'List the addresses of the proxies allowed to send user '
                    'headers. Without them, anyone could claim to be any user.'
                )
        except ValueError as exc:
            errors.append(str(exc))
    if not values['local_login'] and not (
        values['oidc_enabled'] or values['header_enabled']
    ):
        errors.append(
            'Turn on single sign-on or proxy headers before turning off '
            'password sign-in, or nobody could sign in.'
        )
    return errors


def map_role(
    groups: typ.Iterable[str], values: dict[str, typ.Any]
) -> typ.Optional[str]:
    """The highest role that these groups grant, or the default role, or
    None. Group names are compared without regard to case."""
    have = {g.casefold() for g in groups}
    for role in ('admin', 'editor', 'viewer'):
        wanted = {
            g.casefold() for g in split_groups(str(values[f'{role}_groups']))
        }
        if have & wanted:
            return role
    return str(values['default_role']) or None
