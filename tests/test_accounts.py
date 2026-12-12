"""
Tests for user accounts, roles, OpenID Connect and trusted proxy headers.
"""

import base64
import hashlib
import json
import os
import re
import time
import typing as typ
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip('fastapi')
pytest.importorskip('joserfc')

# pylint: disable=wrong-import-position,redefined-outer-name
import httpx  # noqa: E402
from argon2 import PasswordHasher  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from joserfc import jwt  # noqa: E402
from joserfc.jwk import RSAKey  # noqa: E402

from msgflock_web.app import create_app  # noqa: E402
from msgflock_web.auth import UserStore  # noqa: E402
from msgflock_web.settings import Settings  # noqa: E402

CONFIG = """\
configs:
  alerts:
    urls:
      - discord://1234/secret-webhook-token
"""
OTHER = 'another long password'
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


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('MSGFLOCK_WEB_INSECURE_COOKIES', '1')
    for name in list(os.environ):
        if name.startswith('MSGFLOCK_WEB_') and not name.endswith('_COOKIES'):
            monkeypatch.delenv(name)


def _app(tmp_path: Path, **kw: typ.Any) -> typ.Any:
    settings = _settings(tmp_path, **kw)
    settings.config_path.parent.mkdir(parents=True, exist_ok=True)
    settings.config_path.write_text(CONFIG)
    return create_app(settings)


def _login(client: TestClient, name: str = 'admin', password: str = PASSWORD) -> str:
    page = client.get('/login')
    res = client.post(
        '/login',
        data={'csrf': _csrf(page.text), 'username': name, 'password': password},
    )
    assert res.status_code == 200, res.text
    return _csrf(res.text)


def _add_user(client: TestClient, csrf: str, name: str, role: str) -> None:
    res = client.post(
        '/users',
        data={
            'csrf': csrf, 'action': 'add', 'name': name, 'role': role,
            'source': 'local', 'password': OTHER, 'confirm': OTHER,
        },
    )
    assert res.status_code == 200 and f'"{name}"' in res.text, res.text


def test_migrates_single_admin(tmp_path: Path) -> None:
    """The admin.json of earlier versions becomes an admin user."""
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'admin.json').write_text(
        json.dumps(
            {'username': 'carlos', 'hash': PasswordHasher().hash(PASSWORD),
             'changed': 100}
        )
    )
    app = _app(tmp_path, admin_password='')
    assert not (data / 'admin.json').exists()
    assert (data / 'admin.json.migrated').exists()
    with TestClient(app) as client:
        _login(client, 'carlos')
        assert client.get('/users').status_code == 200
    user = UserStore(data).get('carlos')
    assert user is not None and user.role == 'admin' and user.source == 'local'


def test_roles(tmp_path: Path) -> None:
    """Viewers only read, without secrets; editors edit; admins manage users."""
    app = _app(tmp_path)
    with TestClient(app) as admin:
        csrf = _login(admin)
        _add_user(admin, csrf, 'ed', 'editor')
        _add_user(admin, csrf, 'vic', 'viewer')

    with TestClient(app) as viewer:
        csrf = _login(viewer, 'vic', OTHER)
        page = viewer.get('/recipients')
        assert page.status_code == 200
        assert 'secret-webhook-token' not in page.text
        assert 'discord://' in page.text and 'Add a recipient' not in page.text
        page = viewer.get('/recipients/edit?key=alerts')
        assert page.status_code == 200
        assert 'secret-webhook-token' not in page.text and 'view-only' in page.text
        assert viewer.get('/server').status_code == 200
        for path in ('/yaml', '/logins', '/backups', '/download', '/users', '/signin'):
            assert viewer.get(path).status_code == 403, path
        assert viewer.get('/api/services').status_code == 403
        res = viewer.post(
            '/recipients/delete', data={'csrf': csrf, 'key': 'alerts'}
        )
        assert res.status_code == 403
        assert 'alerts' in (tmp_path / 'config' / 'msgflock.conf').read_text()

    with TestClient(app) as editor:
        _login(editor, 'ed', OTHER)
        page = editor.get('/recipients/edit?key=alerts')
        assert 'secret-webhook-token' in page.text
        assert editor.get('/yaml').status_code == 200
        assert editor.get('/users').status_code == 403
        nav = editor.get('/').text
        assert 'href="/yaml"' in nav and 'href="/users"' not in nav


