"""
The list of notification services that the installed Apprise supports, in a
form the URL builder can use.
"""

from __future__ import annotations

import ast
import typing as typ
from functools import lru_cache

# Arguments every service accepts; the builder lists them separately.
_COMMON_ARGS = {
    'verify',
    'rto',
    'cto',
    'overflow',
    'format',
    'emojis',
    'store',
    'tz',
    'retry',
    'wait',
    'optional',
    'cto',
    'redirect',
}


def _values(raw: typ.Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        # Apprise sometimes renders sets as "frozenset({...})".
        text = raw.strip()
        if text.startswith('frozenset(') and text.endswith(')'):
            text = text[len('frozenset(') : -1]
        try:
            parsed = ast.literal_eval(text)
        except (ValueError, SyntaxError):
            return [raw]
        raw = parsed
    try:
        return sorted(str(v) for v in raw)
    except TypeError:
        return [str(raw)]


def _field(key: str, spec: dict[str, typ.Any]) -> dict[str, typ.Any]:
    return {
        'key': key,
        'name': str(spec.get('name', key)),
        'type': str(spec.get('type', 'string')),
        'required': bool(spec.get('required', False)),
        'private': bool(spec.get('private', False)),
        'values': _values(spec.get('values')),
        'default': None if spec.get('default') is None else str(spec.get('default')),
        'delim': list(spec.get('delim', []) or []),
    }


@lru_cache(maxsize=1)
def services() -> list[dict[str, typ.Any]]:
    """Every enabled Apprise service, sorted by name."""
    import apprise  # pylint: disable=import-outside-toplevel

    details = apprise.Apprise().details(show_requirements=True, show_disabled=False)
    out: list[dict[str, typ.Any]] = []
    for schema in details.get('schemas', []):
        if not schema.get('enabled', True):
            continue
        info = schema.get('details', {})
        tokens = {
            k: v
            for k, v in info.get('tokens', {}).items()
            if isinstance(v, dict) and 'alias_of' not in v
        }
        args = {
            k: v
            for k, v in info.get('args', {}).items()
            if isinstance(v, dict) and 'alias_of' not in v
        }
        protocols = list(schema.get('protocols') or ()) + list(
            schema.get('secure_protocols') or ()
        )
        out.append(
            {
                'id': (
                    protocols[0] if protocols else str(schema.get('service_name'))
                ).lower(),
                'name': str(schema.get('service_name')),
                'service_url': schema.get('service_url') or '',
                'setup_url': schema.get('setup_url') or '',
                'protocols': [str(p) for p in protocols],
                'attachments': bool(schema.get('attachment_support', False)),
                'templates': [str(t) for t in info.get('templates', [])],
                'tokens': [_field(k, v) for k, v in tokens.items()],
                'args': [
                    _field(k, v) for k, v in args.items() if k not in _COMMON_ARGS
                ],
                'common_args': [
                    _field(k, v) for k, v in args.items() if k in _COMMON_ARGS
                ],
            }
        )
    out.sort(key=lambda s: str(s['name']).lower())
    return out


def apprise_version() -> str:
    """The installed Apprise version."""
    import apprise  # pylint: disable=import-outside-toplevel

    return str(getattr(apprise, '__version__', 'unknown'))
