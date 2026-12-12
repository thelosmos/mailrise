"""
An HTTP input that accepts notifications the way an Apprise API server does,
and routes them through the same recipients as email.

Supported requests, compatible with Apprise's own ``apprise://`` and
``apprises://`` URLs and with apprise-api clients:

- ``POST /notify/<recipient>``
- ``POST /notify`` with the recipient in the ``X-Apprise-Config-ID`` header
- ``GET /status``

The body may be JSON or a form (``application/x-www-form-urlencoded`` or
``multipart/form-data``) with the fields ``body`` (required), ``title``,
``type`` (info, success, warning, failure), ``format`` (text, markdown, html)
and ``tag``. Attachments are accepted as files in a multipart form, or in
JSON as ``attachments: [{filename, base64, mimetype}]``.

The recipient is matched exactly like the user part of a MsgFlock email
address. The notification title is used as the email subject and the sender
is ``apprise-api@msgflock.local``, so `match` filters and templates work the
same way.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import secrets
import typing as typ
from email.message import EmailMessage as StdlibEmailMessage
from urllib.parse import unquote

import apprise
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

import msgflock.router as r
from msgflock import activity
from msgflock.config import HttpApiConfig, MsgFlockConfig
from msgflock.smtp import AppriseNotifyFailure, apprise_notify
from msgflock.simple_router import DEFAULT_DOMAIN

SENDER = f'apprise-api@{DEFAULT_DOMAIN}'
MAX_BODY_BYTES = 32 * 1024 * 1024

_TYPES = {'info', 'success', 'warning', 'failure'}
_FORMATS = {
    'text': apprise.NotifyFormat.TEXT,
    'markdown': apprise.NotifyFormat.MARKDOWN,
    'html': apprise.NotifyFormat.HTML,
}


class BadRequest(Exception):
    """The request could not be understood."""


class _Unauthorized(Exception):
    """The request did not present valid credentials."""


def _identify(request: Request, http: HttpApiConfig) -> typ.Optional[str]:
    """Check the request's credentials.

    Returns the name of the login or token used (None if the API is open and no
    credentials were sent), or raises _Unauthorized."""
    header = request.headers.get('authorization', '')
    scheme, _, value = header.partition(' ')
    value = value.strip()
    if scheme.lower() == 'bearer' and value:
        found = None
        for name, token in http.tokens.items():
            if secrets.compare_digest(value.encode(), token.encode()):
                found = name
        if found is not None:
            return found
    elif scheme.lower() == 'basic' and value:
        try:
            decoded = base64.b64decode(value, validate=True).decode('utf-8')
        except (binascii.Error, UnicodeDecodeError):
            decoded = ''
        user, _, password = decoded.partition(':')
        expected = http.logins.get(user)
        if expected is not None and secrets.compare_digest(
            password.encode(), expected.encode()
        ):
            return user
    if http.auth_required:
        raise _Unauthorized()
    return None


async def _read_payload(
    request: Request,
) -> tuple[dict[str, typ.Any], list[r.EmailAttachment]]:
    length = int(request.headers.get('content-length') or 0)
    if length > MAX_BODY_BYTES:
        raise BadRequest('request too large')
    content_type = request.headers.get('content-type', '').split(';')[0].strip()
    attachments: list[r.EmailAttachment] = []
    if content_type == 'application/json':
        try:
            payload = json.loads(await request.body() or b'{}')
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BadRequest('the JSON body is not valid') from exc
        if not isinstance(payload, dict):
            raise BadRequest('the JSON body must be an object')
        for item in payload.get('attachments') or payload.get('attachment') or []:
            if not isinstance(item, dict) or 'base64' not in item:
                continue  # URLs to fetch are not supported
            try:
                data = base64.b64decode(str(item['base64']))
            except (binascii.Error, ValueError) as exc:
                raise BadRequest('an attachment is not valid base64') from exc
            name = str(item.get('filename') or f'file{len(attachments) + 1:03}.dat')
            attachments.append(r.EmailAttachment(data=data, filename=name))
        return payload, attachments

    form = await request.form(max_part_size=MAX_BODY_BYTES)
    payload = {}
    for key, value in form.multi_items():
        if isinstance(value, UploadFile):
            data = await value.read()
            name = value.filename or f'file{len(attachments) + 1:03}.dat'
            attachments.append(r.EmailAttachment(data=data, filename=name))
        else:
            payload[key] = value
    return payload, attachments


def _field(payload: dict[str, typ.Any], name: str) -> str:
    value = payload.get(name)
    if value is None:
        return ''
    if isinstance(value, list):
        return ', '.join(str(v) for v in value)
    return str(value)


def _address(key: str, notify_type: str) -> str:
    user, at, domain = key.rpartition('@') if '@' in key else (key, '', '')
    if not at:
        domain = DEFAULT_DOMAIN
    if notify_type != 'info':
        user = f'{user}.{notify_type}'
    return f'{user}@{domain}'


def create_api(get_config: typ.Callable[[], typ.Optional[MsgFlockConfig]]) -> Starlette:
    """Build the HTTP API application. `get_config` returns the current
    configuration, so reloads apply to the next request."""

    async def status(_request: Request) -> Response:
        return PlainTextResponse('OK')

    async def notify(request: Request) -> Response:
        trace = activity.Trace(
            input='api',
            client=request.client.host if request.client else '',
            sender=SENDER,
            size=int(request.headers.get('content-length') or 0),
        )
        with activity.tracing(trace) as active:
            response = await _notify(request, active)
        if active is not None:
            try:
                reply = json.loads(bytes(response.body)).get('error') or 'OK'
            except (ValueError, AttributeError):
                reply = ''
            code = response.status_code
            rejected = code in (400, 401, 503) or (
                code >= 500 and not active.routes)
            activity.finish(active, f'{code} {reply}',
                            'rejected' if rejected else None)
        return response

    async def _notify(request: Request,
                      trace: typ.Optional[activity.Trace]) -> Response:
        config = get_config()
        if config is None or config.http is None:
            return JSONResponse({'error': 'the HTTP API is not configured'}, 503)
        key = (
            unquote(request.path_params.get('key', '')).strip('/')
            or request.headers.get('x-apprise-config-id', '').strip()
        )
        if trace is not None and key:
            trace.recipients = [key]
        try:
            login = _identify(request, config.http)
        except _Unauthorized:
            return JSONResponse(
                {'error': 'authentication required'},
                401,
                headers={'WWW-Authenticate': 'Basic realm="msgflock"'},
            )
        if trace is not None:
            trace.login = login
        if not key:
            return JSONResponse({'error': 'no recipient: use /notify/<recipient>'}, 400)
        try:
            payload, attachments = await _read_payload(request)
        except BadRequest as exc:
            return JSONResponse({'error': str(exc)}, 400)
        if trace is not None:
            trace.subject = _field(payload, 'title')
            trace.body = _field(payload, 'body')
            trace.html = (_field(payload, 'format') or '').lower() == 'html'
            trace.attachments = [(a.filename, len(a.data)) for a in attachments]

        body = _field(payload, 'body')
        if not body and not attachments:
            return JSONResponse({'error': 'the body is required'}, 400)
        notify_type = (_field(payload, 'type') or 'info').lower()
        if notify_type not in _TYPES:
            return JSONResponse({'error': f'unknown type: {notify_type}'}, 400)
        body_format = _FORMATS.get((_field(payload, 'format') or 'text').lower())
        if body_format is None:
            return JSONResponse({'error': 'format must be text, markdown or html'}, 400)
        tag = _field(payload, 'tag') or _field(payload, 'tags') or None

        email = r.EmailMessage(
            email_message=StdlibEmailMessage(),
            subject=_field(payload, 'title'),
            from_=SENDER,
            to=[_address(key, notify_type)],
            body=body,
            body_format=body_format,
            attachments=attachments,
        )
        logger = config.logger
        logger.info(
            'Accepted Apprise API request for %s from %s (login: %s)',
            key,
            request.client.host if request.client else 'unknown',
            login or 'none',
        )
        try:
            to_send = [
                n
                async for n in config.router.email_to_apprise(
                    logger=logger,
                    email=email,
                    auth_data=None,
                    source='api',
                    login=login,
                )
            ]
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception('Router failed on an Apprise API request')
            return JSONResponse({'error': f'router error: {exc}'}, 500)
        if not to_send:
            return JSONResponse(
                {'error': f'no recipient is configured for "{key}"'}, 404
            )
        if tag:
            to_send = [n._replace(tag=tag) for n in to_send]
        results = await asyncio.gather(
            *(apprise_notify(config, n) for n in to_send), return_exceptions=True
        )
        if any(isinstance(res, AppriseNotifyFailure) for res in results):
            return JSONResponse({'error': 'one or more notifications failed'}, 424)
        for res in results:
            if isinstance(res, BaseException):
                logger.error('Notification error: %s', res)
                return JSONResponse({'error': 'notification error'}, 500)
        return JSONResponse({'success': True})

    return Starlette(
        routes=[
            Route('/status', status, methods=['GET']),
            Route('/notify', notify, methods=['POST']),
            Route('/notify/', notify, methods=['POST']),
            Route('/notify/{key:path}', notify, methods=['POST']),
        ]
    )


def start_api(
    loop: asyncio.AbstractEventLoop,
    http: HttpApiConfig,
    get_config: typ.Callable[[], typ.Optional[MsgFlockConfig]],
) -> typ.Any:
    """Serve the HTTP API on MsgFlock's event loop. Returns the uvicorn server."""
    # pylint: disable=import-outside-toplevel
    import contextlib
    import uvicorn

    class _Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self) -> typ.Generator[None, None, None]:
            yield

    config = uvicorn.Config(
        create_api(get_config),
        host=http.host or '0.0.0.0',
        port=http.port,
        log_level='warning',
        access_log=False,
        server_header=False,
        ssl_certfile=http.certfile,
        ssl_keyfile=http.keyfile,
    )
    server = _Server(config)
    loop.create_task(server.serve())
    return server
