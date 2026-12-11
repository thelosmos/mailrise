"""
Tests for the YAML-based router.
"""

import apprise
import pytest

from mailrise.simple_router import _Key, _parsercpt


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
    from mailrise.router import EmailMessage
    from mailrise.simple_router import load_from_yaml

    logger = logging.getLogger(__name__)
    router = load_from_yaml(logger, {
        'test': {'urls': ['json://localhost'],
                 'mailrise': {'title_template': '$type'}}})
    email = EmailMessage(email_message=None, to=['test.failure@mailrise.xyz'],  # type: ignore
                         from_='a@b.c', subject='s',
                         body='b', body_format=apprise.NotifyFormat.TEXT, attachments=[])
    notes = [n async for n in router.email_to_apprise(logger, email, None)]
    assert notes[0].title == 'failure'
