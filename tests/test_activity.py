"""
Tests for the message log and the recipient hit counters.
"""

import logging
import re
import smtplib
import socket
import time
import typing as typ
from io import StringIO
from pathlib import Path

import pytest
from apprise.manager_plugins import NotificationManager

import msgflock.smtp as msgflock_smtp
from msgflock import activity
from msgflock.config import load_config

pytest.importorskip('fastapi')

# pylint: disable=wrong-import-position,redefined-outer-name
from aiosmtpd.controller import Controller  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.testclient import TestClient as ApiClient  # noqa: E402

import msgflock.http_api as http_api  # noqa: E402
from msgflock_web.app import create_app  # noqa: E402
from msgflock_web.auth import UserStore  # noqa: E402
from msgflock_web.settings import Settings  # noqa: E402

_logger = logging.getLogger(__name__)

CONFIG = """
http:
  auth:
    tokens: {ops: tokO}
configs:
  alerts:
    urls:
      - discord://1234567890/abcdefghijklmnop
      - ntfy://ntfy.sh/secret-topic
  cameras:
    urls: [ntfy://ntfy.sh/cams]
    msgflock:
      match:
        subject: "*motion*"
"""
PASSWORD = 'correct horse battery'


@pytest.fixture
def log(tmp_path: Path) -> typ.Iterator[activity.ActivityLog]:
    """A message log that records what MsgFlock handles during the test."""
    opened = activity.ActivityLog(tmp_path / 'data' / 'activity.sqlite3')
    activity.configure(opened)
    yield opened
    activity.configure(None)
    opened.close()


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """Fake Discord and ntfy: each returns the result set in the dict, and
    Discord logs a reason when it fails, like the real plugin."""
    results = {'discord': True, 'ntfy': True}
    manager = NotificationManager()
    for schema in results:
        plugin = manager[schema]

        def send(self: typ.Any, *args: typ.Any, _schema: str = schema,
                 **kwargs: typ.Any) -> bool:
            if not results[_schema]:
                self.logger.warning(
                    'Failed to send %s notification: 401 Unauthorized '
                    '(https://example.com/hook/abcdefghijklmnop)', _schema)
            return results[_schema]

        monkeypatch.setattr(plugin, 'send', send)
    return results


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return int(sock.getsockname()[1])


def _send(port: int, to: list[str], subject: str, body: str = 'hello') -> None:
    with smtplib.SMTP('127.0.0.1', port) as client:
        try:
            client.sendmail('cam@frontdoor.lan', to,
                            f'From: cam@frontdoor.lan\r\nSubject: {subject}\r\n\r\n'
                            f'{body}')
        except smtplib.SMTPException:
            pass


def test_smtp_messages_are_logged_per_service(
        log: activity.ActivityLog, services: dict[str, bool]) -> None:
    """Each email is logged with its route and one result per service; a
    failed service keeps Apprise's reason, with URLs masked."""
    config = load_config(_logger, StringIO(CONFIG))
    port = _free_port()
    controller = Controller(msgflock_smtp.AppriseHandler(config=config),
                            hostname='127.0.0.1', port=port)
    controller.start()
    try:
        _send(port, ['alerts@msgflock.local'], 'Disk full', 'only 1% left')
        services['discord'] = False
        _send(port, ['alerts.failure@msgflock.local', 'nobody@msgflock.local',
                     'cameras@msgflock.local'], 'Backup failed')
    finally:
        controller.stop()

    second, first = log.messages()
    assert first.status == 'delivered'
    assert first.input == 'smtp' and first.client == '127.0.0.1'
    assert first.subject == 'Disk full' and first.preview == 'only 1% left'
    assert first.routes == [('alerts@msgflock.local', 'alerts', 'matched')]
    assert sorted(d.service for d in first.deliveries) == ['Discord', 'ntfy']
    assert all(d.ok for d in first.deliveries)
    targets = ' '.join(d.target for d in first.deliveries)
    assert 'abcdefghijklmnop' not in targets and 'secret-topic' not in targets
    assert first.response.startswith('250')

    assert second.status == 'partial'
    assert second.response.startswith('450')
    assert [r[2] for r in second.routes] == ['matched', 'unknown', 'no_match']
    failed = [d for d in second.deliveries if not d.ok]
    assert len(failed) == 1 and failed[0].service == 'Discord'
    assert '401 Unauthorized' in failed[0].error
    assert 'abcdefghijklmnop' not in failed[0].error

    counters = log.counters()
    assert counters['alerts'].hits == 2
    assert counters['alerts'].delivered == 1 and counters['alerts'].failed == 1
    assert counters[activity.UNKNOWN].hits == 1
    assert counters[activity.NO_MATCH].hits == 1
    assert 'cameras' not in counters

    assert [m.id for m in log.messages(status='problems')] == [second.id]
    assert [m.id for m in log.messages(rule='alerts')] == [second.id, first.id]
    assert [m.id for m in log.messages(search='disk')] == [first.id]


def test_api_requests_are_logged(log: activity.ActivityLog,
                                 services: dict[str, bool]) -> None:
    """Apprise API requests are logged too, including refused ones."""
    config = load_config(_logger, StringIO(CONFIG))
    client = ApiClient(http_api.create_api(lambda: config))
    auth = {'Authorization': 'Bearer tokO'}
    assert client.post('/notify/alerts', json={'body': 'x'}).status_code == 401
    assert client.post('/notify/alerts', json={'body': 'Motion', 'title': 'Hi'},
                       headers=auth).status_code == 200
    assert client.post('/notify/nobody', json={'body': 'x'},
                       headers=auth).status_code == 404

    missing, sent, refused = log.messages()
    assert refused.status == 'rejected' and refused.response.startswith('401')
    assert refused.recipients == ['alerts'] and refused.login is None
    assert sent.status == 'delivered' and sent.login == 'ops'
    assert sent.subject == 'Hi' and len(sent.deliveries) == 2
    assert missing.status == 'no_route' and missing.response.startswith('404')
    assert log.counters()['alerts'].hits == 1


