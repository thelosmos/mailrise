"""
Tests for the Apprise-API-compatible HTTP input.
"""

import base64
import logging
import typing as typ
from io import StringIO

import pytest

pytest.importorskip('starlette')

# pylint: disable=wrong-import-position,redefined-outer-name
from starlette.testclient import TestClient  # noqa: E402

import msgflock.http_api as http_api  # noqa: E402
from msgflock.config import MsgFlockConfig, load_config  # noqa: E402
from msgflock.router import AppriseNotification  # noqa: E402

_logger = logging.getLogger(__name__)

CONFIG = """
smtp:
  enabled: false
http:
  listen:
    port: 8000
  auth:
    basic:
      alice: secret
    tokens: [tok123]
configs:
  alerts:
    urls:
      - json://localhost
    msgflock:
      title_template: "[$type] $subject ($from)"
  cameras:
    urls: [json://localhost]
    msgflock:
      match:
        subject: "*motion*"
  "cameras*":
    urls: [json://otherhost]
"""

AUTH = {'Authorization': 'Bearer tok123'}


def _config(text: str = CONFIG) -> MsgFlockConfig:
    return load_config(_logger, StringIO(text))


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[AppriseNotification]:
    captured: list[AppriseNotification] = []

    async def fake_notify(_config: typ.Any, data: AppriseNotification) -> None:
        captured.append(data)

    monkeypatch.setattr(http_api, 'apprise_notify', fake_notify)
    return captured


def _client(config: MsgFlockConfig) -> TestClient:
    return TestClient(http_api.create_api(lambda: config))


def test_config_loading() -> None:
    """The http section is parsed, and SMTP can be turned off."""
    config = _config()
    assert not config.smtp_enabled
    assert config.http is not None
    assert config.http.port == 8000
    assert config.http.logins == {'alice': 'secret'}
    assert config.http.tokens == {'token1': 'tok123'}
    assert _config('configs: {a: {urls: [json://x]}}').http is None
    with pytest.raises(SystemExit):
        _config('smtp: {enabled: false}\nconfigs: {a: {urls: [json://x]}}')
    with pytest.raises(SystemExit):
        _config('http: {tls: {certfile: a.pem}}\nconfigs: {a: {urls: [json://x]}}')


def test_status_and_auth(sent: list[AppriseNotification]) -> None:
    """Requests need a login or token when auth is configured."""
    client = _client(_config())
    assert client.get('/status').text == 'OK'
    assert client.post('/notify/alerts', json={'body': 'x'}).status_code == 401
    bad = {'Authorization': 'Bearer nope'}
    assert (
        client.post('/notify/alerts', json={'body': 'x'}, headers=bad).status_code
        == 401
    )
    res = client.post('/notify/alerts', json={'body': 'x'}, auth=('alice', 'secret'))
    assert res.status_code == 200, res.text
    res = client.post('/notify/alerts', json={'body': 'x'}, auth=('alice', 'wrong'))
    assert res.status_code == 401
    assert len(sent) == 1


def test_json_notify(sent: list[AppriseNotification]) -> None:
    """A JSON request becomes a notification through the recipient's config."""
    client = _client(_config())
    res = client.post(
        '/notify/alerts',
        headers=AUTH,
        json={
            'title': 'Disk full',
            'body': 'only 1% left',
            'type': 'failure',
            'format': 'markdown',
            'tag': 'ops',
            'attachments': [
                {'filename': 'a.txt', 'base64': base64.b64encode(b'hello').decode()}
            ],
        },
    )
    assert res.status_code == 200, res.text
    (note,) = sent
    assert note.title == '[failure] Disk full (apprise-api@msgflock.local)'
    assert note.body == 'only 1% left'
    assert note.notify_type == 'failure'
    assert note.body_format == 'markdown'
    assert note.tag == 'ops'
    assert note.attachments[0].data == b'hello'
    assert 'json://localhost' in note.config


def test_form_and_header_notify(sent: list[AppriseNotification]) -> None:
    """Form posts, multipart files and the X-Apprise-Config-ID header work."""
    client = _client(_config())
    res = client.post(
        '/notify',
        headers={**AUTH, 'X-Apprise-Config-ID': 'alerts'},
        data={'body': 'hi', 'title': 't'},
        files={'file01': ('pic.jpg', b'\xff\xd8', 'image/jpeg')},
    )
    assert res.status_code == 200, res.text
    assert sent[0].attachments[0].filename == 'pic.jpg'
    assert sent[0].tag is None


def test_routing_filters_apply(sent: list[AppriseNotification]) -> None:
    """The title is matched like an email subject, with fall-through."""
    client = _client(_config())
    client.post('/notify/cameras', headers=AUTH, json={'title': 'motion!', 'body': 'b'})
    client.post('/notify/cameras', headers=AUTH, json={'title': 'other', 'body': 'b'})
    assert 'json://localhost' in sent[0].config
    assert 'json://otherhost' in sent[1].config


def test_errors(sent: list[AppriseNotification]) -> None:
    """Bad requests get clear errors and send nothing."""
    client = _client(_config())
    assert (
        client.post('/notify/nobody', headers=AUTH, json={'body': 'b'}).status_code
        == 404
    )
    assert client.post('/notify/alerts', headers=AUTH, json={}).status_code == 400
    assert (
        client.post(
            '/notify/alerts', headers=AUTH, json={'body': 'b', 'type': 'bogus'}
        ).status_code
        == 400
    )
    assert client.post('/notify', headers=AUTH, json={'body': 'b'}).status_code == 400
    assert (
        client.post(
            '/notify/alerts',
            headers={**AUTH, 'Content-Type': 'application/json'},
            content=b'{bad',
        ).status_code
        == 400
    )
    assert not sent


def test_no_auth_configured(sent: list[AppriseNotification]) -> None:
    """Without logins or tokens, the API is open (like SMTP without auth)."""
    config = _config(
        CONFIG.replace(
            '  auth:\n    basic:\n      alice: secret\n' '    tokens: [tok123]\n', ''
        )
    )
    assert config.http is not None and not config.http.auth_required
    res = _client(config).post('/notify/alerts', json={'body': 'b'})
    assert res.status_code == 200


def test_routing_by_api_login(sent: list[AppriseNotification]) -> None:
    """API requests route on input and on the login or token name used."""
    config = _config("""
http:
  auth:
    basic: {alice: secret}
    tokens: {grafana: tokG, ci: tokC}
configs:
  alerts:
    urls: [json://grafana]
    msgflock:
      match: {input: api, login: grafana}
  "alerts*":
    urls: [json://others]
    msgflock:
      match: {input: api}
  "*":
    urls: [json://smtp]
""")
    assert config.http is not None
    assert config.http.tokens == {'grafana': 'tokG', 'ci': 'tokC'}
    client = _client(config)
    cases: list[tuple[dict[str, str], typ.Any, str]] = [
        ({'Authorization': 'Bearer tokG'}, None, 'grafana'),
        ({'Authorization': 'Bearer tokC'}, None, 'others'),
        ({}, ('alice', 'secret'), 'others'),
    ]
    for headers, auth, expected in cases:
        res = client.post(
            '/notify/alerts', json={'body': 'x'}, headers=headers, auth=auth
        )
        assert res.status_code == 200, res.text
        assert f'json://{expected}' in sent.pop().config
