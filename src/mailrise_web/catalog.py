"""
The list of notification services that the installed Apprise supports, in a
form the URL builder can use.
"""

from __future__ import annotations

import ast
import re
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
        'name': str(spec.get('name', key)).strip(),
        'type': str(spec.get('type', 'string')),
        'required': bool(spec.get('required', False)),
        'private': bool(spec.get('private', False)),
        'values': _values(spec.get('values')),
        'default': None if spec.get('default') is None else str(spec.get('default')),
        'delim': list(spec.get('delim', []) or []),
        'map_to': str(spec.get('map_to', key)),
        'prefix': str(spec.get('prefix', '') or ''),
        'min': spec.get('min'),
        'max': spec.get('max'),
    }


def _group_members(tokens: dict[str, typ.Any]) -> dict[str, str]:
    """Tokens that are only parts of a list token (e.g. one target), mapped to
    the list token that holds them."""
    members: dict[str, str] = {}
    for key, spec in tokens.items():
        group = spec.get('group')
        if group:
            members.update((member, key) for member in _values(group))
    return members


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
        members = _group_members(tokens)
        kwargs = {
            k: v for k, v in (info.get('kwargs') or {}).items() if isinstance(v, dict)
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
                'secure_protocols': [
                    str(p) for p in schema.get('secure_protocols') or ()
                ],
                'category': str(schema.get('category') or ''),
                'tokens': [_field(k, v) for k, v in tokens.items() if k not in members],
                # A URL form may name a part (ntfy://{topic}) that the form
                # fills through its list token ({targets}).
                'parts': members,
                'kwargs': [_field(k, v) for k, v in kwargs.items()],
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


def service_for(schema: str) -> typ.Optional[dict[str, typ.Any]]:
    """The catalog entry for a URL schema, such as 'discord'."""
    schema = schema.lower()
    return next((s for s in services() if schema in s['protocols']), None)


def _plugin(schema: str) -> typ.Any:
    import apprise  # pylint: disable=import-outside-toplevel

    manager = getattr(apprise, 'N_MGR', None)
    if manager is None:
        # pylint: disable-next=import-outside-toplevel
        from apprise.manager_plugins import NotificationManager

        manager = NotificationManager()
    return manager[schema.lower()]


def _text(value: typ.Any) -> typ.Any:
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    return '' if value is None else str(value)


def parse_url(url: str) -> dict[str, typ.Any]:
    """Split an Apprise URL into the fields of its service's form.

    Returns {'service': id, 'schema', 'tokens': {key: value}, 'args': {key:
    value}, 'kwargs': {key: {name: value}}}. Raises ValueError if Apprise
    can't read the URL.
    """
    schema = url.split('://', 1)[0].lower() if '://' in url else ''
    entry = service_for(schema) if schema else None
    if entry is None:
        raise ValueError('Apprise does not know this kind of URL.')
    try:
        results = _plugin(schema).parse_url(url)
    except Exception as exc:  # pylint: disable=broad-except
        raise ValueError(f'Apprise could not read this URL: {exc}') from exc
    if not results:
        raise ValueError('Apprise could not read this URL.')
    tokens: dict[str, typ.Any] = {}
    for token in entry['tokens']:
        if token['key'] == 'schema':
            tokens['schema'] = schema
            continue
        value = results.get(token['map_to'], results.get(token['key']))
        if value not in (None, '', [], {}):
            tokens[token['key']] = _text(value)
    qsd = {str(k).lower(): v for k, v in (results.get('qsd') or {}).items()}
    args = {}
    for arg in entry['args'] + entry['common_args']:
        if arg['key'].lower() in qsd:
            args[arg['key']] = str(qsd[arg['key'].lower()])
    kwargs = {}
    for kwarg in entry['kwargs']:
        values = results.get(f"qsd{kwarg['prefix']}") or {}
        if values:
            kwargs[kwarg['key']] = {str(k): str(v) for k, v in values.items()}
    return {
        'service': entry['id'],
        'schema': schema,
        'tokens': tokens,
        'args': args,
        'kwargs': kwargs,
    }


def _convert(spec: dict[str, typ.Any], value: typ.Any) -> typ.Any:
    kind = spec['type']
    if kind.startswith('list'):
        if isinstance(value, str):
            value = [v for v in re.split(r'[\n,]+', value)]
        return [str(v).strip() for v in value if str(v).strip()]
    value = str(value).strip()
    if kind.startswith('bool'):
        return value.lower() in ('yes', 'true', '1', 'on')
    if kind.startswith('int'):
        return int(value)
    if kind.startswith('float'):
        return float(value)
    return value


def build_url(
    schema: str,
    tokens: dict[str, typ.Any],
    args: dict[str, typ.Any],
    kwargs: typ.Optional[dict[str, dict[str, str]]] = None,
) -> str:
    """Make an Apprise URL from form fields, using the service's own code, so
    the URL is always one Apprise reads back the same way. Raises ValueError
    with a reason if the fields don't make a valid notification target."""
    schema = schema.lower()
    entry = service_for(schema)
    if entry is None:
        raise ValueError('Unknown service.')
    plugin = _plugin(schema)
    params: dict[str, typ.Any] = {
        'schema': schema,
        'secure': schema in entry['secure_protocols'],
    }
    filled = set()
    for token in entry['tokens']:
        if token['key'] == 'schema':
            continue
        value = tokens.get(token['key'])
        if value in (None, '', []):
            continue
        try:
            params[token['map_to']] = _convert(token, value)
        except ValueError as exc:
            raise ValueError(f"{token['name']}: {exc}") from exc
        filled.add(token['key'])
    _check_template(entry, filled)
    chosen = {}
    for arg in entry['args'] + entry['common_args']:
        value = args.get(arg['key'])
        if value in (None, ''):
            continue
        try:
            params[arg['map_to']] = _convert(arg, value)
        except ValueError as exc:
            raise ValueError(f"{arg['name']}: {exc}") from exc
        chosen[arg['key'].lower()] = True
    for kwarg in entry['kwargs']:
        values = (kwargs or {}).get(kwarg['key'])
        if values:
            params[kwarg['map_to']] = dict(values)
    try:
        instance = plugin(**params)
        url = str(instance.url(privacy=False))
    except TypeError as exc:
        match = re.search(r"argument: '(\w+)'", str(exc))
        if match:
            names = [
                f['name']
                for f in entry['tokens'] + entry['args']
                if f['map_to'] == match.group(1)
            ] or [match.group(1)]
            raise ValueError(f'Fill in: {names[0]}.') from exc
        raise ValueError(str(exc)) from exc
    except Exception as exc:  # pylint: disable=broad-except
        raise ValueError(str(exc) or exc.__class__.__name__) from exc
    return _shorten(plugin, url, chosen)


def _template_tokens(template: str) -> set[str]:
    return set(re.findall(r'\{(\w+)\}', template)) - {'schema'}


def _check_template(entry: dict[str, typ.Any], filled: set[str]) -> None:
    """Require the fields of at least one of the service's URL forms."""
    parts = entry.get('parts', {})
    templates = [
        {parts.get(k, k) for k in _template_tokens(t)} for t in entry['templates']
    ]
    if not templates or any(t <= filled for t in templates):
        return
    names = {t['key']: t['name'] for t in entry['tokens']}
    closest = min(templates, key=lambda t: len(t - filled)) if filled else templates[0]
    raise ValueError(
        'Fill in: ' + ', '.join(names.get(k, k) for k in sorted(closest - filled)) + '.'
    )


def _canonical(plugin: typ.Any, url: str) -> typ.Optional[str]:
    try:
        results = plugin.parse_url(url)
        return str(plugin(**results).url(privacy=False)) if results else None
    except Exception:  # pylint: disable=broad-except
        return None


def _shorten(plugin: typ.Any, url: str, chosen: dict[str, bool]) -> str:
    """Drop query options the user didn't set, as long as Apprise reads the
    shorter URL exactly the same way."""
    from urllib.parse import (
        parse_qsl,
        urlencode,
    )  # pylint: disable=import-outside-toplevel

    base, sep, query = url.partition('?')
    if not sep:
        return url
    target = _canonical(plugin, url)
    if target is None:
        return url
    kept = parse_qsl(query, keep_blank_values=True)
    for item in list(kept):
        if chosen.get(item[0].lower()):
            continue
        trial = [k for k in kept if k != item]
        candidate = base + ('?' + urlencode(trial, safe='+,@:/') if trial else '')
        if _canonical(plugin, candidate) == target:
            kept = trial
    return base + ('?' + urlencode(kept, safe='+,@:/') if kept else '')
