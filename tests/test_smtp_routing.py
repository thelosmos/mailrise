"""
Tests that SMTP logins reach the router, so recipients can match on them.
"""

import logging
import smtplib
import socket
import typing as typ
from io import StringIO

import pytest
from aiosmtpd.controller import Controller

import msgflock.smtp as msgflock_smtp
from msgflock.config import load_config
from msgflock.router import AppriseNotification

_logger = logging.getLogger(__name__)

CONFIG = """
smtp:
  auth:
    basic:
      camera: pass1
      backup: pass2
configs:
  alerts:
    urls: [json://camera-only]
    msgflock:
      match: {input: smtp, login: camera}
  "*":
    urls: [json://everything-else]
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return int(sock.getsockname()[1])


def test_smtp_login_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SMTP login used to send an email is matched by match.login."""
    sent: list[AppriseNotification] = []

    async def fake_notify(_config: typ.Any, data: AppriseNotification) -> None:
        sent.append(data)

    monkeypatch.setattr(msgflock_smtp, 'apprise_notify', fake_notify)
    config = load_config(_logger, StringIO(CONFIG))
    port = _free_port()
    controller = Controller(
        msgflock_smtp.AppriseHandler(config=config),
        hostname='127.0.0.1',
        port=port,
        authenticator=config.authenticator,
        auth_required=True,
        auth_require_tls=False,
    )
    controller.start()
    try:
        for user, password, expected in [
            ('camera', 'pass1', 'camera-only'),
            ('backup', 'pass2', 'everything-else'),
        ]:
            with smtplib.SMTP('127.0.0.1', port) as client:
                client.login(user, password)
                client.sendmail(
                    'a@b.c', ['alerts@msgflock.local'], 'Subject: hi\r\n\r\nbody'
                )
            assert f'json://{expected}' in sent.pop().config
    finally:
        controller.stop()
