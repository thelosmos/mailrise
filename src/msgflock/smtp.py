"""
This is the SMTP server functionality for MsgFlock.
"""

from __future__ import annotations

import asyncio
import email.policy
import os
import time
import typing as typ
from email import contentmanager
from email.message import EmailMessage as StdlibEmailMessage
from email.parser import BytesParser
from tempfile import NamedTemporaryFile

import apprise
from aiosmtpd.smtp import Envelope, Session, SMTP
from apprise.attachment import AttachBase
from apprise.common import MATCH_ALL_TAG, ContentLocation

from msgflock import activity
from msgflock.config import MsgFlockConfig
import msgflock.router as r


class AppriseNotifyFailure(Exception):
    """Exception raised when Apprise fails to deliver a notification.

    Note: Apprise does not provide any information about the reason for the
    failure.
    """


class UnreadableMultipart(Exception):
    """Exception raised for multipart messages that can't be parsed.

    Attributes:
        message: The multipart email part.
    """
    message: StdlibEmailMessage

    def __init__(self, message: StdlibEmailMessage) -> None:
        super().__init__(self)
        self.message = message


class AppriseHandler(typ.NamedTuple):
    """The aiosmtpd handler for MsgFlock. Dispatches Apprise notifications.

    Attributes:
        config: This server's MsgFlock configuration.
    """
    config: MsgFlockConfig

    # pylint: disable=invalid-name,unused-argument,too-many-arguments
    async def handle_RCPT(self, server: SMTP, session: Session, envelope: Envelope,
                          address: str, rcpt_options: list[str]) -> str:
        """Called during RCPT TO."""
        self.config.logger.info('Added recipient: %s', address)
        envelope.rcpt_tos.append(address)
        return '250 OK'

    # pylint: disable=invalid-name,unused-argument
    async def handle_DATA(self, server: SMTP, session: Session, envelope: Envelope) \
            -> str:
        """Called during DATA after the entire message ('SMTP content' as described
        in RFC 5321) has been received."""
        assert isinstance(envelope.content, bytes)
        peer = session.peer
        trace = activity.Trace(
            input='smtp',
            client=str(peer[0]) if isinstance(peer, (tuple, list)) and peer
            else str(peer or ''),
            login=_login_name(session),
            sender=str(envelope.mail_from or ''),
            recipients=list(envelope.rcpt_tos),
            size=len(envelope.content),
        )
        with activity.tracing(trace) as active:
            reply = await self._handle_data(session, envelope, active)
        activity.finish(active, reply, 'rejected' if reply.startswith('554') else None)
        return reply

    async def _handle_data(self, session: Session, envelope: Envelope,
                           trace: typ.Optional[activity.Trace]) -> str:
        assert isinstance(envelope.content, bytes)
        parser = BytesParser(policy=email.policy.default)  # type: ignore
        message = parser.parsebytes(envelope.content)
        assert isinstance(message, StdlibEmailMessage)
        try:
            notification = _parsemessage(message, envelope)
        except UnreadableMultipart as mpe:
            subparts = \
                ' '.join(part.get_content_type() for part in mpe.message.iter_parts())
            self.config.logger.error('Failed to parse %s message: [ %s ]',
                                     mpe.message.get_content_type(), subparts)
            if trace is not None:
                trace.subject = str(message.get('Subject', ''))
                trace.sender = str(message.get('From', trace.sender))
            return '554 could not read message'
        self.config.logger.info('Accepted email: %s', _logmessage(notification))
        if trace is not None:
            trace.sender = str(notification.from_)
            trace.subject = str(notification.subject)
            trace.body = notification.body
            trace.html = notification.body_format == apprise.NotifyFormat.HTML
            trace.attachments = [(a.filename, len(a.data))
                                 for a in notification.attachments]

        try:
            to_send = [data async for data in self.config.router.email_to_apprise(
                           logger=self.config.logger,
                           email=notification,
                           auth_data=session.auth_data,
                           source='smtp',
                           login=_login_name(session)
                       )]
        except Exception as exc:  # pylint: disable=broad-except
            return f'450 router had internal exception: {exc}'

        results = await asyncio.gather(
            *(apprise_notify(self.config, data) for data in to_send),
            return_exceptions=True
        )
        if any(isinstance(result, AppriseNotifyFailure) for result in results):
            self.config.logger.warning(
                'Notification failed: %s', _logmessage(notification))
            return '450 failed to send notification'

        return '250 OK'


