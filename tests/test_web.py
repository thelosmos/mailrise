"""
Tests for the configuration web interface.
"""

import re
import typing as typ
from pathlib import Path

import pytest

pytest.importorskip('fastapi')

# pylint: disable=wrong-import-position,redefined-outer-name
from fastapi.testclient import TestClient  # noqa: E402

from msgflock_web.app import create_app  # noqa: E402
from msgflock_web.configfile import EnvVar, MsgFlockFile, validate_text  # noqa: E402
from msgflock_web.settings import Settings  # noqa: E402

PASSWORD = 'correct horse battery'


def _settings(tmp_path: Path, **kw: typ.Any) -> Settings:
    values: dict[str, typ.Any] = dict(
        config_path=tmp_path / 'config' / 'msgflock.conf',
        data_dir=tmp_path / 'data',
        host='127.0.0.1',
        port=0,
        tls='off',
        certfile='',
        keyfile='',
        admin_user='admin',
        admin_password=PASSWORD,
        session_hours=1,
        forwarded_allow_ips='',
        smtp_host='localhost',
        backups=3,
    )
    values.update(kw)
    return Settings(**values)


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('MSGFLOCK_WEB_INSECURE_COOKIES', '1')
    saved = []
    app = create_app(_settings(tmp_path), on_saved=lambda: saved.append(1))
    with TestClient(app) as test_client:
        test_client.saved = saved  # type: ignore[attr-defined]
        yield test_client


def _login(client: TestClient) -> str:
    page = client.get('/login')
    res = client.post(
        '/login',
        data={'csrf': _csrf(page.text), 'username': 'admin', 'password': PASSWORD},
    )
    assert res.status_code == 200, res.text
    return _csrf(res.text)


def test_requires_login(client: TestClient) -> None:
    """Pages redirect to the login form, and the API refuses."""
    res = client.get('/recipients', follow_redirects=False)
    assert res.status_code == 303 and res.headers['location'] == '/login'
    assert client.get('/api/services').status_code == 401
    assert 'frame-ancestors' in res.headers['content-security-policy']


def test_bad_login_and_throttle(client: TestClient) -> None:
    """Wrong passwords fail, and repeated failures lock the client out."""
    csrf = _csrf(client.get('/login').text)
    for _ in range(5):
        res = client.post(
            '/login', data={'csrf': csrf, 'username': 'admin', 'password': 'nope'}
        )
        assert res.status_code == 401
    res = client.post(
        '/login', data={'csrf': csrf, 'username': 'admin', 'password': PASSWORD}
    )
    assert res.status_code == 429


def test_csrf_required(client: TestClient) -> None:
    """Form posts without the token are refused."""
    _login(client)
    res = client.post('/recipients/delete', data={'key': 'x'})
    assert res.status_code == 403


def test_recipient_round_trip(client: TestClient, tmp_path: Path) -> None:
    """Adding a recipient writes YAML that MsgFlock loads, and reloads it."""
    csrf = _login(client)
    res = client.post(
        '/recipients/save',
        data={
            'csrf': csrf,
            'original': '',
            'key': 'alerts',
            'url': ['json://localhost', '!env_var DISCORD_URL', ''],
            'tags': ['home, lab', '', ''],
            'options': ['{}', '{}', '{}'],
            'title_template': '[$type] $subject',
            'body_template': '$body',
            'body_format': 'markdown',
            'extra': 'version: 1',
        },
    )
    assert res.status_code == 200, res.text
    assert 'Saved recipient' in res.text
    assert client.saved  # type: ignore[attr-defined]

    text = (tmp_path / 'config' / 'msgflock.conf').read_text()
    assert '!env_var DISCORD_URL' in text
    doc = MsgFlockFile.from_text(text)
    (recipient,) = doc.recipients()
    assert recipient.urls[0].tags == ['home', 'lab']
    assert recipient.urls[1].url == EnvVar('DISCORD_URL')
    assert recipient.body_format == 'markdown'
    assert recipient.extra == {'version': 1}
    assert validate_text(text).ok