def test_nothing_is_recorded_without_a_log(services: dict[str, bool]) -> None:
    """Without a configured log, delivery works as before."""
    activity.configure(None)
    config = load_config(_logger, StringIO(CONFIG))
    client = ApiClient(http_api.create_api(lambda: config))
    res = client.post('/notify/alerts', json={'body': 'x'},
                      headers={'Authorization': 'Bearer tokO'})
    assert res.status_code == 200


def test_retention_and_preview(log: activity.ActivityLog) -> None:
    """The log keeps the newest messages and can stop storing bodies."""
    for number in range(120):
        trace = activity.Trace(input='api', subject=f'n{number}', body='secret')
        trace.route('a@msgflock.local', 'a', 'matched')
        log.record(trace, '200 OK')
    log.update_settings(max_messages=100)
    assert log.stored() == 100
    assert log.messages(limit=1)[0].subject == 'n119'

    old = activity.Trace(input='api', started=time.time() - 10 * 86400)
    log.record(old, '200 OK')
    log.update_settings(retention_days=7, store_preview=0)
    assert log.stored() == 100
    assert all(m.preview == '' for m in log.messages())
    log.record(activity.Trace(input='api', body='hidden'), '200 OK')
    assert log.messages(limit=1)[0].preview == ''
    assert log.counters()['a'].hits == 120

    log.reset_counters('a')
    assert 'a' not in log.counters()
    log.clear()
    assert log.stored() == 0


def test_preview_is_one_short_line() -> None:
    """Previews collapse whitespace, drop HTML tags and stay short."""
    assert activity.preview('<p>Hello\n\n<b>there</b></p>', html=True) == \
        'Hello there'
    assert len(activity.preview('x' * 500)) == activity.PREVIEW_CHARS
    assert activity.mask_urls('see discord://id/token now') == \
        'see discord://… now'


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        config_path=tmp_path / 'config' / 'msgflock.conf',
        data_dir=tmp_path / 'data',
        host='127.0.0.1', port=0, tls='off', certfile='', keyfile='',
        admin_user='admin', admin_password=PASSWORD, session_hours=1,
        forwarded_allow_ips='', smtp_host='localhost', backups=3,
    )


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _login(client: TestClient, name: str = 'admin',
           password: str = PASSWORD) -> str:
    page = client.get('/login')
    res = client.post('/login', data={'csrf': _csrf(page.text), 'username': name,
                                      'password': password})
    assert res.status_code == 200, res.text
    return _csrf(res.text)


def test_web_pages(tmp_path: Path, log: activity.ActivityLog,
                   monkeypatch: pytest.MonkeyPatch) -> None:
    """The Messages page lists the log, editors see body previews and can
    change settings, viewers can't; the Recipients page shows counters."""
    monkeypatch.setenv('MSGFLOCK_WEB_INSECURE_COOKIES', '1')
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config' / 'msgflock.conf').write_text(CONFIG)
    trace = activity.Trace(input='smtp', subject='Disk full', body='only 1% left',
                           sender='nas@lan', recipients=['alerts@msgflock.local'])
    trace.route('alerts@msgflock.local', 'alerts', 'matched')
    trace.delivered(activity.Delivery(rule='alerts', service='Discord',
                                      target='discord://1...0', ok=False,
                                      error='401 Unauthorized'))
    log.record(trace, '450 failed to send notification')
    lost = activity.Trace(input='smtp', subject='Lost')
    lost.route('x@msgflock.local', None, 'unknown')
    log.record(lost, '250 OK')

    app = create_app(_settings(tmp_path))
    UserStore(tmp_path / 'data').add_local('vic', 'another long password', 'viewer')
    with TestClient(app) as admin:
        csrf = _login(admin)
        page = admin.get('/messages')
        assert page.status_code == 200
        assert 'Disk full' in page.text and '401 Unauthorized' in page.text
        assert 'only 1% left' in page.text
        assert 'Partly failed' in page.text or 'Failed' in page.text
        fragment = admin.get('/messages?status=no_route&fragment=1')
        assert 'Lost' in fragment.text and 'Disk full' not in fragment.text
        assert '<html' not in fragment.text

        recipients = admin.get('/recipients')
        assert '1 message' in recipients.text
        assert 'Address fits no recipient' in recipients.text
        assert 'Messages, last 24 hours' in admin.get('/').text

        res = admin.post('/messages/settings', data={
            'csrf': csrf, 'retention_days': '3', 'max_messages': '1000'})
        assert res.status_code == 200
        assert log.settings() == {'retention_days': 3, 'max_messages': 1000,
                                  'store_preview': 0}
        res = admin.post('/counters/reset', data={'csrf': csrf, 'rule': 'alerts'})
        assert 'alerts' not in log.counters()
        assert activity.UNKNOWN in log.counters()

    with TestClient(app) as viewer:
        csrf = _login(viewer, 'vic', 'another long password')
        page = viewer.get('/messages')
        assert page.status_code == 200 and 'Disk full' in page.text
        assert 'Log settings' not in page.text
        assert viewer.post('/messages/clear',
                           data={'csrf': csrf}).status_code == 403
        assert viewer.post('/counters/reset',
                           data={'csrf': csrf}).status_code == 403
    assert log.stored() == 2
