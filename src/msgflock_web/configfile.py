"""
Reading, editing, validating and saving MsgFlock configuration files.

The file is kept as a plain dictionary so that keys the forms don't know
about survive a round trip. `!env_var` tags are preserved as :class:`EnvVar`
values rather than being resolved.
"""

from __future__ import annotations

import io
import logging
import os
import re
import tempfile
import typing as typ
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from msgflock.simple_router import DEFAULT_DOMAIN

TLS_MODES = {
    'off': 'Off',
    'onconnect': 'TLS on connect (SMTPS)',
    'starttls': 'STARTTLS, optional',
    'starttlsrequire': 'STARTTLS, required',
}
BODY_FORMATS = ('', 'text', 'html', 'markdown')
TEMPLATE_VARS = ('subject', 'from', 'body', 'to', 'config', 'type')
DEFAULT_TITLE = '$subject ($from)'
DEFAULT_BODY = '$body'


@dataclass(frozen=True)
class EnvVar:
    """An `!env_var NAME [default]` value, kept unresolved."""

    name: str
    default: typ.Optional[str] = None

    def __str__(self) -> str:
        return f'!env_var {self.name}' + (f' {self.default}' if self.default else '')

    @staticmethod
    def parse(text: str) -> typ.Optional[EnvVar]:
        """Turn '!env_var NAME [default]' typed into a form field into an EnvVar."""
        parts = text.strip().split(maxsplit=2)
        if len(parts) < 2 or parts[0] != '!env_var':
            return None
        return EnvVar(parts[1], parts[2] if len(parts) > 2 else None)

    def placeholder(self) -> str:
        """A stand-in value used when validating without the real environment."""
        return self.default or f'env-{self.name}'


class _Loader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    pass


def _env_constructor(loader: yaml.SafeLoader, node: yaml.nodes.Node) -> EnvVar:
    value = str(loader.construct_scalar(typ.cast(yaml.ScalarNode, node)))
    parts = value.split(maxsplit=1)
    return EnvVar(parts[0] if parts else '', parts[1] if len(parts) > 1 else None)


_Loader.add_constructor('!env_var', _env_constructor)


class _Dumper(yaml.SafeDumper):  # pylint: disable=too-many-ancestors
    def choose_scalar_style(self):
        # Write `!env_var NAME` rather than `!env_var 'NAME'` when possible.
        event = typ.cast(yaml.ScalarEvent, self.event)
        if event.tag == '!env_var':
            if self.analysis is None:
                self.analysis = self.analyze_scalar(event.value)
            if (
                self.analysis.allow_block_plain
                and not self.analysis.multiline
                and not self.flow_level
            ):
                return ''
        return super().choose_scalar_style()


def _env_representer(dumper: yaml.SafeDumper, data: EnvVar) -> yaml.Node:
    value = data.name + (f' {data.default}' if data.default else '')
    return dumper.represent_scalar('!env_var', value)


def _str_representer(dumper: yaml.SafeDumper, data: str) -> yaml.Node:
    style = '|' if '\n' in data else None
    return dumper.represent_scalar('tag:yaml.org,2002:str', data, style=style)


_Dumper.add_representer(EnvVar, _env_representer)
_Dumper.add_representer(str, _str_representer)


def parse_yaml(text: str) -> typ.Any:
    """Parse YAML, keeping `!env_var` tags. Uses a SafeLoader subclass, so no
    Python objects can be constructed."""
    loader = _Loader(text)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def dump_yaml(data: typ.Any) -> str:
    """Serialize to YAML, writing EnvVar values back as `!env_var` tags."""
    return yaml.dump(
        data,
        Dumper=_Dumper,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
        width=1000,
    )


def from_field(text: str) -> typ.Any:
    """Convert a form field to a config value: '!env_var X' becomes an EnvVar."""
    return EnvVar.parse(text) or text


def to_field(value: typ.Any) -> str:
    """Convert a config value to text for a form field."""
    if value is None:
        return ''
    return str(value)


# ---- Recipients ----


