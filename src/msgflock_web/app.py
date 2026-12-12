"""
The web application: login, forms for every part of the MsgFlock
configuration, a raw YAML editor, backups and test sends.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import os
import secrets
import smtplib
import ssl
import time
import typing as typ
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.middleware.sessions import SessionMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from msgflock import activity
from msgflock.simple_router import DEFAULT_DOMAIN, INPUTS
from msgflock_web import catalog
from msgflock_web.auth import (
    ROLE_LABELS,
    ROLES,
    SOURCES,
    Throttle,
    User,
    UserStore,
    check_password,
    role_at_least,
    secret_key,
)
from msgflock_web.authconfig import (
    OPTIONS,
    TRUE,
    AuthConfig,
    check as check_auth,
    ip_in,
    map_role,
    parse_networks,
    split_groups,
)
from msgflock_web.configfile import (
    BODY_FORMATS,
    TEMPLATE_VARS,
    TLS_MODES,
    ConfigStore,
    EnvVar,
    MsgFlockFile,
    Recipient,
    UrlEntry,
    ValidationResult,
    dump_yaml,
    explain_route,
    from_field,
    parse_yaml,
    redact,
    split_patterns,
    to_field,
    validate_text,
)
from msgflock_web.oidc import OidcClient, OidcError, claim_groups, pkce_pair
from msgflock_web.settings import Settings

_logger = logging.getLogger(__name__)

THEMES = ('auto', 'light', 'dark')
THEME_COOKIE = 'msgflock_theme'
OIDC_COOKIE = 'msgflock_oidc'


def _theme(request: Request) -> str:
    """The color theme the browser chose: auto (system setting), light or dark."""
    theme = request.cookies.get(THEME_COOKIE, 'auto')
    return theme if theme in THEMES else 'auto'


CONDITION_NAMES = {
    'input': 'arrives through',
    'login': 'login',
    'from': 'sender',
    'subject': 'subject',
}
_HERE = Path(__file__).parent


class LoginRequired(Exception):
    """Raised when a page needs a logged-in admin."""


class CsrfFailed(Exception):
    """Raised when a form post has no valid CSRF token."""


class Forbidden(Exception):
    """Raised when the signed-in user's role does not allow a page."""


class NoAccess(Exception):
    """Raised when single sign-on vouched for a user who has no access."""


class PeerMiddleware:
    """Remembers the address of the direct peer before the proxy headers
    middleware replaces it with the forwarded client address, so trusted
    header sign-in can check which proxy a request came from."""

    def __init__(self, app: typ.Any) -> None:
        self.app = app

    async def __call__(self, scope: typ.Any, receive: typ.Any, send: typ.Any) -> None:
        if scope['type'] in ('http', 'websocket'):
            client = scope.get('client')
            scope.setdefault('state', {})['peer'] = client[0] if client else ''
        await self.app(scope, receive, send)


def mask_url(url: typ.Any) -> str:
    """Show only the service of an Apprise URL, for viewers: tokens are often
    in the path, not only in the user and password part."""
    if isinstance(url, EnvVar):
        return f'!env_var {url.name}'
    text = str(url)
    scheme, sep, _rest = text.partition('://')
    return f'{scheme}://…' if sep else '…'