def test_user_admin_rules(tmp_path: Path) -> None:
    """The last admin stays; role changes apply at once; disabling signs out."""
    app = _app(tmp_path)
    with TestClient(app) as admin, TestClient(app) as other:
        csrf = _login(admin)
        res = admin.post(
            '/users',
            data={'csrf': csrf, 'action': 'role', 'name': 'admin', 'role': 'editor'},
        )
        assert res.status_code == 400 and 'at least one enabled admin' in res.text
        res = admin.post(
            '/users', data={'csrf': csrf, 'action': 'delete', 'name': 'admin'}
        )
        assert res.status_code == 400

        _add_user(admin, csrf, 'ed', 'editor')
        _login(other, 'ed', OTHER)
        assert other.get('/yaml').status_code == 200
        admin.post(
            '/users',
            data={'csrf': csrf, 'action': 'role', 'name': 'ed', 'role': 'viewer'},
        )
        # A new role applies to open sessions at once.
        assert other.get('/yaml').status_code == 403
        assert other.get('/recipients').status_code == 200

        admin.post('/users', data={'csrf': csrf, 'action': 'disable', 'name': 'ed'})
        assert other.get('/', follow_redirects=False).status_code == 303
        page = other.get('/login')
        res = other.post(
            '/login',
            data={'csrf': _csrf(page.text), 'username': 'ed', 'password': OTHER},
        )
        assert res.status_code == 401


def test_signin_settings_show_env_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Environment overrides are listed, secrets only as set."""
    monkeypatch.setenv('MSGFLOCK_WEB_OIDC_CLIENT_SECRET', 'super-secret-value')
    monkeypatch.setenv('MSGFLOCK_WEB_OIDC_CLIENT_ID', 'msgflock')
    app = _app(tmp_path)
    with TestClient(app) as client:
        csrf = _login(client)
        page = client.get('/signin').text
        assert 'MSGFLOCK_WEB_OIDC_CLIENT_SECRET' in page
        assert 'super-secret-value' not in page
        assert '<code>msgflock</code>' in page
        res = client.post(
            '/signin',
            data={
                'csrf': csrf, 'local_login': 'on', 'oidc_enabled': 'on',
                'oidc_issuer': 'https://idp.example', 'oidc_client_id': 'ignored',
                'oidc_scopes': 'openid groups', 'oidc_groups_claim': 'groups',
                'oidc_username_claim': 'preferred_username',
                'header_user': 'Remote-User',
            },
        )
        assert res.status_code == 200, res.text
        saved = json.loads((tmp_path / 'data' / 'auth.json').read_text())
        assert saved['oidc_issuer'] == 'https://idp.example'
        assert 'oidc_client_id' not in saved  # set by the environment
        assert 'oidc_client_secret' not in saved

        res = client.post(
            '/signin', data={'csrf': csrf, 'header_enabled': 'on', 'local_login': 'on'}
        )
        assert res.status_code == 400 and 'proxies' in res.text
        res = client.post('/signin', data={'csrf': csrf})
        assert res.status_code == 400 and 'nobody could sign in' in res.text


def _header_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('MSGFLOCK_WEB_HEADER_AUTH', 'on')
    monkeypatch.setenv('MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES', '10.0.0.0/8')
    monkeypatch.setenv('MSGFLOCK_WEB_ADMIN_GROUPS', 'admins')
    monkeypatch.setenv('MSGFLOCK_WEB_VIEWER_GROUPS', 'Family, Friends')


def test_trusted_headers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Proxy headers sign people in, only from trusted proxies."""
    _header_env(monkeypatch)
    app = _app(tmp_path)
    headers = {'Remote-User': 'bob', 'Remote-Groups': 'users,admins'}
    with TestClient(app, client=('10.0.0.5', 1234)) as proxy:
        res = proxy.get('/users', headers=headers)
        assert res.status_code == 200 and 'bob' in res.text
        # The group decides the role at every request.
        res = proxy.get(
            '/users', headers={'Remote-User': 'bob', 'Remote-Groups': 'friends'}
        )
        assert res.status_code == 403
        assert proxy.get('/recipients', headers={'Remote-User': 'bob',
                                                 'Remote-Groups': 'friends'}
                         ).status_code == 200
        # Without the header the proxy session ends.
        res = proxy.get('/', follow_redirects=False)
        assert res.status_code == 303
        # Someone in no mapped group gets no access.
        res = proxy.get('/', headers={'Remote-User': 'eve', 'Remote-Groups': 'x'})
        assert res.status_code == 403 and 'no access' in res.text.lower()
    user = UserStore(tmp_path / 'data').get('bob')
    assert user is not None and user.source == 'header'

    with TestClient(app, client=('192.168.1.9', 1234)) as direct:
        res = direct.get('/', headers=headers, follow_redirects=False)
        assert res.status_code == 303 and res.headers['location'] == '/login'