def test_invalid_url_is_rejected(client: TestClient, tmp_path: Path) -> None:
    """A URL that Apprise does not understand is not saved."""
    csrf = _login(client)
    res = client.post(
        '/recipients/save',
        data={
            'csrf': csrf,
            'original': '',
            'key': 'bad',
            'url': ['nosuchservice://x'],
            'tags': [''],
            'options': ['{}'],
            'title_template': '$subject',
            'body_template': '$body',
            'body_format': '',
            'extra': '',
        },
    )
    assert res.status_code == 400
    assert 'does not recognise' in res.text
    assert not (tmp_path / 'config' / 'msgflock.conf').exists()


def test_server_and_logins(client: TestClient, tmp_path: Path) -> None:
    """Server settings and SMTP logins end up in the right YAML sections."""
    csrf = _login(client)
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config' / 'msgflock.conf').write_text(
        'configs:\n  a:\n    urls: [json://localhost]\n'
    )
    res = client.post(
        '/server',
        data={
            'csrf': csrf,
            'listen_host': '',
            'listen_port': '2525',
            'tls_mode': 'starttls',
            'tls_certfile': '/certs/a.pem',
            'tls_keyfile': '/certs/a.key',
            'smtp_hostname': 'mail.example.com',
            'smtp_enabled': 'on',
            'import_code': '',
        },
    )
    assert res.status_code == 200, res.text
    res = client.post(
        '/logins',
        data={'csrf': csrf, 'action': 'save', 'username': 'dev', 'password': 'pw'},
    )
    assert res.status_code == 200
    doc = MsgFlockFile.from_text((tmp_path / 'config' / 'msgflock.conf').read_text())
    assert doc.data['listen'] == {'port': 2525}
    assert doc.data['tls'] == {
        'mode': 'starttls',
        'certfile': '/certs/a.pem',
        'keyfile': '/certs/a.key',
    }
    assert doc.data['smtp'] == {
        'hostname': 'mail.example.com',
        'auth': {'basic': {'dev': 'pw'}},
    }
    # TLS without a key is refused.
    res = client.post(
        '/server',
        data={
            'csrf': csrf,
            'tls_mode': 'onconnect',
            'tls_certfile': '',
            'tls_keyfile': '',
        },
    )
    assert res.status_code == 400


def test_raw_yaml_backups_and_restore(client: TestClient, tmp_path: Path) -> None:
    """The YAML editor keeps comments, and older versions can be restored."""
    csrf = _login(client)
    first = '# mine\nconfigs:\n  one:\n    urls: [json://localhost]\n'
    second = first.replace('one', 'two')
    for text in (first, second):
        res = client.post('/yaml', data={'csrf': csrf, 'action': 'save', 'text': text})
        assert res.status_code == 200
    assert (tmp_path / 'config' / 'msgflock.conf').read_text() == second
    res = client.post(
        '/yaml', data={'csrf': csrf, 'action': 'save', 'text': 'configs: 3'}
    )
    assert res.status_code == 400
    backups = sorted((tmp_path / 'data' / 'backups').iterdir())
    assert len(backups) == 1 and backups[0].read_text() == first
    client.post('/backups/restore', data={'csrf': csrf, 'name': backups[0].name})
    assert (tmp_path / 'config' / 'msgflock.conf').read_text() == first
    res = client.post(
        '/backups/restore', data={'csrf': csrf, 'name': '../../etc/passwd'}
    )
    assert res.status_code == 200


def test_services_api(client: TestClient) -> None:
    """The URL builder gets Apprise's service list, and URLs can be checked."""
    csrf = _login(client)
    services = client.get('/api/services').json()['services']
    assert any(s['name'] == 'Discord' for s in services)
    res = client.post(
        '/api/check-url',
        json={'url': 'json://localhost'},
        headers={'X-CSRF-Token': csrf},
    )
    assert res.json()['ok']
    res = client.post('/api/check-url', json={'url': 'json://localhost'})
    assert res.status_code == 403