def create_app(
    settings: typ.Optional[Settings] = None,
    on_saved: typ.Optional[typ.Callable[[], typ.Any]] = None,
) -> FastAPI:
    """Build the application. `on_saved` is called after the config file is
    written, so a MsgFlock running in the same process can reload it."""
    settings = settings or Settings.from_env()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    users = UserStore(settings.data_dir)
    authcfg = AuthConfig(settings.data_dir)
    oidc = OidcClient()
    store = ConfigStore(
        settings.config_path, settings.data_dir / 'backups', keep=settings.backups
    )
    throttle = Throttle()
    templates = Jinja2Templates(directory=str(_HERE / 'templates'))
    templates.env.filters['when'] = lambda ts: time.strftime(
        '%Y-%m-%d %H:%M UTC', time.gmtime(int(ts))
    )
    templates.env.filters['iso'] = lambda ts: time.strftime(
        '%Y-%m-%dT%H:%M:%SZ', time.gmtime(int(ts))
    )
    templates.env.filters['kb'] = _size
    log: typ.Optional[activity.ActivityLog] = None
    if settings.activity_path is not None:
        try:
            log = activity.open_log(settings.activity_path)
        except Exception:  # pylint: disable=broad-except
            _logger.exception(
                'Could not open the message log at %s', settings.activity_path
            )

    for problem in authcfg.env_errors():
        _logger.error('Sign-in settings: %s', problem)
    reset = os.environ.get('MSGFLOCK_WEB_ADMIN_RESET', '').strip().lower() in TRUE
    if settings.admin_password and (reset or not users.configured()):
        users.reset_admin(settings.admin_user, settings.admin_password)
        if reset:
            _logger.warning(
                'Reset the password of admin "%s" from the environment. Remove '
                'MSGFLOCK_WEB_ADMIN_RESET so it is not reset at every start.',
                settings.admin_user,
            )
        else:
            _logger.info(
                'Created admin account "%s" from the environment', settings.admin_user
            )
    elif not users.configured():
        if authcfg.get('oidc_enabled') or authcfg.get('header_enabled'):
            _logger.warning(
                'No users yet. Sign in with single sign-on as a member of an '
                'admin group, or create a password admin with this setup '
                'token: %s',
                users.setup_token(),
            )
        else:
            _logger.warning(
                'No admin account yet. Open the web interface and use this '
                'setup token to create one: %s',
                users.setup_token(),
            )

    app = FastAPI(title='MsgFlock', docs_url=None, redoc_url=None, openapi_url=None)
    app.state.oidc = oidc
    app.state.users = users
    app.state.authcfg = authcfg
    app.mount('/static', StaticFiles(directory=str(_HERE / 'static')), name='static')
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret_key(settings.data_dir),
        session_cookie='msgflock_session',
        max_age=int(settings.session_hours * 3600),
        same_site='strict',
        https_only=settings.secure_cookies,
    )
    # uvicorn runs without its own proxy header handling (see server.py), so
    # the direct peer can be remembered first.
    app.add_middleware(
        ProxyHeadersMiddleware,
        trusted_hosts=settings.forwarded_allow_ips or '127.0.0.1',
    )
    app.add_middleware(PeerMiddleware)
    oidc_state = URLSafeTimedSerializer(
        secret_key(settings.data_dir), salt='msgflock-oidc'
    )
    untrusted_warned: set[str] = set()

    @app.middleware('http')
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; "
            "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
            "form-action 'self'; base-uri 'none'; object-src 'none'"
        )
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        if not request.url.path.startswith('/static'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, _exc: LoginRequired):
        if request.url.path.startswith('/api/'):
            return JSONResponse({'error': 'login required'}, status_code=401)
        return RedirectResponse(
            '/setup' if needs_setup() else '/login', status_code=303
        )

    @app.exception_handler(Forbidden)
    async def _forbidden(request: Request, _exc: Forbidden):
        if request.url.path.startswith('/api/'):
            return JSONResponse({'error': 'not allowed'}, status_code=403)
        return render(request, 'forbidden.html', status_code=403)

    @app.exception_handler(NoAccess)
    async def _no_access(request: Request, exc: NoAccess):
        request.session.clear()
        return render(
            request, 'no_access.html', message=str(exc), status_code=403
        )

    @app.exception_handler(CsrfFailed)
    async def _csrf_failed(_request: Request, _exc: CsrfFailed):
        return PlainTextResponse(
            'The form expired or did not come from this site. '
            'Go back, reload the page and try again.',
            status_code=403,
        )

    # ---- helpers ----

    def needs_setup() -> bool:
        """True while there is no user and no single sign-on to create one."""
        return not users.configured() and not (
            authcfg.get('oidc_enabled') or authcfg.get('header_enabled')
        )

    def start_session(request: Request, user_: User, how: str) -> None:
        request.session.clear()
        request.session.update(
            {'user': user_.name, 'auth': how, 'since': int(time.time()) + 1}
        )

    def header_user(request: Request) -> typ.Optional[User]:
        """The user a trusted proxy names in its headers, signing them in."""
        values = authcfg.values()
        if not values['header_enabled']:
            return None
        name = request.headers.get(str(values['header_user']), '').strip()
        if not name:
            return None
        peer = str(request.scope.get('state', {}).get('peer', ''))
        try:
            proxies = parse_networks(str(values['header_proxies']))
        except ValueError:
            proxies = []
        if not ip_in(peer, proxies):
            if peer not in untrusted_warned and len(untrusted_warned) < 1000:
                untrusted_warned.add(peer)
                _logger.warning(
                    'Ignored the %s header from %s, which is not a trusted '
                    'proxy (MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES)',
                    values['header_user'],
                    peer,
                )
            return None
        groups = split_groups(request.headers.get(str(values['header_groups']), ''))
        role = map_role(groups, values)
        email = request.headers.get(str(values['header_email']), '').strip()
        session = request.session
        known = users.get(name)
        current = (
            known is not None
            and session.get('user') == name
            and session.get('auth') == 'header'
            and session.get('since', 0) >= known.changed
            and not known.disabled
            and (role == known.role if role else known.role_from == 'manual')
        )
        if current:
            return known
        try:
            signed = users.external_login(name, 'header', role, email)
        except (PermissionError, ValueError) as exc:
            raise NoAccess(str(exc)) from exc
        _logger.info('Signed in "%s" (%s) through proxy headers', name, signed.role)
        start_session(request, signed, 'header')
        return signed

    def need(request: Request, role: str = 'viewer') -> User:
        """The signed-in user, who must have at least `role`."""
        found = header_user(request)
        if found is None:
            session = request.session
            name = session.get('user')
            if not name:
                raise LoginRequired()
            found = users.get(str(name))
            if (
                found is None
                or found.disabled
                or session.get('since', 0) < found.changed
                or session.get('auth') == 'header'
            ):
                # A proxy session ends when the proxy stops sending headers.
                session.clear()
                raise LoginRequired()
        request.state.user = found
        if not role_at_least(found.role, role):
            raise Forbidden()
        return found

    def csrf_token(request: Request) -> str:
        token = request.session.get('csrf')
        if not token:
            token = secrets.token_urlsafe(32)
            request.session['csrf'] = token
        return str(token)

    def check_origin(request: Request) -> None:
        origin = request.headers.get('origin')
        if origin and origin != 'null':
            if urlsplit(origin).netloc != request.headers.get('host', ''):
                raise CsrfFailed()

    async def form(request: Request) -> typ.Any:
        check_origin(request)
        data = await request.form()
        sent = str(data.get('csrf', ''))
        if not sent or not secrets.compare_digest(
            sent, request.session.get('csrf', '')
        ):
            raise CsrfFailed()
        return data

    def flash(request: Request, message: str, kind: str = 'ok') -> None:
        request.session.setdefault('flash', []).append([kind, message])

    def render(
        request: Request, name: str, status_code: int = 200, **context: typ.Any
    ) -> HTMLResponse:
        current = getattr(request.state, 'user', None)
        context.update(
            {
                'csrf': csrf_token(request),
                'flashes': request.session.pop('flash', []),
                'user': request.session.get('user'),
                'role': getattr(current, 'role', ''),
                'can_edit': role_at_least(getattr(current, 'role', ''), 'editor'),
                'is_admin': role_at_least(getattr(current, 'role', ''), 'admin'),
                'path': request.url.path,
                'request_host': request.url.hostname or 'msgflock',
                'theme': _theme(request),
            }
        )
        return templates.TemplateResponse(
            request, name, context, status_code=status_code
        )

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else 'unknown'

    def load_doc(request: Request) -> typ.Optional[MsgFlockFile]:
        try:
            return store.load()
        except Exception as exc:  # pylint: disable=broad-except
            flash(
                request,
                f'The config file could not be read as YAML ({exc}). '
                'Fix it in the YAML editor first.',
                'error',
            )
            return None

    def save(text: str) -> ValidationResult:
        result = validate_text(text)
        if result.ok:
            store.write_text(text)
            if on_saved is not None:
                try:
                    on_saved()
                except Exception:  # pylint: disable=broad-except
                    _logger.exception('Applying the saved configuration failed')
        return result

    def redirect(url: str) -> RedirectResponse:
        return RedirectResponse(url, status_code=303)

    def restart_note(before: dict[str, str], after: dict[str, str]) -> bool:
        keys = (
            'listen_host',
            'listen_port',
            'tls_mode',
            'tls_certfile',
            'tls_keyfile',
            'smtp_hostname',
            'import_code',
            'smtp_enabled',
            'http_enabled',
            'http_host',
            'http_port',
            'http_certfile',
            'http_keyfile',
        )
        return any(before.get(k) != after.get(k) for k in keys)

    # ---- setup and login ----

    @app.get('/healthz', include_in_schema=False)
    async def healthz() -> PlainTextResponse:
        return PlainTextResponse('ok')

    @app.get('/setup')
    async def setup_page(request: Request):
        if users.configured():
            return redirect('/login')
        return render(request, 'setup.html', username='admin', errors=[])

    @app.post('/setup')
    async def setup_submit(request: Request):
        if users.configured():
            return redirect('/login')
        data = await form(request)
        errors = []
        username = str(data.get('username', '')).strip() or 'admin'
        password = str(data.get('password', ''))
        if throttle.locked_for(client_ip(request)):
            errors.append('Too many attempts. Wait a few minutes and try again.')
        elif not secrets.compare_digest(
            str(data.get('token', '')).strip(), users.setup_token()
        ):
            throttle.failure(client_ip(request))
            errors.append(
                'The setup token is wrong. It is printed in the log of the '
                'web interface container.'
            )
        elif password != str(data.get('confirm', '')):
            errors.append('The passwords do not match.')
        else:
            try:
                created = await asyncio.to_thread(
                    users.add_local, username, password, 'admin'
                )
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            return render(
                request, 'setup.html', username=username, errors=errors, status_code=400
            )
        start_session(request, created, 'local')
        flash(request, 'Admin account created.')
        return redirect('/')

    def login_response(
        request: Request,
        username: str = '',
        error: typ.Optional[str] = None,
        status_code: int = 200,
    ) -> HTMLResponse:
        values = authcfg.values()
        return render(
            request,
            'login.html',
            username=username,
            error=error,
            local_login=values['local_login'],
            oidc_enabled=values['oidc_enabled'],
            oidc_name=values['oidc_name'],
            header_enabled=values['header_enabled'],
            no_users=not users.configured(),
            status_code=status_code,
        )

    @app.get('/favicon.ico', include_in_schema=False)
    async def favicon():
        return FileResponse(_HERE / 'static' / 'favicon.ico')

    @app.get('/login')
    async def login_page(request: Request):
        if needs_setup():
            return redirect('/setup')
        try:
            if header_user(request) is not None:
                return redirect('/')
        except NoAccess:
            pass
        return login_response(request)

    @app.post('/login')
    async def login_submit(request: Request):
        data = await form(request)
        username = str(data.get('username', '')).strip()
        password = str(data.get('password', ''))
        if not authcfg.get('local_login'):
            return login_response(
                request,
                username,
                'Password sign-in is turned off. Use single sign-on.',
                403,
            )
        client = client_ip(request)
        wait = throttle.locked_for(client)
        if wait:
            return login_response(
                request,
                username,
                f'Too many failed logins. Try again in {int(wait) + 1} s.',
                429,
            )
        found = await asyncio.to_thread(users.verify, username, password)
        if found is None:
            throttle.failure(client)
            _logger.warning('Failed login for "%s" from %s', username, client)
            return login_response(
                request, username, 'Wrong user name or password.', 401
            )
        throttle.success(client)
        await asyncio.to_thread(users.signed_in, found.name)
        start_session(request, found, 'local')
        return redirect('/')

    # ---- OpenID Connect ----

    def oidc_redirect_uri(request: Request) -> str:
        configured = str(authcfg.get('oidc_redirect_url'))
        if configured:
            return configured
        return f'{request.url.scheme}://{request.url.netloc}/auth/oidc/callback'

    @app.get('/auth/oidc/login')
    async def oidc_login(request: Request):
        values = authcfg.values()
        if not values['oidc_enabled']:
            return redirect('/login')
        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(24)
        verifier, challenge = pkce_pair()
        redirect_uri = oidc_redirect_uri(request)
        try:
            target = await oidc.authorize_url(
                values, redirect_uri, state, nonce, challenge
            )
        except OidcError as exc:
            _logger.warning('OpenID Connect sign-in could not start: %s', exc)
            return login_response(request, error=str(exc), status_code=502)
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(
            OIDC_COOKIE,
            oidc_state.dumps(
                {'state': state, 'nonce': nonce, 'verifier': verifier,
                 'redirect': redirect_uri}
            ),
            max_age=600,
            path='/auth/oidc',
            httponly=True,
            samesite='lax',
            secure=settings.secure_cookies,
        )
        return response

    @app.get('/auth/oidc/callback')
    async def oidc_callback(request: Request):
        values = authcfg.values()
        query = request.query_params
        try:
            saved = oidc_state.loads(
                request.cookies.get(OIDC_COOKIE, ''), max_age=600
            )
        except BadSignature:
            saved = None
        error: typ.Optional[str] = None
        if not values['oidc_enabled']:
            error = 'Single sign-on is turned off.'
        elif query.get('error'):
            error = (
                'The identity provider did not sign you in: '
                + str(query.get('error_description') or query.get('error'))
            )
        elif not isinstance(saved, dict) or not secrets.compare_digest(
            str(query.get('state', '')), str(saved.get('state', ''))
        ):
            error = 'The sign-in expired or was started elsewhere. Try again.'
        if error is None and isinstance(saved, dict):
            try:
                claims = await oidc.finish(
                    values,
                    str(saved['redirect']),
                    str(query.get('code', '')),
                    str(saved['verifier']),
                    str(saved['nonce']),
                )
                name = str(
                    claims.get(str(values['oidc_username_claim']))
                    or claims.get('email')
                    or ''
                ).strip()
                if not name:
                    raise OidcError(
                        'The identity provider sent no '
                        f'"{values["oidc_username_claim"]}" claim.'
                    )
                groups = claim_groups(claims, str(values['oidc_groups_claim']))
                role = map_role(groups, values)
                email = claims.get('email')
                signed = await asyncio.to_thread(
                    users.external_login,
                    name,
                    'oidc',
                    role,
                    email if isinstance(email, str) else '',
                )
            except OidcError as exc:
                _logger.warning('OpenID Connect sign-in failed: %s', exc)
                error = str(exc)
            except (PermissionError, ValueError) as exc:
                _logger.warning('OpenID Connect sign-in refused: %s', exc)
                response = render(
                    request, 'no_access.html', message=str(exc), status_code=403
                )
                response.delete_cookie(OIDC_COOKIE, path='/auth/oidc')
                return response
        if error is not None:
            response = login_response(request, error=error, status_code=400)
            response.delete_cookie(OIDC_COOKIE, path='/auth/oidc')
            return response
        _logger.info('Signed in "%s" (%s) through OpenID Connect', name, signed.role)
        start_session(request, signed, 'oidc')
        # The session cookie is SameSite=Strict, so it is not sent on a
        # redirect that started at the identity provider. A page that moves
        # on by itself makes the next request a same-site one.
        response = render(request, 'continue.html', target='/')
        response.delete_cookie(OIDC_COOKIE, path='/auth/oidc')
        return response

    @app.post('/theme')
    async def set_theme(request: Request):
        data = await form(request)
        theme = str(data.get('theme', ''))
        if theme not in THEMES:
            theme = 'auto'
        back = urlsplit(request.headers.get('referer', ''))
        # Only go back to a page of this site (no open redirect).
        target = back.path or '/'
        if (
            not target.startswith('/')
            or target.startswith('//')
            or '\\' in target
            or (back.netloc and back.netloc != request.url.netloc)
        ):
            target = '/'
        if back.query and target != '/':
            target += '?' + back.query
        response = redirect(target)
        response.set_cookie(
            THEME_COOKIE,
            theme,
            max_age=400 * 24 * 3600,
            samesite='lax',
            secure=settings.secure_cookies,
        )
        return response

    @app.post('/logout')
    async def logout(request: Request):
        await form(request)
        how = request.session.get('auth')
        request.session.clear()
        logout_url = str(authcfg.get('header_logout_url'))
        if how == 'header' and logout_url.startswith(('https://', 'http://')):
            return redirect(logout_url)
        if how == 'header':
            return render(request, 'signed_out.html')
        return redirect('/login')

    @app.get('/account')
    async def account_page(request: Request):
        me = need(request, 'viewer')
        return render(
            request, 'account.html', errors=[], me=me, sources=SOURCES,
            role_labels=ROLE_LABELS,
        )

    @app.post('/account')
    async def account_submit(request: Request):
        me = need(request, 'viewer')
        data = await form(request)
        errors = []
        if not me.has_password:
            errors.append('You sign in through single sign-on, without a password.')
        elif await asyncio.to_thread(
            users.verify, me.name, str(data.get('current', ''))
        ) is None:
            errors.append('The current password is wrong.')
        elif str(data.get('password', '')) != str(data.get('confirm', '')):
            errors.append('The new passwords do not match.')
        else:
            try:
                check_password(str(data.get('password', '')))
                me = await asyncio.to_thread(
                    users.update, me.name, password=str(data.get('password'))
                )
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            return render(
                request, 'account.html', errors=errors, me=me, sources=SOURCES,
                role_labels=ROLE_LABELS, status_code=400,
            )
        start_session(request, me, 'local')
        flash(request, 'Password changed. Other sessions were signed out.')
        return redirect('/')

    # ---- users (admins only) ----

    def users_response(
        request: Request, errors: list[str], status_code: int = 200
    ) -> HTMLResponse:
        return render(
            request,
            'users.html',
            users=users.all(),
            roles=ROLES,
            role_labels=ROLE_LABELS,
            sources=SOURCES,
            me=request.state.user,
            sso=authcfg.get('oidc_enabled') or authcfg.get('header_enabled'),
            errors=errors,
            status_code=status_code,
        )

    @app.get('/users')
    async def users_page(request: Request):
        need(request, 'admin')
        return users_response(request, [])

    @app.post('/users')
    async def users_submit(request: Request):
        me = need(request, 'admin')
        data = await form(request)
        action = str(data.get('action', ''))
        name = str(data.get('name', '')).strip()
        role = str(data.get('role', ''))
        message = ''
        try:
            if action == 'add':
                source = str(data.get('source', 'local'))
                if source == 'local':
                    password = str(data.get('password', ''))
                    if password != str(data.get('confirm', '')):
                        raise ValueError('The passwords do not match.')
                    await asyncio.to_thread(users.add_local, name, password, role)
                else:
                    users.add_external(name, role, source)
                message = f'Added {ROLE_LABELS.get(role, role).lower()} "{name}".'
            elif action == 'role':
                users.update(name, role=role)
                message = f'"{name}" is now {ROLE_LABELS.get(role, role).lower()}.'
            elif action in ('disable', 'enable'):
                if name == me.name:
                    raise ValueError('You cannot disable your own account.')
                users.update(name, disabled=action == 'disable')
                message = f'{action.capitalize()}d "{name}".'
            elif action == 'password':
                password = str(data.get('password', ''))
                await asyncio.to_thread(users.update, name, password=password)
                message = f'Set a new password for "{name}". Their sessions ended.'
            elif action == 'delete':
                if name == me.name:
                    raise ValueError('You cannot delete your own account.')
                users.delete(name)
                message = f'Deleted "{name}".'
            else:
                raise ValueError('Unknown action.')
        except ValueError as exc:
            return users_response(request, [str(exc)], status_code=400)
        _logger.info('User admin by "%s": %s', me.name, message)
        flash(request, message)
        return redirect('/users')

    # ---- sign-in settings (admins only) ----

    def signin_response(
        request: Request,
        errors: list[str],
        values: typ.Optional[dict[str, typ.Any]] = None,
        status_code: int = 200,
    ) -> HTMLResponse:
        current = authcfg.values()
        shown = dict(current)
        if values:
            shown.update(values)
        shown['oidc_client_secret'] = ''
        return render(
            request,
            'signin.html',
            opts={o.key: o for o in OPTIONS},
            values=shown,
            secret_set=bool(current['oidc_client_secret']),
            overridden={o.key for o in OPTIONS if authcfg.overridden(o.key)},
            overrides=authcfg.overrides(),
            env_errors=authcfg.env_errors(),
            problems=[] if errors else check_auth(current),
            roles=ROLES,
            role_labels=ROLE_LABELS,
            callback=oidc_redirect_uri(request),
            peer=str(request.scope.get('state', {}).get('peer', '')),
            errors=errors,
            status_code=status_code,
        )

    @app.get('/signin')
    async def signin_page(request: Request):
        need(request, 'admin')
        return signin_response(request, [])

    @app.post('/signin')
    async def signin_submit(request: Request):
        me = need(request, 'admin')
        data = await form(request)
        if data.get('action') == 'check':
            issuer = str(authcfg.get('oidc_issuer'))
            try:
                meta = await oidc.metadata(issuer)
                flash(request, f'Found the provider {meta["issuer"]}.')
            except OidcError as exc:
                flash(request, str(exc), 'error')
            return redirect('/signin')
        errors = authcfg.save(data)
        if errors:
            submitted: dict[str, typ.Any] = {k: data.get(k, '') for k in data.keys()}
            for option in OPTIONS:
                if option.kind == 'bool' and not authcfg.overridden(option.key):
                    submitted[option.key] = str(data.get(option.key, '')) in TRUE
            return signin_response(request, errors, submitted, status_code=400)
        _logger.info('Sign-in settings changed by "%s"', me.name)
        flash(request, 'Sign-in settings saved.')
        return redirect('/signin')

    # ---- dashboard ----

    @app.get('/')
    async def dashboard(request: Request):
        need(request, 'viewer')
        text = store.read_text()
        result = validate_text(text) if text else None
        doc = None
        try:
            doc = MsgFlockFile.from_text(text)
        except Exception:  # pylint: disable=broad-except
            pass
        return render(
            request,
            'dashboard.html',
            exists=store.exists(),
            result=result,
            doc=doc,
            recipients=doc.recipients() if doc else [],
            server=doc.server() if doc else {},
            logins=doc.logins() if doc else {},
            config_path=str(store.path),
            mtime=store.mtime(),
            backups=len(store.backups()),
            tls_modes=TLS_MODES,
            apprise_version=catalog.apprise_version(),
            redact=redact,
            last_day=log.summary(time.time() - 86400) if log else None,
        )

    # ---- server settings ----

    @app.get('/server')
    async def server_page(request: Request):
        need(request, 'viewer')
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        return render(
            request, 'server.html', values=doc.server(), errors=[], tls_modes=TLS_MODES
        )

    @app.post('/server')
    async def server_submit(request: Request):
        need(request, 'editor')
        data = await form(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        before = doc.server()
        values = {k: str(data.get(k, '')) for k in before}
        errors = doc.set_server(values)
        if not errors:
            result = save(doc.to_text())
            errors = result.errors
        if errors:
            return render(
                request,
                'server.html',
                values=values,
                errors=errors,
                tls_modes=TLS_MODES,
                status_code=400,
            )
        flash(request, 'Server settings saved.')
        if restart_note(before, doc.server()):
            flash(
                request,
                'Listener, TLS, hostname and custom code changes take effect '
                'after MsgFlock restarts.',
                'warn',
            )
        return redirect('/server')

    # ---- SMTP logins ----

    def logins_page_response(
        request: Request, doc: MsgFlockFile, errors: list[str], status_code: int = 200
    ):
        return render(
            request,
            'logins.html',
            logins=doc.logins(),
            http_logins=doc.http_logins(),
            http_tokens=doc.http_tokens(),
            http_enabled=bool(doc.server().get('http_enabled')),
            errors=errors,
            EnvVar=EnvVar,
            status_code=status_code,
        )

    @app.get('/logins')
    async def logins_page(request: Request):
        need(request, 'editor')
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        return logins_page_response(request, doc, [])

    @app.post('/logins')
    async def logins_submit(request: Request):
        need(request, 'editor')
        data = await form(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        kind = 'http' if data.get('kind') == 'http' else 'smtp'
        label = 'Apprise API' if kind == 'http' else 'SMTP'
        logins = doc.http_logins() if kind == 'http' else doc.logins()
        tokens = doc.http_tokens()
        had_auth = bool(doc.logins())
        action = str(data.get('action', ''))
        username = str(data.get('username', '')).strip()
        errors: list[str] = []
        if action == 'delete':
            logins.pop(username, None)
            message = f'Removed {label} login "{username}".'
        elif action == 'add_token':
            name = str(data.get('token_name', '')).strip()
            if not name or any(c.isspace() for c in name):
                errors.append(
                    'Name the token (no spaces), such as the app that will use it.'
                )
            elif name in tokens:
                errors.append(f'There is already a token named "{name}".')
            else:
                tokens[name] = secrets.token_urlsafe(24)
            message = (
                f'Added the API token "{name}". Send it as "Authorization: '
                'Bearer <token>".'
            )
        elif action == 'delete_token':
            name = str(data.get('token_name', ''))
            tokens.pop(name, None)
            message = f'Removed the API token "{name}".'
        else:
            password = str(data.get('password', ''))
            if not username or any(c.isspace() or c == ':' for c in username):
                errors.append('Enter a user name without spaces or colons.')
            elif not password:
                errors.append(
                    'Enter a password, or !env_var NAME to read it from '
                    'the environment.'
                )
            else:
                logins[username] = from_field(password)
            message = f'Saved {label} login "{username}".'
        if not errors:
            if kind == 'http':
                doc.set_http_logins(logins)
                doc.set_http_tokens(tokens)
            else:
                doc.set_logins(logins)
            errors = save(doc.to_text()).errors
        if errors:
            return logins_page_response(request, doc, errors, status_code=400)
        flash(request, message)
        if kind == 'smtp' and had_auth != bool(logins):
            flash(
                request,
                'Turning SMTP authentication on or off takes effect '
                'after MsgFlock restarts.',
                'warn',
            )
        return redirect('/logins')

    # ---- recipients ----

    @app.get('/recipients')
    async def recipients_page(request: Request):
        me = need(request, 'viewer')
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        query = request.query_params
        route = None
        test = {
            'address': query.get('address', ''),
            'source': 'api' if query.get('source') == 'api' else 'smtp',
            'login': query.get('login', ''),
            'sender': query.get('sender', ''),
            'subject': query.get('subject', ''),
        }
        if test['address'].strip():
            route = explain_route(doc.data, **test)
        return render(
            request,
            'recipients.html',
            recipients=doc.recipients(),
            redact=redact if role_at_least(me.role, 'editor') else mask_url,
            test=test,
            route=route,
            login_names=doc.login_names(),
            condition_names=CONDITION_NAMES,
            counters=log.counters() if log else None,
            special_counters=activity.SPECIAL_COUNTERS,
        )

    def recipient_form(
        request: Request,
        recipient: Recipient,
        original: str,
        errors: list[str],
        status_code: int = 200,
        readonly: bool = False,
    ) -> HTMLResponse:
        extra_yaml = dump_yaml(recipient.extra) if recipient.extra else ''
        if readonly:
            # Viewers see which services are used, never tokens or passwords.
            recipient = dataclasses.replace(
                recipient,
                urls=[
                    dataclasses.replace(u, url=mask_url(u.url), options={})
                    for u in recipient.urls
                ],
            )
            extra_yaml = '(hidden)' if extra_yaml else ''
        try:
            login_names = store.load().login_names()
        except Exception:  # pylint: disable=broad-except
            login_names = []
        return render(
            request,
            'recipient.html',
            r=recipient,
            login_names=login_names,
            original=original,
            errors=errors,
            body_formats=BODY_FORMATS,
            template_vars=TEMPLATE_VARS,
            extra_yaml=extra_yaml,
            readonly=readonly,
            to_field=to_field,
            json=json,
            status_code=status_code,
        )

    @app.get('/recipients/new')
    async def recipient_new(request: Request):
        need(request, 'editor')
        return recipient_form(request, Recipient(key='', urls=[]), '', [])

    @app.get('/recipients/edit')
    async def recipient_edit(request: Request, key: str):
        me = need(request, 'viewer')
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        match = next((r for r in doc.recipients() if r.key == key), None)
        if match is None:
            flash(request, f'There is no recipient "{key}".', 'error')
            return redirect('/recipients')
        return recipient_form(
            request, match, key, [], readonly=not role_at_least(me.role, 'editor')
        )

    @app.post('/recipients/save')
    async def recipient_save(request: Request):
        need(request, 'editor')
        data = await form(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        original = str(data.get('original', ''))
        errors: list[str] = []

        urls = []
        for url, tags, options in zip(
            data.getlist('url'), data.getlist('tags'), data.getlist('options')
        ):
            url = str(url).strip()
            if not url:
                continue
            try:
                opts = json.loads(str(options) or '{}')
                if not isinstance(opts, dict):
                    opts = {}
            except json.JSONDecodeError:
                opts = {}
            urls.append(
                UrlEntry(
                    url=from_field(url),
                    tags=[t.strip() for t in str(tags).split(',') if t.strip()],
                    options=opts,
                )
            )
        extra: dict[str, typ.Any] = {}
        extra_text = str(data.get('extra', '')).strip()
        if extra_text:
            try:
                parsed = parse_yaml(extra_text)
                if not isinstance(parsed, dict):
                    raise ValueError('must be a mapping')
                extra = parsed
                if 'msgflock' in extra:
                    errors.append(
                        'Set MsgFlock options in the fields above, not under '
                        '"msgflock" in the extra Apprise YAML.'
                    )
            except Exception as exc:  # pylint: disable=broad-except
                errors.append(f'The extra Apprise YAML is not valid: {exc}')
        recipient = Recipient(
            key=str(data.get('key', '')).strip(),
            urls=urls,
            title_template=str(data.get('title_template', '')),
            body_template=str(data.get('body_template', '')),
            body_format=str(data.get('body_format', '')),
            extra=extra,
            match_from=split_patterns(str(data.get('match_from', ''))),
            match_subject=split_patterns(str(data.get('match_subject', ''))),
            match_input=_match_input(data.getlist('match_input')),
            match_login=split_patterns(str(data.get('match_login', ''))),
            msgflock_extra=_json_dict(str(data.get('msgflock_extra', ''))),
        )
        if recipient.body_format not in BODY_FORMATS:
            errors.append('Unknown body format.')
        if not recipient.key:
            errors.append('Enter a recipient name.')

        recipients = doc.recipients()
        if any(r.key == recipient.key for r in recipients if r.key != original):
            errors.append(f'A recipient named "{recipient.key}" already exists.')
        if not errors:
            index = next(
                (i for i, r in enumerate(recipients) if r.key == original), None
            )
            if index is None:
                recipients.append(recipient)
            else:
                recipients[index] = recipient
            doc.set_recipients(recipients)
            errors = save(doc.to_text()).errors
        if errors:
            return recipient_form(request, recipient, original, errors, status_code=400)
        flash(
            request,
            f'Saved recipient "{recipient.key}". Send email to '
            f'{recipient.address} to use it.',
        )
        return redirect('/recipients/edit?key=' + quote(recipient.key))

    @app.post('/recipients/delete')
    async def recipient_delete(request: Request):
        need(request, 'editor')
        data = await form(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        key = str(data.get('key', ''))
        recipients = [r for r in doc.recipients() if r.key != key]
        doc.set_recipients(recipients)
        result = save(doc.to_text())
        if result.ok:
            flash(request, f'Deleted recipient "{key}".')
        else:
            flash(request, 'Could not delete: ' + ' '.join(result.errors), 'error')
        return redirect('/recipients')

    @app.post('/recipients/move')
    async def recipient_move(request: Request):
        need(request, 'editor')
        data = await form(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        key = str(data.get('key', ''))
        step = -1 if data.get('direction') == 'up' else 1
        recipients = doc.recipients()
        index = next((i for i, r in enumerate(recipients) if r.key == key), None)
        if index is not None and 0 <= index + step < len(recipients):
            recipients[index], recipients[index + step] = (
                recipients[index + step],
                recipients[index],
            )
            doc.set_recipients(recipients)
            result = save(doc.to_text())
            if not result.ok:
                flash(request, 'Could not reorder: ' + ' '.join(result.errors), 'error')
        return redirect('/recipients')

    @app.post('/recipients/test')
    async def recipient_test(request: Request):
        need(request, 'editor')
        data = await form(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        key = str(data.get('key', ''))
        match = next((r for r in doc.recipients() if r.key == key), None)
        if match is None:
            flash(request, f'There is no recipient "{key}".', 'error')
            return redirect('/recipients')
        ok, message = await asyncio.to_thread(_send_apprise_test, match)
        flash(request, message, 'ok' if ok else 'error')
        return redirect('/recipients/edit?key=' + quote(key))

    # ---- message log and counters ----

    def no_log(request: Request) -> RedirectResponse:
        flash(
            request,
            'The message log is turned off (MSGFLOCK_WEB_MESSAGE_LOG=off).',
            'error',
        )
        return redirect('/')

    @app.get('/messages')
    async def messages_page(request: Request):
        me = need(request, 'viewer')
        if log is None:
            return no_log(request)
        query = request.query_params
        filters = {
            'status': query.get('status', ''),
            'input': query.get('input', ''),
            'rule': query.get('rule', ''),
            'q': query.get('q', '').strip(),
        }
        if filters['status'] not in ('', 'problems', *activity.STATUSES):
            filters['status'] = ''
        if filters['input'] not in ('', *INPUTS):
            filters['input'] = ''
        try:
            before = int(query.get('before', '') or 0)
        except ValueError:
            before = 0
        page_size = 100
        found = log.messages(
            limit=page_size + 1,
            before=before or None,
            status=filters['status'],
            input_=filters['input'],
            rule=filters['rule'],
            search=filters['q'],
        )
        more = len(found) > page_size
        found = found[:page_size]
        context: dict[str, typ.Any] = dict(
            messages=found,
            filters=filters,
            older=found[-1].id if more and found else None,
            paged=bool(before),
            statuses=activity.STATUSES,
            show_preview=role_at_least(me.role, 'editor'),
            query_string=urlencode({k: v for k, v in filters.items() if v}),
        )
        if query.get('fragment') == '1':
            return render(request, '_messages.html', **context)
        return render(
            request,
            'messages.html',
            log_settings=log.settings(),
            stored=log.stored(),
            last_day=log.summary(time.time() - 86400),
            **context,
        )

    @app.post('/messages/settings')
    async def messages_settings(request: Request):
        need(request, 'editor')
        data = await form(request)
        if log is None:
            return no_log(request)
        try:
            days = int(str(data.get('retention_days', '')))
            count = int(str(data.get('max_messages', '')))
        except ValueError:
            flash(request, 'Enter whole numbers for days and messages.', 'error')
            return redirect('/messages#log-settings')
        if not 1 <= days <= 365 or not 100 <= count <= 1_000_000:
            flash(
                request,
                'Keep between 1 and 365 days and between 100 and 1,000,000 '
                'messages.',
                'error',
            )
            return redirect('/messages#log-settings')
        keep_preview = data.get('store_preview') == '1'
        log.update_settings(
            retention_days=days, max_messages=count, store_preview=int(keep_preview)
        )
        flash(request, 'Message log settings saved.')
        return redirect('/messages')

    @app.post('/messages/clear')
    async def messages_clear(request: Request):
        me = need(request, 'editor')
        await form(request)
        if log is None:
            return no_log(request)
        log.clear()
        _logger.info('Message log cleared by "%s"', me.name)
        flash(request, 'The message log is empty now. Counters were kept.')
        return redirect('/messages')

    @app.post('/counters/reset')
    async def counters_reset(request: Request):
        me = need(request, 'editor')
        data = await form(request)
        if log is None:
            return no_log(request)
        rule = str(data.get('rule', ''))
        if rule:
            log.reset_counters(rule)
            flash(request, f'Reset the counter of {rule}.')
        else:
            log.reset_counters()
            flash(request, 'Reset all counters.')
        _logger.info('Counters reset by "%s" (%s)', me.name, rule or 'all')
        return redirect('/recipients')

    # ---- Apprise helpers for the URL builder ----

    @app.get('/api/services')
    async def api_services(request: Request):
        need(request, 'editor')
        return JSONResponse(
            {'apprise': catalog.apprise_version(), 'services': catalog.services()}
        )

    def api_guard(request: Request) -> typ.Optional[JSONResponse]:
        need(request, 'editor')
        check_origin(request)
        if not secrets.compare_digest(
            request.headers.get('x-csrf-token', ''), request.session.get('csrf', '')
        ):
            return JSONResponse({'error': 'bad csrf token'}, status_code=403)
        return None

    @app.post('/api/check-url')
    async def api_check_url(request: Request):
        refused = api_guard(request)
        if refused:
            return refused
        body = await request.json()
        url = str(body.get('url', '')).strip()
        if EnvVar.parse(url):
            return JSONResponse({'ok': True, 'service': 'from an environment variable'})
        import apprise  # pylint: disable=import-outside-toplevel

        plugin = apprise.Apprise.instantiate(url, suppress_exceptions=True)
        if plugin is None:
            return JSONResponse(
                {'ok': False, 'error': 'Apprise does not recognise this URL.'}
            )
        return JSONResponse(
            {
                'ok': True,
                'service': str(plugin.service_name),
                'url': plugin.url(privacy=True),
            }
        )

    @app.post('/api/parse-url')
    async def api_parse_url(request: Request):
        refused = api_guard(request)
        if refused:
            return refused
        body = await request.json()
        try:
            parsed = catalog.parse_url(str(body.get('url', '')).strip())
        except ValueError as exc:
            return JSONResponse({'ok': False, 'error': str(exc)})
        return JSONResponse({'ok': True, **parsed})

    @app.post('/api/build-url')
    async def api_build_url(request: Request):
        refused = api_guard(request)
        if refused:
            return refused
        body = await request.json()
        try:
            url = catalog.build_url(
                str(body.get('schema', '')),
                dict(body.get('tokens') or {}),
                dict(body.get('args') or {}),
                dict(body.get('kwargs') or {}),
            )
        except ValueError as exc:
            return JSONResponse({'ok': False, 'error': str(exc)})
        return JSONResponse({'ok': True, 'url': url})

    # ---- raw YAML ----

    @app.get('/yaml')
    async def yaml_page(request: Request):
        need(request, 'editor')
        text = store.read_text()
        return render(
            request,
            'yaml.html',
            text=text,
            result=validate_text(text) if text else None,
        )

    @app.post('/yaml')
    async def yaml_submit(request: Request):
        need(request, 'editor')
        data = await form(request)
        text = str(data.get('text', '')).replace('\r\n', '\n')
        if data.get('action') == 'save':
            result = save(text)
            if result.ok:
                flash(request, 'Configuration saved.')
                for warning in result.warnings:
                    flash(request, warning, 'warn')
                return redirect('/yaml')
        else:
            result = validate_text(text)
        return render(
            request,
            'yaml.html',
            text=text,
            result=result,
            status_code=200 if result.ok else 400,
        )

    @app.get('/download')
    async def download(request: Request):
        need(request, 'editor')
        return Response(
            store.read_text(),
            media_type='application/yaml',
            headers={'Content-Disposition': 'attachment; filename="msgflock.conf"'},
        )

    # ---- backups ----

    @app.get('/backups')
    async def backups_page(request: Request):
        need(request, 'editor')
        return render(
            request, 'backups.html', backups=store.backups(), view=None, text=''
        )

    @app.get('/backups/view')
    async def backup_view(request: Request, name: str):
        need(request, 'editor')
        path = store.backup(name)
        if path is None:
            return redirect('/backups')
        return render(
            request,
            'backups.html',
            backups=store.backups(),
            view=name,
            text=path.read_text(encoding='utf-8'),
        )

    @app.post('/backups/restore')
    async def backup_restore(request: Request):
        need(request, 'editor')
        data = await form(request)
        path = store.backup(str(data.get('name', '')))
        if path is None:
            return redirect('/backups')
        result = save(path.read_text(encoding='utf-8'))
        if result.ok:
            flash(request, f'Restored {path.name}.')
        else:
            flash(
                request,
                'That backup does not pass validation: ' + ' '.join(result.errors),
                'error',
            )
        return redirect('/backups')

    # ---- test email through MsgFlock ----

    @app.post('/test-email')
    async def test_email(request: Request):
        need(request, 'editor')
        data = await form(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        to = str(data.get('to', '')).strip()
        ok, message = await asyncio.to_thread(
            _send_smtp_test, doc, settings.smtp_host, to
        )
        flash(request, message, 'ok' if ok else 'error')
        return redirect('/')

    return app


def _size(size: typ.Any) -> str:
    size = int(size or 0)
    if size < 1024:
        return f'{size} B'
    if size < 1024 * 1024:
        return f'{size / 1024:.1f} KB'
    return f'{size / 1024 / 1024:.1f} MB'


def _json_dict(text: str) -> dict[str, typ.Any]:
    try:
        value = json.loads(text or '{}')
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _resolve_env(value: typ.Any) -> typ.Any:
    if isinstance(value, EnvVar):
        if value.name in os.environ:
            return os.environ[value.name]
        if value.default:
            return value.default
        raise KeyError(value.name)
    if isinstance(value, dict):
        return {_resolve_env(k): _resolve_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_env(v) for v in value]
    return value


def _send_apprise_test(recipient: Recipient) -> tuple[bool, str]:
    import apprise  # pylint: disable=import-outside-toplevel
    import yaml  # pylint: disable=import-outside-toplevel

    node = recipient.to_yaml()
    node.pop('msgflock', None)
    try:
        node = _resolve_env(node)
    except KeyError as exc:
        return False, (
            f'The environment variable {exc} is not set in the web interface '
            'container, so this recipient cannot be tested from here. Use '
            '"Send a test email through MsgFlock" instead.'
        )
    config = apprise.AppriseConfig()
    if not config.add_config(yaml.safe_dump(node), format='yaml'):
        return False, 'Apprise could not read this recipient\'s configuration.'
    notifier = apprise.Apprise()
    notifier.add(config)
    if len(notifier) == 0:
        return False, 'Apprise found no usable URLs for this recipient.'
    mapping = {
        'subject': 'Test notification',
        'from': 'msgflock-web',
        'body': 'This is a test from the MsgFlock web interface.',
        'to': recipient.address,
        'config': recipient.key,
        'type': 'info',
    }
    from string import Template  # pylint: disable=import-outside-toplevel

    body_format = recipient.body_format or None
    ok = notifier.notify(
        title=Template(recipient.title_template).safe_substitute(mapping),
        body=Template(recipient.body_template).safe_substitute(mapping),
        body_format=body_format,
    )
    if ok:
        return True, f'Apprise sent a test notification to "{recipient.key}".'
    return False, (
        'Apprise could not deliver the test notification. Check the URL and '
        'the web interface log for details.'
    )


def _send_smtp_test(doc: MsgFlockFile, host: str, to: str) -> tuple[bool, str]:
    if '@' not in to:
        to = f'{to}@{DEFAULT_DOMAIN}'
    server = doc.server()
    try:
        port = int(_resolve_env(from_field(server['listen_port'])) or 8025)
    except (KeyError, ValueError):
        port = 8025
    mode = server['tls_mode']
    message = EmailMessage()
    message['From'] = f'msgflock-web@{DEFAULT_DOMAIN}'
    message['To'] = to
    message['Subject'] = 'Test email from the MsgFlock web interface'
    message.set_content('If you can read this as a notification, MsgFlock works.')
    # MsgFlock is reached over the internal network, often with a self-signed
    # certificate, so the test does not verify it.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        if mode == 'onconnect':
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(
                host, port, timeout=15, context=context
            )
        else:
            smtp = smtplib.SMTP(host, port, timeout=15)
        with smtp:
            smtp.ehlo()
            if mode in ('starttls', 'starttlsrequire'):
                smtp.starttls(context=context)
                smtp.ehlo()
            logins = doc.logins()
            if logins:
                username, password = next(iter(logins.items()))
                smtp.login(str(username), str(_resolve_env(password)))
            smtp.send_message(message)
    except KeyError as exc:
        return False, (
            f'The SMTP password comes from {exc}, which is not set in the web '
            'interface container.'
        )
    except (OSError, smtplib.SMTPException) as exc:
        return False, f'Could not send through MsgFlock at {host}:{port}: {exc}'
    return True, (
        f'MsgFlock accepted a test email to {to}. If it is configured, a '
        'notification should arrive shortly.'
    )


def _match_input(values: typ.Iterable[typ.Any]) -> list[str]:
    """The checked inputs; all of them (or none) means no condition."""
    chosen = [i for i in INPUTS if i in {str(v) for v in values}]
    return [] if len(chosen) == len(INPUTS) else chosen