@dataclass
class UrlEntry:
    """One Apprise URL of a recipient.

    Attributes:
        url: The Apprise URL (or an EnvVar).
        tags: Apprise tags for this URL.
        options: Other per-URL Apprise options, kept as they were.
    """

    url: typ.Any
    tags: list[str] = field(default_factory=list)
    options: dict[str, typ.Any] = field(default_factory=dict)

    def to_yaml(self) -> typ.Any:
        """The entry as it appears in an Apprise `urls:` list."""
        opts = dict(self.options)
        if self.tags:
            opts['tag'] = ', '.join(self.tags)
        if not opts:
            return self.url
        return {self.url if isinstance(self.url, str) else str(self.url): [opts]}


MATCH_FIELDS = ('from', 'subject', 'input', 'login')
"""The `msgflock.match` conditions the recipient form edits."""


@dataclass
class Recipient:
    """A MsgFlock `configs:` entry.

    Attributes:
        key: The recipient name or `user@domain` pattern (wildcards allowed).
        urls: Apprise URLs to notify.
        title_template: Template for notification titles.
        body_template: Template for notification bodies.
        body_format: '', 'text', 'html' or 'markdown'.
        extra: Other Apprise YAML keys (version, tag, asset, include...).
        match_from: Sender address patterns this recipient is limited to.
        match_subject: Subject patterns this recipient is limited to.
        match_input: Inputs ('smtp', 'api') this recipient is limited to.
        match_login: Login or API token name patterns it is limited to.
        msgflock_extra: Other keys under `msgflock:`, kept as they were.
    """

    key: str
    urls: list[UrlEntry] = field(default_factory=list)
    title_template: str = DEFAULT_TITLE
    body_template: str = DEFAULT_BODY
    body_format: str = ''
    extra: dict[str, typ.Any] = field(default_factory=dict)
    match_from: list[str] = field(default_factory=list)
    match_subject: list[str] = field(default_factory=list)
    match_input: list[str] = field(default_factory=list)
    match_login: list[str] = field(default_factory=list)
    msgflock_extra: dict[str, typ.Any] = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, key: str, node: typ.Any) -> Recipient:
        """Read a recipient from its YAML node."""
        node = dict(node) if isinstance(node, dict) else {}
        mr_cfg = node.pop('msgflock', None) or {}
        mr_cfg = dict(mr_cfg) if isinstance(mr_cfg, dict) else {}
        match = mr_cfg.get('match')
        match = dict(match) if isinstance(match, dict) else {}
        known = ('title_template', 'body_template', 'body_format')
        mr_extra = {k: v for k, v in mr_cfg.items() if k not in known + ('match',)}
        match_extra = {k: v for k, v in match.items() if k not in MATCH_FIELDS}
        if match_extra:
            mr_extra['match'] = match_extra
        urls_node = node.pop('urls', None)
        urls: list[UrlEntry] = []
        if isinstance(urls_node, list):
            for item in urls_node:
                urls.extend(_parse_url_item(item))
        elif urls_node is not None:
            node['urls'] = urls_node  # unknown shape: keep it untouched
        return cls(
            key=str(key),
            urls=urls,
            title_template=str(mr_cfg.get('title_template', DEFAULT_TITLE)),
            body_template=str(mr_cfg.get('body_template', DEFAULT_BODY)),
            body_format=str(mr_cfg.get('body_format') or ''),
            extra=node,
            match_from=_patterns(match.get('from')),
            match_subject=_patterns(match.get('subject')),
            match_input=[p.lower() for p in _patterns(match.get('input'))],
            match_login=_patterns(match.get('login')),
            msgflock_extra=mr_extra,
        )

    def to_yaml(self) -> dict[str, typ.Any]:
        """The recipient as a YAML node."""
        node: dict[str, typ.Any] = {}
        if self.urls:
            node['urls'] = [u.to_yaml() for u in self.urls]
        for key, value in self.extra.items():
            if key not in ('urls', 'msgflock'):
                node[key] = value
            elif key == 'urls' and not self.urls:
                node[key] = value
        mr_cfg: dict[str, typ.Any] = {}
        if self.title_template != DEFAULT_TITLE:
            mr_cfg['title_template'] = self.title_template
        if self.body_template != DEFAULT_BODY:
            mr_cfg['body_template'] = self.body_template
        if self.body_format:
            mr_cfg['body_format'] = self.body_format
        match: dict[str, typ.Any] = {}
        for name, patterns in (
            ('from', self.match_from),
            ('subject', self.match_subject),
            ('input', self.match_input),
            ('login', self.match_login),
        ):
            if len(patterns) == 1:
                match[name] = patterns[0]
            elif patterns:
                match[name] = list(patterns)
        for key, value in self.msgflock_extra.items():
            if key == 'match' and isinstance(value, dict):
                match = {**value, **match}
            else:
                mr_cfg[key] = value
        if match:
            mr_cfg['match'] = match
        if mr_cfg:
            node['msgflock'] = mr_cfg
        return node

    def apprise_yaml(self) -> str:
        """The Apprise part of this recipient, as MsgFlock passes it to Apprise."""
        node = self.to_yaml()
        node.pop('msgflock', None)
        return dump_yaml(_resolve_placeholders(node))

    @property
    def address(self) -> str:
        """The email address to send to, for display."""
        return self.key if '@' in self.key else f'{self.key}@{DEFAULT_DOMAIN}'