def test_forwarded_for_does_not_fake_the_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X-Forwarded-For from a trusted forwarder doesn't make a request look
    like it came from the header proxy."""
    _header_env(monkeypatch)
    app = _app(tmp_path, forwarded_allow_ips='192.168.1.9')
    with TestClient(app, client=('192.168.1.9', 1)) as client:
        res = client.get(
            '/',
            headers={'Remote-User': 'bob', 'Remote-Groups': 'admins',
                     'X-Forwarded-For': '10.0.0.5'},
            follow_redirects=False,
        )
        assert res.status_code == 303


def test_password_login_can_be_turned_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With password sign-in off, the form is gone and posts are refused."""
    _header_env(monkeypatch)
    monkeypatch.setenv('MSGFLOCK_WEB_LOCAL_LOGIN', 'off')
    app = _app(tmp_path)
    with TestClient(app) as client:
        page = client.get('/login')
        assert 'name="password"' not in page.text
        res = client.post(
            '/login',
            data={'csrf': _csrf(page.text), 'username': 'admin', 'password': PASSWORD},
        )
        assert res.status_code == 403


def test_admin_reset_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MSGFLOCK_WEB_ADMIN_RESET sets the admin password again."""
    _app(tmp_path)
    monkeypatch.setenv('MSGFLOCK_WEB_ADMIN_RESET', '1')
    app = _app(tmp_path, admin_password=OTHER)
    with TestClient(app) as client:
        _login(client, 'admin', OTHER)


# ---- OpenID Connect ----

ISSUER = 'https://idp.example/app'


class FakeProvider:
    """An OpenID Connect provider answering through httpx.MockTransport."""

    def __init__(self) -> None:
        self.key = RSAKey.generate_key(2048, parameters={'kid': 'k1'})
        self.claims: dict[str, typ.Any] = {}
        self.challenge = ''
        self.nonce = ''
        self.token_requests: list[dict[str, list[str]]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == ISSUER + '/.well-known/openid-configuration':
            return httpx.Response(200, json={
                'issuer': ISSUER,
                'authorization_endpoint': ISSUER + '/authorize',
                'token_endpoint': ISSUER + '/token',
                'jwks_uri': ISSUER + '/jwks',
                'userinfo_endpoint': ISSUER + '/userinfo',
                'id_token_signing_alg_values_supported': ['RS256'],
            })
        if url == ISSUER + '/jwks':
            return httpx.Response(200, json={'keys': [self.key.as_dict(private=False)]})
        if url == ISSUER + '/token':
            form = parse_qs(request.content.decode())
            self.token_requests.append(form)
            verifier = form['code_verifier'][0]
            digest = hashlib.sha256(verifier.encode()).digest()
            expected = base64.urlsafe_b64encode(digest).rstrip(b'=').decode()
            if expected != self.challenge or form['code'] != ['good-code']:
                return httpx.Response(400, json={'error': 'invalid_grant'})
            now = int(time.time())
            claims = {
                'iss': ISSUER, 'aud': 'msgflock', 'sub': 'u-1', 'iat': now,
                'exp': now + 300, 'nonce': self.nonce,
            }
            claims.update(self.claims)
            token = jwt.encode({'alg': 'RS256', 'kid': 'k1'}, claims, self.key)
            return httpx.Response(
                200,
                json={'id_token': token, 'access_token': 'at', 'token_type': 'Bearer'},
            )
        if url == ISSUER + '/userinfo':
            return httpx.Response(200, json={'sub': 'u-1', 'groups': ['mail-admins']})
        return httpx.Response(404)


@pytest.fixture
def oidc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('MSGFLOCK_WEB_OIDC', 'on')
    monkeypatch.setenv('MSGFLOCK_WEB_OIDC_NAME', 'Authentik')
    monkeypatch.setenv('MSGFLOCK_WEB_OIDC_ISSUER', ISSUER)
    monkeypatch.setenv('MSGFLOCK_WEB_OIDC_CLIENT_ID', 'msgflock')
    monkeypatch.setenv('MSGFLOCK_WEB_OIDC_CLIENT_SECRET', 'shh')
    monkeypatch.setenv('MSGFLOCK_WEB_ADMIN_GROUPS', 'mail-admins')
    provider = FakeProvider()
    app = _app(tmp_path)
    app.state.oidc.transport = httpx.MockTransport(provider.handler)
    with TestClient(app) as client:
        yield client, provider


def _start(client: TestClient, provider: FakeProvider) -> str:
    res = client.get('/auth/oidc/login', follow_redirects=False)
    assert res.status_code == 303
    location = urlsplit(res.headers['location'])
    assert location.netloc == 'idp.example'
    params = {k: v[0] for k, v in parse_qs(location.query).items()}
    assert params['code_challenge_method'] == 'S256'
    assert params['redirect_uri'] == 'http://testserver/auth/oidc/callback'
    provider.challenge = params['code_challenge']
    provider.nonce = params['nonce']
    return params['state']


def test_oidc_sign_in(oidc: typ.Any) -> None:
    """A user in the admin group signs in and becomes an admin."""
    client, provider = oidc
    assert 'Sign in with Authentik' in client.get('/login').text
    provider.claims = {'preferred_username': 'carol', 'email': 'c@example.com',
                       'groups': ['Mail-Admins']}
    state = _start(client, provider)
    res = client.get(f'/auth/oidc/callback?code=good-code&state={state}')
    assert res.status_code == 200 and 'http-equiv="refresh"' in res.text
    page = client.get('/users')
    assert page.status_code == 200 and 'carol' in page.text
    assert provider.token_requests[0].get('client_secret') is None  # sent as basic


def test_oidc_groups_from_userinfo(oidc: typ.Any) -> None:
    """Groups missing from the ID token are read from userinfo."""
    client, provider = oidc
    provider.claims = {'preferred_username': 'dave'}
    state = _start(client, provider)
    client.get(f'/auth/oidc/callback?code=good-code&state={state}')
    assert client.get('/users').status_code == 200


def test_oidc_refusals(oidc: typ.Any) -> None:
    """Bad state, a wrong nonce and users without a role are refused."""
    client, provider = oidc
    _start(client, provider)
    res = client.get('/auth/oidc/callback?code=good-code&state=forged')
    assert res.status_code == 400 and 'expired' in res.text
    assert client.get('/', follow_redirects=False).status_code == 303

    state = _start(client, provider)
    provider.nonce = 'other'
    provider.claims = {'preferred_username': 'carol', 'groups': ['mail-admins']}
    res = client.get(f'/auth/oidc/callback?code=good-code&state={state}')
    assert res.status_code == 400 and 'not valid' in res.text

    state = _start(client, provider)
    provider.claims = {'preferred_username': 'zed', 'groups': ['nobody']}
    res = client.get(f'/auth/oidc/callback?code=good-code&state={state}')
    assert res.status_code == 403 and 'no access' in res.text.lower()

    # A provider user cannot take over a password account of the same name.
    state = _start(client, provider)
    provider.claims = {'preferred_username': 'admin', 'groups': ['mail-admins']}
    res = client.get(f'/auth/oidc/callback?code=good-code&state={state}')
    assert res.status_code == 403 and 'password account' in res.text
