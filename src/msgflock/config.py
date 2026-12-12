"""
This is the YAML configuration parser for MsgFlock.
"""

from __future__ import annotations

import importlib.util
import os
import typing as typ
from enum import Enum
from functools import partial
from logging import Logger
from typing import NamedTuple

import yaml
from aiosmtpd.smtp import AuthenticatorType

from msgflock.basic_authenticator import BasicAuthenticator
from msgflock.router import Router
from msgflock.simple_router import load_from_yaml as load_simple_router


class ConfigFileLoader(yaml.FullLoader):  # pylint: disable=too-many-ancestors
    """Our YAML loader class, which comes with an attached logger."""
    logger: Logger

    def __init__(self, stream, logger: Logger) -> None:
        super().__init__(stream)
        self.logger = logger
        self.add_constructor('!env_var', ConfigFileLoader._env_var_constructor)

    @staticmethod
    def _env_var_constructor(loader: ConfigFileLoader, node: yaml.nodes.Node) -> str:
        """Load environment variables and embed them into the configuration YAML."""
        value = str(node.value)
        try:
            env, default = value.split(maxsplit=1)
        except ValueError:
            env, default = value, None

        if env in os.environ:
            return os.environ[env]
        if default:
            loader.logger.warning(
                'Environment variable %s not defined, using default value: %s',
                env, default)
            return default
        loader.logger.critical(
            'Environment variable %s not defined and no default value provided', env)
        raise SystemExit(1)


class TLSMode(Enum):
    """Specifies a TLS encryption operating mode."""
    OFF = 'no TLS'
    ONCONNECT = 'TLS on connect'
    STARTTLS = 'STARTTLS, optional'
    STARTTLSREQUIRE = 'STARTTLS, required'


class HttpApiConfig(NamedTuple):
    """Settings for the Apprise-API-compatible HTTP input.

    Attributes:
        host: The network address to listen on ('' for all).
        port: The network port to listen on.
        certfile: TLS certificate chain file; with keyfile, serve HTTPS.
        keyfile: TLS private key file.
        logins: HTTP basic auth logins (user -> password).
        tokens: Bearer tokens that are accepted instead of a login (name ->
            token). Tokens given as a plain list are named token1, token2...
    """
    host: str = ''
    port: int = 8000
    certfile: typ.Optional[str] = None
    keyfile: typ.Optional[str] = None
    logins: typ.Mapping[str, str] = {}
    tokens: typ.Mapping[str, str] = {}

    @property
    def auth_required(self) -> bool:
        """True if requests must authenticate."""
        return bool(self.logins or self.tokens)


class MsgFlockConfig(NamedTuple):
    """Configuration data for a MsgFlock instance.

    Attributes:
        logger: The logger, which is used to record interesting events.
        listen_host: The network address to listen on.
        listen_port: The network port to listen on.
        tls_mode: The TLS encryption mode.
        tls_certfile: The path to the TLS certificate chain file.
        tls_keyfile: The path to the TLS key file.
        smtp_hostname: The advertised SMTP server hostname.
        smtp_enabled: Whether to run the SMTP server.
        http: Settings for the Apprise API input, or None if it is off.
        senders: A list of notification targets, each with a [key, sender]
            tuple, where key contains username and domain patterns that can be
            matched by fnmatch and sender is the Sender instance itself.
    """
    logger: Logger
    listen_host: str
    listen_port: int
    tls_mode: TLSMode
    tls_certfile: typ.Optional[str]
    tls_keyfile: typ.Optional[str]
    smtp_hostname: typ.Optional[str]
    router: Router
    authenticator: typ.Optional[AuthenticatorType]
    smtp_enabled: bool = True
    http: typ.Optional[HttpApiConfig] = None


class MsgFlockImportedCode(NamedTuple):
    """The pluggable Python code for a MsgFlock instance when imported as a
    Python module. Of course, the actual result will be a module rather than
    a named tuple, but we can expect it to share these attributes.

    Attributes:
        router: The custom router, if supplied.
        authenticator: The custom authenticator, if supplied.
    """
    router: typ.Optional[Router] = None
    authenticator: typ.Optional[AuthenticatorType] = None