def _patterns(node: typ.Any) -> list[str]:
    if node is None:
        return []
    if isinstance(node, list):
        return [str(p) for p in node]
    return [str(node)]


def split_patterns(text: str) -> list[str]:
    """Patterns typed one per line into a form field."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def _parse_url_item(item: typ.Any) -> list[UrlEntry]:
    if isinstance(item, (str, EnvVar)):
        return [UrlEntry(url=item)]
    if isinstance(item, dict) and len(item) == 1:
        url, opts = next(iter(item.items()))
        opt_list = opts if isinstance(opts, list) else [opts or {}]
        entries = []
        for opt in opt_list:
            opt = dict(opt) if isinstance(opt, dict) else {}
            tags = opt.pop('tag', opt.pop('tags', None))
            if isinstance(tags, str):
                tag_list = [t.strip() for t in re.split(r'[,\s]+', tags) if t.strip()]
            elif isinstance(tags, list):
                tag_list = [str(t) for t in tags]
            else:
                tag_list = []
            entries.append(UrlEntry(url=url, tags=tag_list, options=opt))
        return entries
    return [UrlEntry(url=str(item))]


# ---- The whole file ----


class MsgFlockFile:
    """An editable MsgFlock configuration document."""

    def __init__(self, data: typ.Optional[dict[str, typ.Any]] = None) -> None:
        self.data: dict[str, typ.Any] = data if data is not None else {}

    @classmethod
    def from_text(cls, text: str) -> MsgFlockFile:
        """Parse a config file. Raises ValueError if it is not a YAML mapping."""
        data = parse_yaml(text) if text.strip() else {}
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ValueError('The YAML root node is not a mapping')
        return cls(data)

    def to_text(self) -> str:
        """Serialize the config file."""
        header = '# MsgFlock configuration, edited with the MsgFlock web interface.\n'
        return header + dump_yaml(self.data)

    def _section(self, name: str) -> dict[str, typ.Any]:
        node = self.data.get(name)
        if not isinstance(node, dict):
            node = {}
        return node

    def _set_section(self, name: str, node: dict[str, typ.Any]) -> None:
        cleaned = {k: v for k, v in node.items() if v not in (None, '', {})}
        if cleaned:
            self.data[name] = cleaned
        else:
            self.data.pop(name, None)

    # Server settings
    def server(self) -> dict[str, str]:
        """Listener, TLS and SMTP settings as form field values."""
        listen = self._section('listen')
        tls = self._section('tls')
        smtp = self._section('smtp')
        mode = tls.get('mode', 'off')
        if mode is False:
            mode = 'off'
        return {
            'listen_host': to_field(listen.get('host')),
            'listen_port': to_field(listen.get('port')),
            'tls_mode': (
                str(mode).lower() if not isinstance(mode, EnvVar) else str(mode)
            ),
            'tls_certfile': to_field(tls.get('certfile')),
            'tls_keyfile': to_field(tls.get('keyfile')),
            'smtp_hostname': to_field(smtp.get('hostname')),
            'import_code': to_field(self.data.get('import_code')),
            'smtp_enabled': '' if smtp.get('enabled', True) is False else 'on',
            **self._http_fields(),
        }

    def _http_fields(self) -> dict[str, str]:
        http = self._section('http')
        listen: dict[str, typ.Any] = _sub(http, 'listen')
        tls: dict[str, typ.Any] = _sub(http, 'tls')
        enabled = bool(http) and http.get('enabled', True) is not False
        return {
            'http_enabled': 'on' if enabled else '',
            'http_host': to_field(listen.get('host')),
            'http_port': to_field(listen.get('port')),
            'http_certfile': to_field(tls.get('certfile')),
            'http_keyfile': to_field(tls.get('keyfile')),
        }

    def set_server(self, values: dict[str, str]) -> list[str]:
        """Apply server settings from a form. Returns field errors."""
        errors = []
        listen = self._section('listen')
        listen['host'] = from_field(values.get('listen_host', '').strip()) or None
        port = values.get('listen_port', '').strip()
        if port:
            env = EnvVar.parse(port)
            if env:
                listen['port'] = env
            elif port.isdigit() and 0 < int(port) < 65536:
                listen['port'] = int(port)
            else:
                errors.append('The SMTP port must be a number from 1 to 65535.')
        else:
            listen.pop('port', None)
        self._set_section('listen', listen)

        tls = self._section('tls')
        mode = values.get('tls_mode', 'off')
        if mode not in TLS_MODES:
            errors.append('Unknown TLS mode.')
            mode = 'off'
        tls['mode'] = mode
        tls['certfile'] = from_field(values.get('tls_certfile', '').strip()) or None
        tls['keyfile'] = from_field(values.get('tls_keyfile', '').strip()) or None
        if mode != 'off' and not (tls['certfile'] and tls['keyfile']):
            errors.append('TLS needs both a certificate file and a key file.')
        if mode == 'off':
            tls.pop('mode')
        self._set_section('tls', tls)

        smtp = self._section('smtp')
        smtp['hostname'] = from_field(values.get('smtp_hostname', '').strip()) or None
        self._set_section('smtp', smtp)

        if values.get('smtp_enabled'):
            smtp.pop('enabled', None)
        else:
            smtp['enabled'] = False
        self._set_section('smtp', smtp)
        errors.extend(self._set_http(values))

        code = values.get('import_code', '').strip()
        if code:
            self.data['import_code'] = from_field(code)
        else:
            self.data.pop('import_code', None)
        return errors

    def _set_http(self, values: dict[str, str]) -> list[str]:
        errors = []
        http = self._section('http')
        listen: dict[str, typ.Any] = _sub(http, 'listen')
        tls: dict[str, typ.Any] = _sub(http, 'tls')
        listen['host'] = from_field(values.get('http_host', '').strip()) or None
        port = values.get('http_port', '').strip()
        if (
            port
            and not EnvVar.parse(port)
            and not (port.isdigit() and 0 < int(port) < 65536)
        ):
            errors.append('The HTTP API port must be a number from 1 to 65535.')
        elif port:
            listen['port'] = EnvVar.parse(port) or int(port)
        else:
            listen.pop('port', None)
        tls['certfile'] = from_field(values.get('http_certfile', '').strip()) or None
        tls['keyfile'] = from_field(values.get('http_keyfile', '').strip()) or None
        if bool(tls['certfile']) != bool(tls['keyfile']):
            errors.append('HTTPS for the API needs both a certificate and a key file.')
        http['listen'] = {k: v for k, v in listen.items() if v not in (None, '')}
        http['tls'] = {k: v for k, v in tls.items() if v not in (None, '')}
        enabled = bool(values.get('http_enabled'))
        if enabled:
            http.pop('enabled', None)
        else:
            http['enabled'] = False
        cleaned = {k: v for k, v in http.items() if v not in (None, '', {})}
        if not enabled and set(cleaned) == {'enabled'}:
            cleaned = {}
        if cleaned:
            self.data['http'] = cleaned
        else:
            self.data.pop('http', None)
        return errors

    # HTTP API logins and tokens
    def _http_auth(self) -> dict[str, typ.Any]:
        auth = self._section('http').get('auth')
        return dict(auth) if isinstance(auth, dict) else {}

    def _set_http_auth(self, auth: dict[str, typ.Any]) -> None:
        http = self._section('http')
        auth = {k: v for k, v in auth.items() if v not in (None, [], {})}
        if auth:
            http['auth'] = auth
        else:
            http.pop('auth', None)
        if http:
            self.data['http'] = http
        else:
            self.data.pop('http', None)

    def http_logins(self) -> dict[str, typ.Any]:
        """HTTP API basic auth logins: user -> password (str or EnvVar)."""
        basic = self._http_auth().get('basic')
        return dict(basic) if isinstance(basic, dict) else {}

    def set_http_logins(self, logins: dict[str, typ.Any]) -> None:
        """Replace the HTTP API basic auth logins."""
        self._set_http_auth({**self._http_auth(), 'basic': logins})

    def http_tokens(self) -> dict[str, typ.Any]:
        """Bearer tokens accepted by the HTTP API: name -> token.

        Tokens written as a plain list get the names MsgFlock gives them
        (token1, token2...), so saving them back as a mapping keeps any
        `match.login` conditions working."""
        tokens = self._http_auth().get('tokens')
        if isinstance(tokens, (str, EnvVar)):
            tokens = [tokens]
        if isinstance(tokens, list):
            return {f'token{i}': t for i, t in enumerate(tokens, 1)}
        return (
            {str(k): v for k, v in tokens.items()} if isinstance(tokens, dict) else {}
        )

    def set_http_tokens(self, tokens: dict[str, typ.Any]) -> None:
        """Replace the HTTP API bearer tokens (name -> token)."""
        self._set_http_auth({**self._http_auth(), 'tokens': tokens})

    def login_names(self) -> list[tuple[str, str]]:
        """Every name `match.login` can refer to, as (name, kind) pairs."""
        names = [(str(n), 'SMTP login') for n in self.logins()]
        names += [(str(n), 'API login') for n in self.http_logins()]
        names += [(n, 'API token') for n in self.http_tokens()]
        return names

    # SMTP logins
    def logins(self) -> dict[str, typ.Any]:
        """SMTP basic auth logins: user -> password (str or EnvVar)."""
        auth = self._section('smtp').get('auth')
        basic = auth.get('basic') if isinstance(auth, dict) else None
        return dict(basic) if isinstance(basic, dict) else {}

    def set_logins(self, logins: dict[str, typ.Any]) -> None:
        """Replace the SMTP basic auth logins."""
        smtp = self._section('smtp')
        auth: dict[str, typ.Any] = (
            smtp['auth'] if isinstance(smtp.get('auth'), dict) else {}
        )
        if logins:
            auth['basic'] = logins
        else:
            auth.pop('basic', None)
        smtp['auth'] = auth
        self._set_section('smtp', smtp)

    # Recipients
    def recipients(self) -> list[Recipient]:
        """The `configs:` entries, in order."""
        configs = self.data.get('configs')
        if not isinstance(configs, dict):
            return []
        return [Recipient.from_yaml(k, v) for k, v in configs.items()]

    def set_recipients(self, recipients: list[Recipient]) -> None:
        """Replace the `configs:` entries, keeping their order."""
        self.data['configs'] = {r.key: r.to_yaml() for r in recipients}


def _sub(node: dict[str, typ.Any], key: str) -> dict[str, typ.Any]:
    value = node.get(key)
    return dict(value) if isinstance(value, dict) else {}


def _resolve_placeholders(data: typ.Any) -> typ.Any:
    if isinstance(data, EnvVar):
        return data.placeholder()
    if isinstance(data, dict):
        return {
            _resolve_placeholders(k): _resolve_placeholders(v) for k, v in data.items()
        }
    if isinstance(data, list):
        return [_resolve_placeholders(v) for v in data]
    return data


def _contains_env(data: typ.Any) -> bool:
    if isinstance(data, EnvVar):
        return True
    if isinstance(data, dict):
        return any(_contains_env(k) or _contains_env(v) for k, v in data.items())
    if isinstance(data, list):
        return any(_contains_env(v) for v in data)
    return False


# ---- Validation ----


@dataclass
class ValidationResult:
    """The outcome of checking a config file."""

    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True if the file can be saved."""
        return not self.errors


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def validate_text(text: str) -> ValidationResult:
    """Check a config file the way MsgFlock and Apprise will read it.

    Environment variables are replaced by their defaults (or placeholders),
    because this process does not share MsgFlock's environment. `import_code`
    is not executed here.
    """
    result = ValidationResult()
    try:
        doc = MsgFlockFile.from_text(text)
    except (yaml.YAMLError, ValueError) as exc:
        result.errors.append(f'The file is not valid YAML: {exc}')
        return result

    data = dict(doc.data)
    if data.get('import_code'):
        result.warnings.append(
            'import_code is set. Custom Python code is not run by the web interface, '
            'so a custom router or authenticator is not checked here.'
        )
        data.pop('import_code')
        if not data.get('configs'):
            # A custom router may handle everything; give the loader a stand-in.
            data['configs'] = {'placeholder': {'urls': ['json://localhost']}}
    if _contains_env(data):
        result.warnings.append(
            'Some values come from environment variables. They are checked with their '
            'defaults or placeholders, not the values MsgFlock will see.'
        )
    resolved = _resolve_placeholders(data)

    _check_with_msgflock(resolved, result)
    for recipient in doc.recipients():
        _check_recipient(recipient, result)
    return result


