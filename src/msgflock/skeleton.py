"""
This is the entry point for the `msgflock` command-line program.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import ssl
import sys
import typing as typ
from asyncio.events import new_event_loop
from functools import partial
from pathlib import Path

from aiosmtpd.controller import UnthreadedController, SMTP

from msgflock import __version__
from msgflock.config import MsgFlockConfig, TLSMode, load_config
from msgflock.smtp import AppriseHandler

__author__ = "Ryan Young"
__copyright__ = "Ryan Young"
__license__ = "MIT"

_logger = logging.getLogger(__name__)


# ---- Python API ----
# The functions defined in this section can be imported by users in their
# Python scripts/interactive interpreter, e.g. via
# `from msgflock.skeleton import fib`,
# when using this Python module as a library.


# ---- CLI ----
# The functions defined in this section are wrappers around the main Python
# API allowing them to be called directly from the terminal as a CLI
# executable/script.


def parse_args(args: list[str]) -> argparse.Namespace:
    """Parse command line parameters.

    Args:
      args (List[str]): command line parameters as list of strings
          (for example  ``["--help"]``).

    Returns:
      :obj:`argparse.Namespace`: command line parameters namespace.
    """
    parser = argparse.ArgumentParser(
        description="An SMTP gateway for Apprise notifications")
    parser.add_argument(
        "--version",
        action="version",
        version=f"msgflock {__version__}"
    )
    parser.add_argument(
        dest="config",
        help="path to configuration file",
        metavar="CONFIG"
    )
    parser.add_argument(
        "--web",
        help="also serve the configuration web interface (or set MSGFLOCK_WEB=1)",
        action="store_true",
    )
    parser.add_argument(
        "--no-reload",
        dest="reload",
        help="do not reload the configuration file when it changes",
        action="store_false",
    )
    parser.add_argument(
        "--reload-interval",
        dest="reload_interval",
        help="seconds between checks for configuration file changes (default: 2)",
        type=float,
        default=2.0,
    )
    parser.add_argument(
        "-v",
        "--verbose",
        dest="loglevel",
        help="set loglevel to INFO",
        action="store_const",
        const=logging.INFO,
    )
    parser.add_argument(
        "-vv",
        "--very-verbose",
        dest="loglevel",
        help="set loglevel to DEBUG",
        action="store_const",
        const=logging.DEBUG,
    )
    return parser.parse_args(args)


def setup_logging(loglevel: int) -> None:
    """Setup basic logging.

    Args:
      loglevel (int): Minimum loglevel for emitting messages.
    """
    logformat = "[%(asctime)s] %(levelname)s:%(name)s:%(message)s"
    logging.basicConfig(
        level=loglevel, stream=sys.stdout, format=logformat, datefmt="%Y-%m-%d %H:%M:%S"
    )


def warn_old_env_vars() -> None:
    """Point out MAILRISE_* variables, which MsgFlock 2.0 no longer reads."""
    old = sorted(name for name in os.environ if name.startswith('MAILRISE_'))
    for name in old:
        _logger.warning('Ignoring %s: since the rename to MsgFlock it is called '
                        '%s', name, 'MSGFLOCK_' + name[len('MAILRISE_'):])


def _env_flag(name: str) -> bool:
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes', 'on')


def make_controller(config: MsgFlockConfig, eloop: asyncio.AbstractEventLoop) \
        -> UnthreadedController:
    """Create the SMTP listener for a configuration."""
    tls: typ.Optional[ssl.SSLContext] = None
    tls_mode = config.tls_mode
    if tls_mode != TLSMode.OFF:
        assert isinstance(config.tls_certfile, str)
        assert isinstance(config.tls_keyfile, str)
        tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        tls.load_cert_chain(config.tls_certfile, keyfile=config.tls_keyfile)
        _logger.info('TLS enabled and successfully initialized')
    tls_onconnect = tls if tls_mode == TLSMode.ONCONNECT else None
    tls_starttls = \
        tls if tls_mode in (TLSMode.STARTTLS, TLSMode.STARTTLSREQUIRE) else None

    # Disable the maximum line limit before instantiating any SMTP classes.
    SMTP.line_length_limit = 2**16

    makecon = partial(
        UnthreadedController,
        AppriseHandler(config=config),
        authenticator=config.authenticator,
        auth_required=config.authenticator is not None,
        # We assume that if you've enabled STARTTLS, you'll want to require it.
        auth_require_tls=tls_starttls is not None,
        hostname=config.listen_host,
        port=config.listen_port,
        server_hostname=config.smtp_hostname,
        decode_data=False,
        ident=f'MsgFlock {__version__}',
        tls_context=tls_starttls,
        ssl_context=tls_onconnect,
        require_starttls=tls_mode == TLSMode.STARTTLSREQUIRE
    )
    _logger.debug(
        'Arguments for aiosmtpd: %s',
        ', '.join(f'{kw}={makecon.keywords[kw]}'
                  for kw in ('authenticator', 'auth_required', 'auth_require_tls',
                             'tls_context', 'ssl_context', 'require_starttls')))
    return makecon(loop=eloop)


def begin_controller(controller: UnthreadedController) -> None:
    """Start listening, whether or not the event loop is already running."""
    loop = controller.loop
    if not loop.is_running():
        controller.begin()
        return

    async def _begin() -> None:
        try:
            # pylint: disable-next=protected-access
            controller.server_coro = controller._create_server()
            controller.server = await controller.server_coro
        except OSError:
            _logger.exception('Could not start the SMTP server')
    loop.create_task(_begin())


def _load_initial(path: str, tolerate_errors: bool) -> typ.Optional[MsgFlockConfig]:
    try:
        if path == '-':
            return load_config(_logger, typ.cast(typ.Any, sys.stdin))
        with open(path, 'r', encoding='utf-8') as file:
            return load_config(_logger, file)
    except (OSError, SystemExit) as exc:
        if not tolerate_errors:
            if isinstance(exc, OSError):
                _logger.critical('Cannot read configuration file %s: %s', path, exc)
                raise SystemExit(1) from exc
            raise
        _logger.warning('No usable configuration at %s yet. The SMTP server will '
                        'start once a valid configuration is saved from the web '
                        'interface.', path)
        return None


class Listeners:
    """The inputs MsgFlock serves: the SMTP server and the HTTP API."""

    def __init__(self, eloop: asyncio.AbstractEventLoop,
                 get_config: typ.Callable[[], typ.Optional[MsgFlockConfig]]) -> None:
        self.eloop = eloop
        self.get_config = get_config
        self.smtp: typ.Optional[UnthreadedController] = None
        self.http: typ.Any = None

    def start(self, config: MsgFlockConfig) -> typ.Optional[UnthreadedController]:
        """Start the inputs this configuration turns on. Returns the SMTP
        controller, if any."""
        if config.smtp_enabled:
            self.smtp = make_controller(config, self.eloop)
            begin_controller(self.smtp)
            _logger.info('SMTP server listening on %s:%d',
                         config.listen_host or '0.0.0.0', config.listen_port)
        else:
            _logger.info('The SMTP server is turned off')
        if config.http is not None:
            try:
                # pylint: disable=import-outside-toplevel
                from msgflock.http_api import start_api
            except ImportError as exc:
                _logger.critical('The HTTP API needs extra packages. Install them '
                                 'with: pip install "msgflock[web]" (%s)', exc)
                raise SystemExit(1) from exc
            self.http = start_api(self.eloop, config.http, self.get_config)
            _logger.info('Apprise API listening on %s://%s:%d',
                         'https' if config.http.certfile else 'http',
                         config.http.host or '0.0.0.0', config.http.port)
        return self.smtp

    def stop(self) -> None:
        """Stop listening."""
        if self.smtp is not None and self.smtp.server is not None:
            self.smtp.end()
        if self.http is not None:
            self.http.should_exit = True


def main(args: list[str]) -> None:
    """Loads the configuration specified on the command-line and starts the
    SMTP server and/or HTTP API.

    Args:
      args (List[str]): command line parameters as list of strings
          (for example  ``["--verbose", "42"]``).
    """
    pargs = parse_args(args)
    web = pargs.web or _env_flag('MSGFLOCK_WEB')
    # The web interface prints its setup token at INFO/WARNING level.
    setup_logging(pargs.loglevel or (logging.INFO if web else logging.WARNING))
    warn_old_env_vars()

    config = _load_initial(pargs.config, tolerate_errors=web)
    eloop = new_event_loop()
    asyncio.set_event_loop(eloop)

    reloader: typ.Optional[ConfigReloader] = None

    def current_config() -> typ.Optional[MsgFlockConfig]:
        return reloader.config if reloader is not None else config

    listeners = Listeners(eloop, current_config)
    controller = listeners.start(config) if config else None

    if (pargs.reload or web) and pargs.config != '-':
        reloader = ConfigReloader(pargs.config, controller, config,
                                  start=listeners.start)
        try:
            eloop.add_signal_handler(signal.SIGHUP, reloader.reload)
        except (NotImplementedError, AttributeError):
            pass
        if pargs.reload:
            reloader.watch(eloop, pargs.reload_interval)
            _logger.info('Watching %s for changes', pargs.config)

    web_server = None
    if web:
        try:
            # pylint: disable=import-outside-toplevel
            from msgflock_web.server import start_embedded
            from msgflock_web.settings import Settings
        except ImportError as exc:
            _logger.critical('The web interface is not installed. Install it with: '
                             'pip install "msgflock[web]" (%s)', exc)
            raise SystemExit(1) from exc
        settings = Settings.from_env()
        settings = Settings(**{**settings.__dict__,
                               'config_path': Path(os.path.abspath(pargs.config))})
        assert reloader is not None
        if settings.activity_path is not None:
            # pylint: disable-next=import-outside-toplevel
            from msgflock import activity
            try:
                activity.configure(activity.open_log(settings.activity_path))
            except Exception:  # pylint: disable=broad-except
                _logger.exception('Could not open the message log at %s',
                                  settings.activity_path)
        web_server = start_embedded(eloop, settings, on_saved=reloader.reload)

    def clean_exit():
        _logger.info('Caught exit signal...')
        listeners.stop()
        if web_server is not None:
            web_server.should_exit = True
        if web_server is not None or listeners.http is not None:
            eloop.call_later(1.0, eloop.stop)
        else:
            eloop.stop()

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            eloop.add_signal_handler(sig, clean_exit)
    except NotImplementedError:
        # add_signal_handler() is exclusive to Unix. No big deal if we can't set
        # up a handler.
        pass

    eloop.run_forever()


# Settings that are bound when the SMTP listener starts. Changing any of these
# requires restarting MsgFlock.
_RESTART_FIELDS = ('listen_host', 'listen_port', 'tls_mode', 'tls_certfile',
                   'tls_keyfile', 'smtp_hostname', 'smtp_enabled')


def _http_listener(config: MsgFlockConfig) -> typ.Any:
    """The HTTP API settings that need a restart (logins and tokens don't)."""
    http = config.http
    if http is None:
        return None
    return (http.host, http.port, http.certfile, http.keyfile)


class ConfigReloader:
    """Reloads the configuration file when it changes and applies the new
    recipients and SMTP logins to a running controller.

    Each new SMTP connection picks up the handler and authenticator that were
    current when it was opened. Listener settings (address, port, TLS and the
    advertised hostname) cannot change without a restart; a warning is logged
    when they do.
    """

    def __init__(self, path: str, controller: typ.Any,
                 config: typ.Optional[MsgFlockConfig],
                 start: typ.Optional[typ.Callable[[MsgFlockConfig], typ.Any]] = None) \
            -> None:
        self.path = path
        self.controller = controller
        self.config = config
        self.start = start
        self._stamp = self._file_stamp()

    def _file_stamp(self) -> typ.Optional[tuple[int, int, int]]:
        try:
            stat = os.stat(self.path)
        except OSError:
            return None
        return (stat.st_ino, stat.st_mtime_ns, stat.st_size)

    def check(self) -> bool:
        """Reload if the file changed since the last check. Returns True if a
        new configuration was applied."""
        stamp = self._file_stamp()
        if stamp is None or stamp == self._stamp:
            return False
        self._stamp = stamp
        return self.reload()

    def reload(self) -> bool:
        """Load the configuration file and apply it. On error, the previous
        configuration stays active. Returns True if the new one was applied."""
        logger = self.config.logger if self.config else _logger
        logger.info('Reloading configuration from %s', self.path)
        self._stamp = self._file_stamp()
        try:
            with open(self.path, 'r', encoding='utf-8') as file:
                new = load_config(logger, file)
        except (SystemExit, Exception):  # pylint: disable=broad-except
            logger.error(
                'Configuration reload failed; keeping the previous configuration')
            return False

        if self.config is None:
            # Nothing was listening yet: start the inputs now.
            if self.start is None:
                return False
            try:
                self.controller = self.start(new)
            except Exception:  # pylint: disable=broad-except
                logger.exception('Could not start listening')
                self.controller = None
                return False
            self.config = new
            return True

        changed = [f for f in _RESTART_FIELDS
                   if getattr(new, f) != getattr(self.config, f)]
        if _http_listener(new) != _http_listener(self.config):
            changed.append('http')
        if changed:
            logger.warning('These settings changed but need a restart to take '
                           'effect: %s',
                           ', '.join(changed))
        had_auth = self.config.authenticator is not None
        if had_auth != (new.authenticator is not None):
            logger.warning('SMTP authentication was %s; this needs a restart to '
                           'take effect',
                           'enabled' if new.authenticator else 'disabled')
            # Keep the listener's auth setting as it was; only swap logins.
            if not had_auth:
                new = new._replace(authenticator=None)
            else:
                new = new._replace(authenticator=self.config.authenticator)

        if self.controller is not None:
            self.controller.handler = AppriseHandler(config=new)
            self.controller.SMTP_kwargs['authenticator'] = new.authenticator
        self.config = new
        logger.info('Configuration reloaded')
        return True

    def watch(self, loop: asyncio.AbstractEventLoop, interval: float) -> None:
        """Poll the file for changes every `interval` seconds."""
        def tick():
            try:
                self.check()
            finally:
                loop.call_later(interval, tick)
        loop.call_later(interval, tick)


def run() -> None:
    """Calls :func:`main` passing the CLI arguments extracted from :obj:`sys.argv`.

    This function can be used as entry point to create console scripts with setuptools.
    """
    main(sys.argv[1:])


if __name__ == "__main__":
    # ^  This is a guard statement that will prevent the following code from
    #    being executed in the case someone imports this file instead of
    #    executing it as a script.
    #    https://docs.python.org/3/library/__main__.html

    # After installing your project with pip, users can also run your Python
    # modules as scripts via the ``-m`` flag, as defined in PEP 338::
    #
    #     python -m msgflock.skeleton 42
    #
    run()