def test_setup_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a preset password, the first account needs the logged token."""
    monkeypatch.setenv('MSGFLOCK_WEB_INSECURE_COOKIES', '1')
    settings = _settings(tmp_path, admin_password='')
    with TestClient(create_app(settings)) as client:
        page = client.get('/')
        assert 'setup token' in page.text.lower()
        data = {
            'csrf': _csrf(page.text),
            'token': 'wrong',
            'username': 'me',
            'password': PASSWORD,
            'confirm': PASSWORD,
        }
        assert client.post('/setup', data=data).status_code == 400
        data['token'] = (tmp_path / 'data' / 'setup-token').read_text()
        res = client.post('/setup', data=data)
        assert res.status_code == 200 and 'Admin account created' in res.text
        assert not (tmp_path / 'data' / 'setup-token').exists()


def test_preserves_unknown_url_options() -> None:
    """Per-URL Apprise options that the form doesn't show survive a save."""
    doc = MsgFlockFile.from_text(
        'configs:\n  a:\n    urls:\n      - json://localhost:\n          - tag: x\n'
        '            format: html\n'
    )
    doc.set_recipients(doc.recipients())
    node = doc.data['configs']['a']['urls'][0]
    assert node == {'json://localhost': [{'format': 'html', 'tag': 'x'}]}


def test_yaml_parser_is_safe() -> None:
    """The editor's YAML parser refuses Python object tags."""
    result = validate_text('!!python/object/apply:os.system ["true"]\n')
    assert not result.ok


def test_env_var_field_parsing() -> None:
    """'!env_var NAME [default]' in a form field becomes an EnvVar."""
    assert EnvVar.parse(' !env_var TOKEN  a default ') == EnvVar('TOKEN', 'a default')
    assert EnvVar.parse('!env_var TOKEN') == EnvVar('TOKEN')
    assert EnvVar.parse('!env_varTOKEN') is None
    assert EnvVar.parse('plain') is None


def test_match_filters_round_trip(client: TestClient, tmp_path: Path) -> None:
    """Sender and subject filters are saved where MsgFlock reads them."""
    csrf = _login(client)
    common = {
        'csrf': csrf,
        'url': ['json://localhost'],
        'tags': [''],
        'options': ['{}'],
        'title_template': '$subject',
        'body_template': '$body',
        'body_format': '',
        'extra': '',
    }
    res = client.post(
        '/recipients/save',
        data={
            **common,
            'original': '',
            'key': 'cameras',
            'match_from': '*@frontdoor.lan\n',
            'match_subject': '*motion*\r\n*person*',
        },
    )
    assert res.status_code == 200, res.text
    res = client.post(
        '/recipients/save', data={**common, 'original': '', 'key': 'cameras*'}
    )
    assert res.status_code == 200, res.text
    doc = MsgFlockFile.from_text((tmp_path / 'config' / 'msgflock.conf').read_text())
    assert doc.data['configs']['cameras']['msgflock']['match'] == {
        'from': '*@frontdoor.lan',
        'subject': ['*motion*', '*person*'],
    }
    assert 'match' not in doc.data['configs']['cameras*']['msgflock']
    first, second = doc.recipients()
    assert first.match_subject == ['*motion*', '*person*'] and not second.match_from
    page = client.get('/recipients/edit', params={'key': 'cameras'})
    assert '*@frontdoor.lan' in page.text


def test_unknown_msgflock_options_survive() -> None:
    """Keys under `msgflock:` that the form doesn't know are kept."""
    doc = MsgFlockFile.from_text(
        'configs:\n  a:\n    urls: [json://localhost]\n    msgflock:\n'
        '      future_option: 1\n      match:\n        from: x\n        later: y\n'
    )
    doc.set_recipients(doc.recipients())
    assert doc.data['configs']['a']['msgflock'] == {
        'future_option': 1,
        'match': {'later': 'y', 'from': 'x'},
    }