def _check_with_msgflock(data: dict[str, typ.Any], result: ValidationResult) -> None:
    # Imported lazily so that a broken Apprise install shows up as a page error.
    from msgflock.config import load_config  # pylint: disable=import-outside-toplevel

    logger = logging.getLogger('msgflock_web.validate')
    logger.propagate = False
    collector = _Collector()
    logger.addHandler(collector)
    try:
        load_config(
            logger,
            typ.cast(typ.Any, io.StringIO(yaml.safe_dump(data, sort_keys=False))),
        )
    except SystemExit:
        pass
    except Exception as exc:  # pylint: disable=broad-except
        result.errors.append(f'MsgFlock could not load this configuration: {exc}')
    finally:
        logger.removeHandler(collector)
    for record in collector.records:
        message = record.getMessage()
        if record.levelno >= logging.CRITICAL or record.levelno >= logging.ERROR:
            result.errors.append(message)
        else:
            result.warnings.append(message)


class RouteResult(typ.NamedTuple):
    """What MsgFlock would do with a test message (see `explain_route`).

    Attributes:
        steps: (recipient key, failed conditions) for every recipient whose
            address fits, in order; the last has none if it takes the message.
        error: Why the test could not run, if it couldn't.
    """

    steps: list[tuple[str, list[str]]]
    error: str = ''

    @property
    def chosen(self) -> typ.Optional[str]:
        """The recipient that would take the message, if any."""
        if self.steps and not self.steps[-1][1]:
            return self.steps[-1][0]
        return None