def _login_name(session: Session) -> typ.Optional[str]:
    """The SMTP login a session authenticated with, if any."""
    login = getattr(session, 'login_data', None)
    if isinstance(login, bytes):
        return login.decode('utf-8', errors='replace')
    return str(login) if login else None


def _parsemessage(msg: StdlibEmailMessage, envelope: Envelope) -> r.EmailMessage:
    """Parses an email message into an `EmailNotification`.

    Args:
        msg: The email message.

    Returns:
        The `EmailNotification` instance.
    """
    py_body_part = msg.get_body()
    body: typ.Optional[tuple[str, apprise.NotifyFormat]]
    if isinstance(py_body_part, StdlibEmailMessage):
        body_part: StdlibEmailMessage
        try:
            py_body_part.get_content()
        except KeyError:  # stdlib failed to read the content, which means multipart
            body_part = _getmultiparttext(py_body_part)
        else:
            body_part = py_body_part
        body_content = contentmanager.raw_data_manager.get_content(body_part)
        is_html = body_part.get_content_subtype() == 'html'
        body = (body_content.strip(),
                apprise.NotifyFormat.HTML if is_html else apprise.NotifyFormat.TEXT)
    else:
        body = None
    attachments = [_parseattachment(part) for part in msg.iter_attachments()
                   if isinstance(part, StdlibEmailMessage)]
    return r.EmailMessage(
        email_message=msg,
        subject=msg.get('Subject', '[no subject]'),
        from_=msg.get('From', '[no sender]'),
        to=envelope.rcpt_tos,
        # Apprise will fail if no body is supplied.
        body=body[0] if body else '[no body]',
        body_format=body[1] if body else apprise.NotifyFormat.TEXT,
        attachments=attachments
    )


def _getmultiparttext(msg: StdlibEmailMessage) -> StdlibEmailMessage:
    """Search for the textual body part of a multipart email."""
    content_type = msg.get_content_type()
    if content_type in ('multipart/related', 'multipart/alternative'):
        parts = list(msg.iter_parts())
        # Look for these types of parts in descending order.
        for parttype in ('multipart/alternative', 'multipart/related',
                         'text/html', 'text/plain'):
            found = \
                next((p for p in parts if isinstance(p, StdlibEmailMessage)
                     and p.get_content_type() == parttype), None)
            if found is not None:
                return _getmultiparttext(found)
        raise UnreadableMultipart(msg)
    return msg


def _parseattachment(part: StdlibEmailMessage) -> r.EmailAttachment:
    return r.EmailAttachment(data=part.get_content(), filename=part.get_filename(''))


def _logmessage(msg: r.EmailMessage) -> str:
    """Abbreviate an email into one line suitable for a log message."""
    addresses = f'{msg.from_} ➤ {", ".join(msg.to)}'
    subject = msg.subject
    body_abridged = (msg.body.strip().split('\n')[0])[:20]
    body = f'{body_abridged} ({len(msg.body) / 1024:.1f}K)'
    attachments = ', '.join(
        f'{a.filename} ({len(a.data) / 1024:.1f}K)' for a in msg.attachments)

    attachments_field = f' attach: [ {attachments} ]' if attachments else ''
    return (f'address: [ {addresses} ] subject: [ {subject} ] '
            f'body: [ {body} ]{attachments_field}')


async def apprise_notify(config: MsgFlockConfig, data: r.AppriseNotification):
    """Send one notification through Apprise. Raises AppriseNotifyFailure.

    While a message is being recorded in the message log, each service is
    notified on its own, so its result (and Apprise's reason for a failure)
    can be logged."""
    ap_config = apprise.AppriseConfig(asset=data.asset or r.DEFAULT_ASSET)
    ap_config.add_config(data.config, format=data.config_format)
    ap_instance = apprise.Apprise(ap_config)

    trace = activity.current()
    if trace is not None:
        tag = MATCH_ALL_TAG if data.tag is None else data.tag
        services = list(ap_instance.find(tag=tag))
        results = await asyncio.gather(
            *(_notify_one(config, data, service, trace) for service in services))
        if not services:
            config.logger.warning('No Apprise URL of %s matches tag %s',
                                  data.route or 'the recipient', data.tag)
        if not all(results):
            raise AppriseNotifyFailure
        return

    attach_base = [_AttachMsgFlock(config, attach) for attach in data.attachments]
    extra: dict[str, typ.Any] = {} if data.tag is None else {'tag': data.tag}
    success = await ap_instance.async_notify(
        title=data.title,
        body=data.body,
        body_format=data.body_format,
        notify_type=data.notify_type,
        attach=attach_base,
        **extra
    )
    # NOTE: This should probably be called by Apprise itself, but it isn't?
    for base in attach_base:
        base.invalidate()
    if not success:
        raise AppriseNotifyFailure