def load_config(logger: Logger, file: typ.TextIO) -> MsgFlockConfig:
    """Loads configuration data from a YAML file.

    Args:
        logger: The logger, which will be passed to the `MsgFlockConfig` instance.
        file: The file handle to load YAML from.

    Returns:
        The `MsgFlockConfig` instance.
    """
    yml = yaml.load(
        file, Loader=partial(ConfigFileLoader, logger=logger))  # type: ignore
    if not isinstance(yml, dict):
        logger.critical('YAML root node is not a mapping')
        raise SystemExit(1)

    yml_listen = yml.get('listen', {})

    yml_tls = yml.get('tls', {})
    # "off" is a boolean value in YAML, so it will get parsed as False.
    yml_tls_mode = (yml_tls.get('mode', False) or "off").upper()
    try:
        tls_mode = TLSMode[yml_tls_mode]
    except KeyError as exc:
        logger.critical('Invalid TLS operating mode: %s', yml_tls_mode)
        raise SystemExit(1) from exc
    tls_certfile = yml_tls.get('certfile', None)
    tls_keyfile = yml_tls.get('keyfile', None)
    if tls_mode != TLSMode.OFF and not (tls_certfile and tls_keyfile):
        logger.critical('TLS enabled, but certificate and key files not specified')
        raise SystemExit(1)

    yml_smtp = yml.get('smtp', {})

    router = None
    authenticator = None
    yml_import_path = yml.get('import_code', None)
    if yml_import_path:
        logger.info('Importing configurable Python code from: %s', yml_import_path)
        imported = _load_imported_code(logger, yml_import_path)
        if imported.router:
            logger.info('Discovered a custom router')
            router = imported.router
        if imported.authenticator:
            logger.info('Discovered a custom authenticator')
            authenticator = imported.authenticator
    if not router:
        router = load_simple_router(logger, yml.get('configs', {}))
    if not authenticator:
        authenticator = _load_authenticator(yml_smtp.get('auth', {}))

    smtp_enabled = yml_smtp.get('enabled', True)
    if not isinstance(smtp_enabled, bool):
        logger.critical('smtp.enabled must be true or false')
        raise SystemExit(1)
    http = _load_http(logger, yml.get('http'))
    if not smtp_enabled and http is None:
        logger.critical('Both the SMTP server and the HTTP API are turned off')
        raise SystemExit(1)

    return MsgFlockConfig(
        logger=logger,
        listen_host=yml_listen.get('host', ''),
        listen_port=yml_listen.get('port', 8025),
        tls_mode=tls_mode,
        tls_certfile=tls_certfile,
        tls_keyfile=tls_keyfile,
        smtp_hostname=yml_smtp.get('hostname', None),
        router=router,
        authenticator=authenticator,
        smtp_enabled=smtp_enabled,
        http=http,
    )


def _load_http(logger: Logger, node: typ.Any) -> typ.Optional[HttpApiConfig]:
    """Load the `http` section, which configures the Apprise API input."""
    if node is None:
        return None
    if not isinstance(node, dict):
        logger.critical('The http node is not a YAML mapping')
        raise SystemExit(1)
    if not node.get('enabled', True):
        return None

    listen = node.get('listen') or {}
    tls = node.get('tls') or {}
    auth = node.get('auth') or {}
    if not all(isinstance(n, dict) for n in (listen, tls, auth)):
        logger.critical('http.listen, http.tls and http.auth must be mappings')
        raise SystemExit(1)
    try:
        port = int(listen.get('port', 8000))
    except (TypeError, ValueError) as exc:
        logger.critical('Invalid HTTP API port: %s', listen.get('port'))
        raise SystemExit(1) from exc
    certfile = tls.get('certfile') or None
    keyfile = tls.get('keyfile') or None
    if bool(certfile) != bool(keyfile):
        logger.critical('HTTP API TLS needs both a certificate file and a key file')
        raise SystemExit(1)
    basic = auth.get('basic') or {}
    tokens = auth.get('tokens') or []
    if isinstance(tokens, str):
        tokens = [tokens]
    if isinstance(tokens, list):
        tokens = {f'token{i}': t for i, t in enumerate(tokens, 1)}
    if not isinstance(basic, dict) or not isinstance(tokens, dict):
        logger.critical(
            'http.auth.basic must be a mapping and http.auth.tokens a list or a'
            ' mapping of names to tokens'
        )
        raise SystemExit(1)
    return HttpApiConfig(
        host=str(listen.get('host', '') or ''),
        port=port,
        certfile=certfile,
        keyfile=keyfile,
        logins={str(u): str(p) for u, p in basic.items()},
        tokens={str(n): str(t) for n, t in tokens.items() if t},
    )


def _load_imported_code(logger: Logger, file_path: str) -> MsgFlockImportedCode:
    spec = importlib.util.spec_from_file_location(
        os.path.basename(file_path), file_path)
    if not (spec and spec.loader):
        logger.critical(
            'Nonexistent path or invalid Python when importing code from: %s',
            file_path)
        raise SystemExit(1)

    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # pylint: disable=broad-except
        logger.critical(
            'Exception when importing code from: %s', file_path, exc_info=True)
        raise SystemExit(1) from exc

    return typ.cast(MsgFlockImportedCode, module)


def _load_authenticator(config: dict[str, typ.Any]) -> typ.Optional[AuthenticatorType]:
    if 'basic' in config and isinstance(config['basic'], dict):
        logins = {str(username): str(password)
                  for username, password in config['basic'].items()}
        return typ.cast(AuthenticatorType, BasicAuthenticator(logins=logins))

    return None