def test_http_api_settings_and_auth(client: TestClient, tmp_path: Path) -> None:
    """The Inputs page and Logins page write the http section."""
    csrf = _login(client)
    (tmp_path / 'config').mkdir()
    conf = tmp_path / 'config' / 'msgflock.conf'
    conf.write_text('configs:\n  a:\n    urls: [json://localhost]\n')
    base = {'csrf': csrf, 'tls_mode': 'off', 'http_enabled': 'on', 'http_port': '8000'}
    res = client.post('/server', data=base)  # SMTP off, API on
    assert res.status_code == 200, res.text
    res = client.post(
        '/logins',
        data={
            'csrf': csrf,
            'kind': 'http',
            'action': 'save',
            'username': 'ha',
            'password': 'pw',
        },
    )
    assert res.status_code == 200, res.text
    add = {'csrf': csrf, 'kind': 'http', 'action': 'add_token', 'token_name': 'ci'}
    assert client.post('/logins', data=add).status_code == 200
    assert client.post('/logins', data=add).status_code == 400  # duplicate name
    doc = MsgFlockFile.from_text(conf.read_text())
    assert doc.data['smtp'] == {'enabled': False}
    assert doc.data['http']['listen'] == {'port': 8000}
    assert doc.data['http']['auth']['basic'] == {'ha': 'pw'}
    assert list(doc.data['http']['auth']['tokens']) == ['ci']
    assert 'apprise://' in client.get('/server').text
    client.post(
        '/logins',
        data={
            'csrf': csrf,
            'kind': 'http',
            'action': 'delete_token',
            'token_name': 'ci',
        },
    )
    doc = MsgFlockFile.from_text(conf.read_text())
    assert 'tokens' not in doc.data['http']['auth']
    # Turning both inputs off is refused by MsgFlock's own validation.
    res = client.post('/server', data={'csrf': csrf, 'tls_mode': 'off'})
    assert res.status_code == 400 and 'turned off' in res.text
    # Turning the API off keeps its settings for later.
    res = client.post(
        '/server', data={**base, 'http_enabled': '', 'smtp_enabled': 'on'}
    )
    assert res.status_code == 200
    doc = MsgFlockFile.from_text(conf.read_text())
    assert doc.data['http']['enabled'] is False
    assert doc.data['http']['auth']['basic'] == {'ha': 'pw'}


def test_service_form_round_trip() -> None:
    """URLs open into form fields and are rebuilt by Apprise itself."""
    # pylint: disable=import-outside-toplevel
    from msgflock_web import catalog

    parsed = catalog.parse_url('pover://ukey123@tokenabc/dev1/dev2?priority=high')
    assert parsed['tokens']['user_key'] == 'ukey123'
    assert parsed['tokens']['targets'] == ['dev1', 'dev2']
    assert parsed['args'] == {'priority': 'high'}
    url = catalog.build_url(parsed['schema'], parsed['tokens'], parsed['args'])
    assert url == 'pover://ukey123@tokenabc/dev1/dev2/?priority=high'

    url = catalog.build_url(
        'discord', {'webhook_id': '123456', 'webhook_token': 'abc'}, {'tts': 'yes'}
    )
    assert url == 'discord://123456/abc/?tts=yes'
    parsed = catalog.parse_url('json://u:p@host:8080/path?+X-Head=1')
    assert parsed['kwargs'] == {'headers': {'X-Head': '1'}}
    url = catalog.build_url('json', parsed['tokens'], {}, parsed['kwargs'])
    assert url == 'json://u:p@host:8080/path?+X-Head=1'

    with pytest.raises(ValueError, match='Fill in: Webhook ID, Webhook Token'):
        catalog.build_url('discord', {}, {})
    with pytest.raises(ValueError):
        catalog.parse_url('nosuch://x')


def test_service_form_api(client: TestClient) -> None:
    """The browser asks the server to parse and build URLs."""
    csrf = _login(client)
    headers = {'X-CSRF-Token': csrf}
    res = client.post(
        '/api/build-url',
        headers=headers,
        json={'schema': 'ntfy', 'tokens': {'host': 'ntfy.sh', 'targets': 'alerts'}},
    )
    assert res.json() == {'ok': True, 'url': 'ntfy://ntfy.sh/alerts'}
    res = client.post(
        '/api/parse-url', headers=headers, json={'url': 'ntfy://ntfy.sh/a'}
    )
    assert res.json()['ok'] and res.json()['service'] == 'ntfy'
    assert client.post('/api/build-url', json={}).status_code == 403
    services = client.get('/api/services').json()['services']
    discord = next(s for s in services if s['name'] == 'Discord')
    assert {t['key'] for t in discord['tokens']} >= {'webhook_id', 'webhook_token'}