def explain_route(
    data: dict[str, typ.Any],
    address: str,
    source: str,
    login: str,
    sender: str,
    subject: str,
) -> RouteResult:
    """Find which recipient would take a message, using MsgFlock's own router."""
    # pylint: disable=import-outside-toplevel
    from email.message import EmailMessage as StdlibEmailMessage

    from apprise import NotifyFormat

    from msgflock.config import load_config
    from msgflock.router import EmailMessage
    from msgflock.simple_router import SimpleRouter

    address = address.strip()
    if address and '@' not in address:
        address += f'@{DEFAULT_DOMAIN}'
    logger = logging.getLogger('msgflock_web.route_test')
    logger.propagate = False
    try:
        config = load_config(
            logger,
            typ.cast(
                typ.Any,
                io.StringIO(
                    yaml.safe_dump(_resolve_placeholders(data), sort_keys=False)
                ),
            ),
        )
    except (SystemExit, Exception):  # pylint: disable=broad-except
        return RouteResult([], 'The configuration does not load; fix it first.')
    router = config.router
    if not isinstance(router, SimpleRouter):
        return RouteResult([], 'A custom router is in use; it cannot be tested here.')
    email = EmailMessage(
        email_message=StdlibEmailMessage(),
        subject=subject,
        from_=sender,
        to=[address],
        body='',
        body_format=NotifyFormat.TEXT,
        attachments=[],
    )
    try:
        steps = router.explain(address, email, source, login.strip() or None)
    except ValueError:
        return RouteResult([], f'"{address}" is not an address MsgFlock can read.')
    return RouteResult([(s.key, s.unmet) for s in steps])


