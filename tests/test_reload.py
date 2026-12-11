"""
Tests for reloading the configuration file while MsgFlock is running.
"""

import logging
import os
from pathlib import Path
from types import SimpleNamespace

from msgflock.config import load_config
from msgflock.skeleton import ConfigReloader

_logger = logging.getLogger(__name__)

BASE = """
configs:
  first:
    urls:
      - json://localhost
smtp:
  auth:
    basic:
      alice: secret
"""


def _setup(tmp_path: Path) -> tuple[Path, ConfigReloader, SimpleNamespace]:
    path = tmp_path / 'msgflock.conf'
    path.write_text(BASE)
    with open(path, encoding='utf-8') as file:
        config = load_config(_logger, file)
    controller = SimpleNamespace(
        handler=None, SMTP_kwargs={'authenticator': config.authenticator}
    )
    return path, ConfigReloader(str(path), controller, config), controller


def _bump(path: Path, text: str) -> None:
    path.write_text(text)
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))


def test_reload_applies_new_recipients_and_logins(tmp_path: Path) -> None:
    """A changed file swaps in the new router and authenticator."""
    path, reloader, controller = _setup(tmp_path)
    assert not reloader.check()

    _bump(path, BASE.replace('first', 'second').replace('alice', 'bob'))
    assert reloader.check()
    router = controller.handler.config.router
    assert [str(key) for key, _ in router.senders] == ['second@msgflock.local']
    assert controller.SMTP_kwargs['authenticator'].logins == {'bob': 'secret'}
    assert not reloader.check()


def test_reload_keeps_old_config_on_error(tmp_path: Path) -> None:
    """An invalid file is ignored and the running configuration is kept."""
    path, reloader, controller = _setup(tmp_path)
    old = reloader.config
    _bump(path, 'configs: 24')
    assert not reloader.check()
    assert reloader.config is old
    assert controller.handler is None


def test_reload_cannot_toggle_auth(tmp_path: Path) -> None:
    """Turning SMTP auth off needs a restart, so the old logins stay active."""
    path, reloader, controller = _setup(tmp_path)
    assert reloader.config is not None
    old_auth = reloader.config.authenticator
    _bump(path, BASE.split('smtp:')[0])
    assert reloader.check()
    assert controller.SMTP_kwargs['authenticator'] is old_auth