def test_input_and_login_conditions(client: TestClient, tmp_path: Path) -> None:
    """The recipient form saves match.input/login, and the tester explains."""
    csrf = _login(client)
    conf = tmp_path / 'config' / 'msgflock.conf'
    conf.parent.mkdir(exist_ok=True)
    conf.write_text(
        'smtp:\n  auth:\n    basic: {camera: pw}\n'
        'http:\n  auth:\n    tokens: [tokA]\n'
        'configs:\n  "*":\n    urls: [json://catch-all]\n'
    )
    common = {
        'csrf': csrf,
        'url': ['json://localhost'],
        'tags': [''],
        'options': ['{}'],
        'title_template': '$subject',
        'body_template': '$body',
        'body_format': '',
        'extra': '',
        'original': '',
    }
    res = client.post(
        '/recipients/save',
        data={
            **common,
            'key': 'alerts',
            'match_input': ['api'],
            'match_login': 'token1\nci-*\n',
        },
    )
    assert res.status_code == 200, res.text
    assert 'token1' in res.text and 'API token' in res.text  # login suggestions
    # Both inputs ticked means no input condition.
    res = client.post(
        '/recipients/save',
        data={**common, 'key': 'other', 'match_input': ['smtp', 'api']},
    )
    assert res.status_code == 200, res.text
    doc = MsgFlockFile.from_text(conf.read_text())
    assert doc.data['configs']['alerts']['msgflock']['match'] == {
        'input': 'api',
        'login': ['token1', 'ci-*'],
    }
    assert 'match' not in doc.data['configs']['other']['msgflock']
    (alerts,) = [r for r in doc.recipients() if r.key == 'alerts']
    assert alerts.match_input == ['api'] and alerts.match_login == ['token1', 'ci-*']
    # Move "alerts" in front of the catch-all.
    client.post(
        '/recipients/move', data={'csrf': csrf, 'key': 'alerts', 'direction': 'up'}
    )
    page = client.get(
        '/recipients',
        params={'address': 'alerts', 'source': 'api', 'login': 'token1'},
    )
    assert 'Goes to <strong>alerts</strong>' in page.text
    page = client.get(
        '/recipients',
        params={'address': 'alerts', 'source': 'smtp', 'login': 'camera'},
    )
    assert 'Goes to <strong>*</strong>' in page.text
    assert "arrives through, login doesn't match" in page.text


def test_named_tokens_from_list() -> None:
    """Tokens written as a list get the names MsgFlock gives them."""
    doc = MsgFlockFile.from_text('http:\n  auth:\n    tokens: [a, b]\n')
    assert doc.http_tokens() == {'token1': 'a', 'token2': 'b'}
    assert ('token2', 'API token') in doc.login_names()


def test_build_url_with_list_token_for_a_part() -> None:
    """ntfy://{topic} is filled through the targets list, without a host."""
    from msgflock_web import catalog

    url = catalog.build_url('ntfy', {'targets': ['home-alerts']}, {})
    assert 'home-alerts' in url


def test_theme_switch(client: TestClient) -> None:
    """The theme choice is remembered in a cookie and drawn by the server."""
    page = client.get('/login')
    assert 'data-theme' not in page.text.split('>', 2)[1]  # auto by default
    assert 'content="light dark"' in page.text
    csrf = _csrf(page.text)
    res = client.post(
        '/theme',
        data={'csrf': csrf, 'theme': 'dark'},
        headers={'referer': 'http://testserver/login?next=x'},
        follow_redirects=False,
    )
    assert res.status_code == 303 and res.headers['location'] == '/login?next=x'
    assert client.cookies.get('msgflock_theme') == 'dark'
    page = client.get('/login')
    assert '<html lang="en" data-theme="dark">' in page.text
    assert 'value="dark" aria-pressed="true"' in page.text
    # Never redirect off the site, and ignore unknown themes.
    for referer in ('https://evil.example/x', 'http://testserver//evil.example/'):
        res = client.post(
            '/theme',
            data={'csrf': csrf, 'theme': 'neon'},
            headers={'referer': referer},
            follow_redirects=False,
        )
        assert res.headers['location'] == '/'
    assert client.cookies.get('msgflock_theme') == 'auto'
    assert client.post('/theme', data={'theme': 'dark'}).status_code == 403


def test_logo_and_favicon(client) -> None:
    """The MsgFlock icon is in the header and the favicon is served."""
    page = client.get('/login').text
    assert '/static/msgflock-icon.svg' in page
    assert 'rel="icon"' in page
    favicon = client.get('/favicon.ico')
    assert favicon.status_code == 200
    assert favicon.content == (Path(__file__).parent.parent / 'src' / 'msgflock_web'
                               / 'static' / 'favicon.ico').read_bytes()
