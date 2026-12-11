"""
Tests for the YAML-based router.
"""

from email.message import EmailMessage as StdlibEmailMessage
from io import StringIO
import logging

import apprise
import pytest

from mailrise.config import load_config
from mailrise.router import EmailMessage
from mailrise.simple_router import _Key, _parsercpt, SimpleRouter


_logger = logging.getLogger(__name__)


def test_parsercpt() -> None:
    """Tests for recipient parsing."""
    rcpt = _parsercpt('test@mailrise.xyz')
    assert rcpt.key == _Key(user='test')
    assert rcpt.notify_type == apprise.NotifyType.INFO

    rcpt = _parsercpt('test.warning@mailrise.xyz')
    assert rcpt.key == _Key(user='test')
    assert rcpt.notify_type == apprise.NotifyType.WARNING

    rcpt = _parsercpt('"with_quotes"@mailrise.xyz')
    assert rcpt.key == _Key(user='with_quotes')
    assert rcpt.notify_type == apprise.NotifyType.INFO

    rcpt = _parsercpt('"with_quotes.success"@mailrise.xyz')
    assert rcpt.key == _Key('with_quotes')
    assert rcpt.notify_type == apprise.NotifyType.SUCCESS

    rcpt = _parsercpt('"weird_quotes".success@mailrise.xyz')
    assert rcpt.key == _Key('"weird_quotes"')
    assert rcpt.notify_type == apprise.NotifyType.SUCCESS

    rcpt = _parsercpt('John Doe <johndoe.warning@mailrise.xyz>')
    assert rcpt.key == _Key('johndoe')
    assert rcpt.notify_type == apprise.NotifyType.WARNING

    with pytest.raises(ValueError):
        _parsercpt("Invalid Email <bad@>")


@pytest.mark.asyncio
async def test_type_template_variable() -> None:
    """$type renders as the plain type name, e.g. 'failure'."""
    # pylint: disable=import-outside-toplevel
    import logging
    from mailrise.simple_router import load_from_yaml

    logger = logging.getLogger(__name__)
    router = load_from_yaml(logger, {
        'test': {'urls': ['json://localhost'],
                 'mailrise': {'title_template': '$type'}}})
    email = _email('a@b.c', 's', 'test.failure@mailrise.xyz')
    notes = [n async for n in router.email_to_apprise(logger, email, None)]
    assert notes[0].title == 'failure'


def _email(from_: str, subject: str, to: str) -> EmailMessage:
    return EmailMessage(
        email_message=StdlibEmailMessage(),
        subject=subject,
        from_=from_,
        to=[to],
        body='Hello, World!',
        body_format=apprise.NotifyFormat.TEXT,
        attachments=[])


async def _route(router: SimpleRouter, email: EmailMessage) -> list[str]:
    return [notification.config
            async for notification in router.email_to_apprise(_logger, email, None)]


_MATCH_CONFIG = """
    configs:
      cameras:
        urls:
          - json://front-door
        mailrise:
          match:
            from: "*@frontdoor.lan"
            subject:
              - "*motion*"
              - "*person*"
      "cameras*":
        urls:
          - json://everything-else
"""


def _load_router(text: str) -> SimpleRouter:
    router = load_config(_logger, StringIO(text)).router
    assert isinstance(router, SimpleRouter)
    return router


@pytest.mark.asyncio
async def test_match_rules() -> None:
    """Tests choosing a configuration by sender and subject."""
    router = _load_router(_MATCH_CONFIG)

    # Every rule met: the first configuration handles it.
    configs = await _route(router, _email(
        'Front Door <cam@FrontDoor.lan>', 'MOTION detected', 'cameras@mailrise.xyz'))
    assert len(configs) == 1 and 'front-door' in configs[0]

    # The second subject pattern also counts.
    configs = await _route(router, _email(
        'cam@frontdoor.lan', 'Person seen', 'cameras.warning@mailrise.xyz'))
    assert len(configs) == 1 and 'front-door' in configs[0]

    # Wrong sender: falls through to the next configuration.
    configs = await _route(router, _email(
        'cam@garage.lan', 'Motion detected', 'cameras@mailrise.xyz'))
    assert len(configs) == 1 and 'everything-else' in configs[0]

    # Wrong subject: falls through as well.
    configs = await _route(router, _email(
        'cam@frontdoor.lan', 'Disk full', 'cameras@mailrise.xyz'))
    assert len(configs) == 1 and 'everything-else' in configs[0]


@pytest.mark.asyncio
async def test_match_rules_no_fallback() -> None:
    """Tests that an email meeting no rules is not sent anywhere."""
    router = _load_router("""
        configs:
          alerts:
            urls:
              - json://localhost
            mailrise:
              match:
                subject: "*urgent*"
    """)
    assert await _route(router, _email(
        'a@b.c', 'Weekly digest', 'alerts@mailrise.xyz')) == []
    assert len(await _route(router, _email(
        'a@b.c', 'URGENT: disk full', 'alerts@mailrise.xyz'))) == 1


@pytest.mark.parametrize('match', [
    '"*urgent*"',
    '{ to: "*" }',
    '{ subject: 5 }',
    '{ from: [ "a@b.c", 5 ] }',
    '{ input: email }',
])
def test_match_rules_errors(match: str) -> None:
    """Tests that malformed match rules are rejected."""
    with pytest.raises(SystemExit):
        _load_router(f"""
            configs:
              alerts:
                urls:
                  - json://localhost
                mailrise:
                  match: {match}
        """)


@pytest.mark.asyncio
async def test_match_input_and_login() -> None:
    """Tests choosing a configuration by input and login."""
    router = _load_router("""
        configs:
          alerts:
            urls: [json://ops-only]
            mailrise:
              match:
                input: api
                login: ["ops", "ci-*"]
          "alerts*":
            urls: [json://smtp-only]
            mailrise:
              match:
                input: SMTP
          "*":
            urls: [json://catch-all]
    """)

    async def route(source: str, login: str | None) -> list[str]:
        email = _email('a@b.c', 's', 'alerts@mailrise.xyz')
        return [n.config async for n in router.email_to_apprise(
            _logger, email, None, source=source, login=login)]

    assert 'ops-only' in (await route('api', 'ops'))[0]
    assert 'ops-only' in (await route('api', 'ci-github'))[0]
    assert 'catch-all' in (await route('api', 'alice'))[0]
    assert 'catch-all' in (await route('api', None))[0]
    assert 'smtp-only' in (await route('smtp', 'ops'))[0]
    # Without a source, a message counts as SMTP (custom callers, old code).
    assert 'smtp-only' in (await _route(router, _email(
        'a@b.c', 's', 'alerts@mailrise.xyz')))[0]