def _service_label(service: typ.Any) -> tuple[str, str]:
    """A service's name and a target that shows no secrets: the scheme and the
    host of its URL, as Apprise prints it with privacy on."""
    name = str(getattr(service, 'service_name', '') or type(service).__name__)
    try:
        url = str(service.url(privacy=True))
    except Exception:  # pylint: disable=broad-except
        url = ''
    scheme, sep, rest = url.partition('://')
    host = rest.split('/', 1)[0].rsplit('@', 1)[-1].split('?', 1)[0]
    target = f'{scheme}://{host}' if sep else activity.mask_urls(url)
    return name, target


async def _notify_one(config: MsgFlockConfig, data: r.AppriseNotification,
                      service: typ.Any, trace: activity.Trace) -> bool:
    """Notify a single service and record the result on the trace."""
    name, target = _service_label(service)
    single = apprise.Apprise(asset=data.asset or r.DEFAULT_ASSET)
    single.add(service)
    attach_base = [_AttachMsgFlock(config, attach) for attach in data.attachments]
    start = time.monotonic()
    error = ''

    def send() -> tuple[bool, list[str]]:
        with activity.capture_errors() as messages:
            sent = single.notify(
                title=data.title,
                body=data.body,
                body_format=data.body_format,
                notify_type=data.notify_type,
                attach=attach_base,
            )
        return bool(sent), messages

    try:
        # to_thread copies the context, so Apprise's log lines are captured
        # for this delivery only.
        ok, messages = await asyncio.to_thread(send)
        if not ok:
            error = activity.error_text(messages) or \
                'Apprise reported a failure without a reason'
    except Exception as exc:  # pylint: disable=broad-except
        ok = False
        error = activity.mask_urls(f'{type(exc).__name__}: {exc}')
    finally:
        for base in attach_base:
            base.invalidate()
    trace.delivered(activity.Delivery(
        rule=data.route, service=name, target=target, ok=ok, error=error,
        ms=int((time.monotonic() - start) * 1000)))
    return ok


class _AttachMsgFlock(AttachBase):
    """An Apprise attachment type that wraps `Attachment`.

    Data is stored in temporary files for upload.

    Args:
        config: The MsgFlock configuration to use.
        attach: The `Attachment` instance.
    """
    location = ContentLocation.LOCAL

    _mrfile = None  # Satisfy mypy by initializing as an Optional.

    def __init__(self, config: MsgFlockConfig,
                 attach: r.EmailAttachment, **kwargs: typ.Any) -> None:
        super().__init__(**kwargs)
        self._mrconfig = config
        self._mrattach = attach

    def download(self) -> bool:
        self.invalidate()

        with NamedTemporaryFile(delete=False) as tfile:
            tfile.write(self._mrattach.data)
        self._mrfile = tfile
        self.download_path = tfile.name
        self.detected_name = self._mrattach.filename

        return True  # Indicates the "download" was successful.

    def invalidate(self) -> None:
        tfile = self._mrfile
        if tfile:
            try:
                os.remove(tfile.name)
            except (FileNotFoundError, OSError):
                self._mrconfig.logger.info(
                    'Failed to delete attachment file: %s', tfile.name)
            self._mrfile = None
        super().invalidate()

    def url(self, *args: typ.Any, **kwargs: typ.Any) -> str:
        return f'msgflock://{hex(id(self))}'

    @staticmethod
    def parse_url(  # type: ignore
            url: str, **kwargs: typ.Any) -> typ.Dict[str, typ.Any]:
        return {}
