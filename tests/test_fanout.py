"""
Tests that one message reaches every service of a recipient, whatever their
types, through both inputs.
"""

import logging
import smtplib
import socket
import typing as typ
from io import StringIO

import pytest
from apprise.manager_plugins import NotificationManager

import msgflock.smtp as msgflock_smtp
from msgflock.config import load_config

pytest.importorskip('starlette')

# pylint: disable=wrong-import-position
from aiosmtpd.controller import Controller  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

import msgflock.http_api as http_api  # noqa: E402

_logger = logging.getLogger(__name__)

CONFIG = """
http:
  auth:
    tokens: {ops: tokO}
configs:
  alerts:
    urls:
      - discord://1234567890/abcdefghijklmnop
      - mailtos://user:pass@example.com?to=oncall@example.com
      - opsgenie://apikey123/@team
  ops:
    urls:
      - ntfy://ntfy.sh/ops-topic
"""

SCHEMAS = {'discord': 'discord', 'mailtos': 'email', 'opsgenie': 'opsgenie',
           'ntfy': 'ntfy'}


@pytest.fixture
def delivered(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record each Apprise service that sends, without touching the network."""
    calls: list[str] = []
    manager = NotificationManager()
    for schema, name in SCHEMAS.items():
        plugin = manager[schema]

        def send(self: typ.Any, *args: typ.Any, _name: str = name,
                 **kwargs: typ.Any) -> bool:
            calls.append(_name)
            return True

        monkeypatch.setattr(plugin, 'send', send)
    return calls


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return int(sock.getsockname()[1])


def test_email_reaches_every_service(delivered: list[str]) -> None:
    """An email to a recipient with Discord, email and Opsgenie URLs notifies
    all three; an email to two recipients notifies both recipients' services."""
    config = load_config(_logger, StringIO(CONFIG))
    port = _free_port()
    controller = Controller(msgflock_smtp.AppriseHandler(config=config),
                            hostname='127.0.0.1', port=port)
    controller.start()
    try:
        with smtplib.SMTP('127.0.0.1', port) as client:
            client.sendmail('a@b.c', ['alerts@msgflock.local'],
                            'Subject: Disk full\r\n\r\nonly 1% left')
        assert sorted(delivered) == ['discord', 'email', 'opsgenie']
        delivered.clear()
        with smtplib.SMTP('127.0.0.1', port) as client:
            client.sendmail('a@b.c', ['alerts@msgflock.local', 'ops@msgflock.local'],
                            'Subject: Both\r\n\r\nhello')
        assert sorted(delivered) == ['discord', 'email', 'ntfy', 'opsgenie']
    finally:
        controller.stop()


def test_api_reaches_every_service(delivered: list[str]) -> None:
    """An Apprise API request fans out to every URL of the recipient."""
    config = load_config(_logger, StringIO(CONFIG))
    client = TestClient(http_api.create_api(lambda: config))
    res = client.post('/notify/alerts', json={'body': 'x', 'title': 't'},
                      headers={'Authorization': 'Bearer tokO'})
    assert res.status_code == 200, res.text
    assert sorted(delivered) == ['discord', 'email', 'opsgenie']


def test_one_failing_service_does_not_stop_the_others(
        delivered: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """If Opsgenie fails, Discord and email still get the message; the request
    reports the failure."""
    def fail(self: typ.Any, *args: typ.Any, **kwargs: typ.Any) -> bool:
        delivered.append('opsgenie-failed')
        return False

    monkeypatch.setattr(NotificationManager()['opsgenie'], 'send', fail)
    config = load_config(_logger, StringIO(CONFIG))
    client = TestClient(http_api.create_api(lambda: config))
    res = client.post('/notify/alerts', json={'body': 'x'},
                      headers={'Authorization': 'Bearer tokO'})
    assert res.status_code == 424
    assert sorted(delivered) == ['discord', 'email', 'opsgenie-failed']
