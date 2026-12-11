"""
The web application: login, forms for every part of the Mailrise
configuration, a raw YAML editor, backups and test sends.
"""

from __future__ import annotations

import asyncio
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
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from mailrise.simple_router import INPUTS
from mailrise_web import catalog
from mailrise_web.auth import AdminStore, Throttle, check_password, secret_key
from mailrise_web.configfile import (
    BODY_FORMATS,
    TEMPLATE_VARS,
    TLS_MODES,
    ConfigStore,
    EnvVar,
    MailriseFile,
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
from mailrise_web.settings import Settings

_logger = logging.getLogger(__name__)

THEMES = ('auto', 'light', 'dark')
THEME_COOKIE = 'mailrise_theme'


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


def create_app(
    settings: typ.Optional[Settings] = None,
    on_saved: typ.Optional[typ.Callable[[], typ.Any]] = None,
) -> FastAPI:
    """Build the application. `on_saved` is called after the config file is
    written, so a Mailrise running in the same process can reload it."""
    settings = settings or Settings.from_env()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    admins = AdminStore(settings.data_dir)
    store = ConfigStore(
        settings.config_path, settings.data_dir / 'backups', keep=settings.backups
    )
    throttle = Throttle()
    templates = Jinja2Templates(directory=str(_HERE / 'templates'))

    if not admins.configured():
        if settings.admin_password:
            admins.set(settings.admin_user, settings.admin_password)
            _logger.info(
                'Created admin account "%s" from the environment', settings.admin_user
            )
        else:
            _logger.warning(
                'No admin account yet. Open the web interface and use this '
                'setup token to create one: %s',
                admins.setup_token(),
            )

    app = FastAPI(title='Mailrise', docs_url=None, redoc_url=None, openapi_url=None)
    app.mount('/static', StaticFiles(directory=str(_HERE / 'static')), name='static')
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret_key(settings.data_dir),
        session_cookie='mailrise_session',
        max_age=int(settings.session_hours * 3600),
        same_site='strict',
        https_only=settings.secure_cookies,
    )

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
        target = '/setup' if not admins.configured() else '/login'
        return RedirectResponse(target, status_code=303)

    @app.exception_handler(CsrfFailed)
    async def _csrf_failed(_request: Request, _exc: CsrfFailed):
        return PlainTextResponse(
            'The form expired or did not come from this site. '
            'Go back, reload the page and try again.',
            status_code=403,
        )

    # ---- helpers ----

    def user(request: Request) -> str:
        session = request.session
        name = session.get('user')
        if not name or not admins.configured():
            raise LoginRequired()
        if session.get('since', 0) < admins.changed_at():
            session.clear()
            raise LoginRequired()
        return str(name)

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
        context.update(
            {
                'csrf': csrf_token(request),
                'flashes': request.session.pop('flash', []),
                'user': request.session.get('user'),
                'path': request.url.path,
                'request_host': request.url.hostname or 'mailrise',
                'theme': _theme(request),
            }
        )
        return templates.TemplateResponse(
            request, name, context, status_code=status_code
        )

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else 'unknown'

    def load_doc(request: Request) -> typ.Optional[MailriseFile]:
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
        if admins.configured():
            return redirect('/login')
        return render(request, 'setup.html', username='admin', errors=[])

    @app.post('/setup')
    async def setup_submit(request: Request):
        if admins.configured():
            return redirect('/login')
        data = await form(request)
        errors = []
        username = str(data.get('username', '')).strip() or 'admin'
        password = str(data.get('password', ''))
        if throttle.locked_for(client_ip(request)):
            errors.append('Too many attempts. Wait a few minutes and try again.')
        elif not secrets.compare_digest(
            str(data.get('token', '')).strip(), admins.setup_token()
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
                admins.set(username, password)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            return render(
                request, 'setup.html', username=username, errors=errors, status_code=400
            )
        request.session.clear()
        request.session.update({'user': username, 'since': int(time.time()) + 1})
        flash(request, 'Admin account created.')
        return redirect('/')

    @app.get('/login')
    async def login_page(request: Request):
        if not admins.configured():
            return redirect('/setup')
        return render(request, 'login.html', error=None, username='')

    @app.post('/login')
    async def login_submit(request: Request):
        data = await form(request)
        username = str(data.get('username', '')).strip()
        password = str(data.get('password', ''))
        client = client_ip(request)
        wait = throttle.locked_for(client)
        if wait:
            return render(
                request,
                'login.html',
                username=username,
                status_code=429,
                error=f'Too many failed logins. Try again in {int(wait) + 1} s.',
            )
        ok = await asyncio.to_thread(admins.verify, username, password)
        if not ok:
            throttle.failure(client)
            _logger.warning('Failed login for "%s" from %s', username, client)
            return render(
                request,
                'login.html',
                username=username,
                status_code=401,
                error='Wrong user name or password.',
            )
        throttle.success(client)
        request.session.clear()
        request.session.update({'user': username, 'since': int(time.time()) + 1})
        return redirect('/')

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
        request.session.clear()
        return redirect('/login')

    @app.get('/account')
    async def account_page(request: Request):
        user(request)
        return render(request, 'account.html', errors=[])

    @app.post('/account')
    async def account_submit(request: Request):
        name = user(request)
        data = await form(request)
        errors = []
        if not await asyncio.to_thread(
            admins.verify, name, str(data.get('current', ''))
        ):
            errors.append('The current password is wrong.')
        elif str(data.get('password', '')) != str(data.get('confirm', '')):
            errors.append('The new passwords do not match.')
        else:
            try:
                check_password(str(data.get('password', '')))
                await asyncio.to_thread(admins.set, name, str(data.get('password')))
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            return render(request, 'account.html', errors=errors, status_code=400)
        request.session.clear()
        request.session.update({'user': name, 'since': int(time.time()) + 1})
        flash(request, 'Password changed. Other sessions were signed out.')
        return redirect('/')

    # ---- dashboard ----

    @app.get('/')
    async def dashboard(request: Request):
        user(request)
        text = store.read_text()
        result = validate_text(text) if text else None
        doc = None
        try:
            doc = MailriseFile.from_text(text)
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
        )

    # ---- server settings ----

    @app.get('/server')
    async def server_page(request: Request):
        user(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        return render(
            request, 'server.html', values=doc.server(), errors=[], tls_modes=TLS_MODES
        )

    @app.post('/server')
    async def server_submit(request: Request):
        user(request)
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
                'after Mailrise restarts.',
                'warn',
            )
        return redirect('/server')

    # ---- SMTP logins ----

    def logins_page_response(
        request: Request, doc: MailriseFile, errors: list[str], status_code: int = 200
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
        user(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        return logins_page_response(request, doc, [])

    @app.post('/logins')
    async def logins_submit(request: Request):
        user(request)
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
                'after Mailrise restarts.',
                'warn',
            )
        return redirect('/logins')

    # ---- recipients ----

    @app.get('/recipients')
    async def recipients_page(request: Request):
        user(request)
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
            redact=redact,
            test=test,
            route=route,
            login_names=doc.login_names(),
            condition_names=CONDITION_NAMES,
        )

    def recipient_form(
        request: Request,
        recipient: Recipient,
        original: str,
        errors: list[str],
        status_code: int = 200,
    ) -> HTMLResponse:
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
            extra_yaml=dump_yaml(recipient.extra) if recipient.extra else '',
            to_field=to_field,
            json=json,
            status_code=status_code,
        )

    @app.get('/recipients/new')
    async def recipient_new(request: Request):
        user(request)
        return recipient_form(request, Recipient(key='', urls=[]), '', [])

    @app.get('/recipients/edit')
    async def recipient_edit(request: Request, key: str):
        user(request)
        doc = load_doc(request)
        if doc is None:
            return redirect('/yaml')
        match = next((r for r in doc.recipients() if r.key == key), None)
        if match is None:
            flash(request, f'There is no recipient "{key}".', 'error')
            return redirect('/recipients')
        return recipient_form(request, match, key, [])

    @app.post('/recipients/save')
    async def recipient_save(request: Request):
        user(request)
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
                if 'mailrise' in extra:
                    errors.append(
                        'Set Mailrise options in the fields above, not under '
                        '"mailrise" in the extra Apprise YAML.'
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
            mailrise_extra=_json_dict(str(data.get('mailrise_extra', ''))),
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
        user(request)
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
        user(request)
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
        user(request)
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

    # ---- Apprise helpers for the URL builder ----

    @app.get('/api/services')
    async def api_services(request: Request):
        user(request)
        return JSONResponse(
            {'apprise': catalog.apprise_version(), 'services': catalog.services()}
        )

    def api_guard(request: Request) -> typ.Optional[JSONResponse]:
        user(request)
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
        user(request)
        text = store.read_text()
        return render(
            request,
            'yaml.html',
            text=text,
            result=validate_text(text) if text else None,
        )

    @app.post('/yaml')
    async def yaml_submit(request: Request):
        user(request)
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
        user(request)
        return Response(
            store.read_text(),
            media_type='application/yaml',
            headers={'Content-Disposition': 'attachment; filename="mailrise.conf"'},
        )

    # ---- backups ----

    @app.get('/backups')
    async def backups_page(request: Request):
        user(request)
        return render(
            request, 'backups.html', backups=store.backups(), view=None, text=''
        )

    @app.get('/backups/view')
    async def backup_view(request: Request, name: str):
        user(request)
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
        user(request)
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

    # ---- test email through Mailrise ----

    @app.post('/test-email')
    async def test_email(request: Request):
        user(request)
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
    node.pop('mailrise', None)
    try:
        node = _resolve_env(node)
    except KeyError as exc:
        return False, (
            f'The environment variable {exc} is not set in the web interface '
            'container, so this recipient cannot be tested from here. Use '
            '"Send a test email through Mailrise" instead.'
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
        'from': 'mailrise-web',
        'body': 'This is a test from the Mailrise web interface.',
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


def _send_smtp_test(doc: MailriseFile, host: str, to: str) -> tuple[bool, str]:
    if '@' not in to:
        to = f'{to}@mailrise.xyz'
    server = doc.server()
    try:
        port = int(_resolve_env(from_field(server['listen_port'])) or 8025)
    except (KeyError, ValueError):
        port = 8025
    mode = server['tls_mode']
    message = EmailMessage()
    message['From'] = 'mailrise-web@mailrise.xyz'
    message['To'] = to
    message['Subject'] = 'Test email from the Mailrise web interface'
    message.set_content('If you can read this as a notification, Mailrise works.')
    # Mailrise is reached over the internal network, often with a self-signed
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
        return False, f'Could not send through Mailrise at {host}:{port}: {exc}'
    return True, (
        f'Mailrise accepted a test email to {to}. If it is configured, a '
        'notification should arrive shortly.'
    )


def _match_input(values: typ.Iterable[typ.Any]) -> list[str]:
    """The checked inputs; all of them (or none) means no condition."""
    chosen = [i for i in INPUTS if i in {str(v) for v in values}]
    return [] if len(chosen) == len(INPUTS) else chosen