def _check_recipient(recipient: Recipient, result: ValidationResult) -> None:
    import apprise  # pylint: disable=import-outside-toplevel

    if (
        not recipient.urls
        and 'urls' not in recipient.extra
        and 'include' not in recipient.extra
    ):
        result.errors.append(f'{recipient.key}: add at least one Apprise URL.')
    for entry in recipient.urls:
        if isinstance(entry.url, EnvVar):
            continue
        if apprise.Apprise.instantiate(entry.url, suppress_exceptions=True) is None:
            result.errors.append(
                f'{recipient.key}: Apprise does not recognise the URL '
                f'"{redact(entry.url)}".'
            )
    for name in (recipient.title_template, recipient.body_template):
        for var in re.findall(r'\$\{?([A-Za-z_]\w*)', name):
            if var not in TEMPLATE_VARS:
                result.warnings.append(
                    f'{recipient.key}: ${var} is not a MsgFlock template variable '
                    'and will be left as is.'
                )


def redact(url: str) -> str:
    """Hide the credentials part of a URL for display."""
    return re.sub(r'(://)([^/@]+)@', r'\1***@', str(url))


# ---- Storage ----


class ConfigStore:
    """Reads and atomically writes the config file, keeping backups."""

    def __init__(self, path: Path, backup_dir: Path, keep: int = 20) -> None:
        self.path = path
        self.backup_dir = backup_dir
        self.keep = keep

    def exists(self) -> bool:
        """True if the config file exists."""
        return self.path.exists()

    def read_text(self) -> str:
        """The current file text, or '' if there is none yet."""
        try:
            return self.path.read_text(encoding='utf-8')
        except FileNotFoundError:
            return ''

    def load(self) -> MsgFlockFile:
        """Parse the current file."""
        return MsgFlockFile.from_text(self.read_text())

    def mtime(self) -> typ.Optional[datetime]:
        """When the file was last changed."""
        try:
            return datetime.fromtimestamp(self.path.stat().st_mtime, tz=timezone.utc)
        except FileNotFoundError:
            return None

    def write_text(self, text: str) -> None:
        """Back up the current file, then replace it atomically."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        old = self.read_text()
        if old:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            backup = self.backup_dir / f'msgflock-{stamp}.conf'
            backup.write_text(old, encoding='utf-8')
            os.chmod(backup, 0o600)
            self._prune()
        mode = 0o600
        if self.path.exists():
            mode = self.path.stat().st_mode & 0o777
        try:
            fd, tmp = tempfile.mkstemp(
                dir=self.path.parent, prefix='.msgflock-', suffix='.tmp'
            )
        except OSError:
            # The folder is not writable (e.g. a single bind-mounted file).
            self._write_in_place(text)
            return
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, self.path)
        except OSError:
            if os.path.exists(tmp):
                os.unlink(tmp)
            # Replacing fails on a bind-mounted file (EBUSY); write over it.
            self._write_in_place(text)

    def _write_in_place(self, text: str) -> None:
        with open(self.path, 'w', encoding='utf-8') as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())

    def backups(self) -> list[Path]:
        """Backups, newest first."""
        if not self.backup_dir.exists():
            return []
        return sorted(self.backup_dir.glob('msgflock-*.conf'), reverse=True)

    def backup(self, name: str) -> typ.Optional[Path]:
        """Find a backup by file name, refusing anything outside the backup folder."""
        for path in self.backups():
            if path.name == name:
                return path
        return None

    def _prune(self) -> None:
        for path in self.backups()[self.keep :]:
            path.unlink(missing_ok=True)
