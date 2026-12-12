"""
This is the YAML-based router for MsgFlock.
"""

from email.utils import parseaddr
from fnmatch import fnmatchcase
from logging import Logger
from string import Template
import re
import typing as typ

import apprise
import yaml

from msgflock import activity
from msgflock.router import AppriseNotification, EmailMessage, Router


DEFAULT_DOMAIN = 'msgflock.local'
"""The domain of a recipient configured by name only, such as ``alerts``."""

LEGACY_DOMAINS = ('mailrise.xyz',)
"""Older default domains, still treated as `DEFAULT_DOMAIN` so devices set up
for the original Mailrise keep reaching the same recipients."""


def _normalize_domain(domain: str) -> str:
    domain = domain.lower()
    return DEFAULT_DOMAIN if domain in LEGACY_DOMAINS else domain


class _Key(typ.NamedTuple):
    """A unique identifier for a sender target.

    Attributes:
        user: The user portion of the recipient address.
        domain: The domain portion of the recipient address, which defaults
            to "msgflock.local" (see `DEFAULT_DOMAIN`).
    """
    user: str
    domain: str = DEFAULT_DOMAIN

    def __str__(self) -> str:
        return f'{self.user}@{self.domain}'

    def as_configured(self) -> str:
        """Drop the domain part of this identifier if it is the default."""
        return self.user if self.domain == DEFAULT_DOMAIN else str(self)


class _Recipient(typ.NamedTuple):
    """The routing information encoded into a recipient address.

    Attributes:
        key: An index into the dictionary of senders.
        notify_type: The type of notification to send.
    """
    key: _Key
    notify_type: apprise.NotifyType


def _parsercpt(addr: str) -> _Recipient:
    _, rcpt = parseaddr(addr)
    user, domain = _parseaddrparts(rcpt)
    if not user or not domain:
        raise ValueError
    match = re.search(
        r'(.*)\.(info|success|warning|failure)$', user, re.IGNORECASE)
    ntype = apprise.NotifyType.INFO
    if match is not None:
        user = match.group(1)
        ntypes = match.group(2)
        if ntypes == 'info':
            pass
        elif ntypes == 'success':
            ntype = apprise.NotifyType.SUCCESS
        elif ntypes == 'warning':
            ntype = apprise.NotifyType.WARNING
        elif ntypes == 'failure':
            ntype = apprise.NotifyType.FAILURE
    return _Recipient(key=_Key(user=user, domain=_normalize_domain(domain)),
                      notify_type=ntype)


def _parseaddrparts(email: str) -> typ.Tuple[str, str]:
    """Parses an email address into its component user and domain parts."""
    match = re.search(r'(?:"([^"@]*)"|([^@]*))@([^@]*)$', email)
    if match is None:
        return '', ''
    quoted = match.group(1) is not None
    user = match.group(1) if quoted else match.group(2)
    domain = match.group(3)
    return user, domain


INPUTS = ('smtp', 'api')
"""The names of MsgFlock's inputs, as used by `match.input`."""


class _MatchRules(typ.NamedTuple):
    """Conditions an email must meet for a configuration to handle it.

    Each attribute is a list of fnmatch patterns, compared case-insensitively.
    An empty list places no condition on that field. When a list has several
    patterns, the field only needs to match one of them.

    Attributes:
        from_: Patterns for the sender's bare email address.
        subject: Patterns for the email subject.
        input: The inputs the message may arrive through ('smtp', 'api').
        login: Patterns for the SMTP login, Apprise API login or API token
            name the message was sent with. Unauthenticated messages never
            match a login condition.
    """
    from_: typ.List[str] = []
    subject: typ.List[str] = []
    input: typ.List[str] = []
    login: typ.List[str] = []

    def matches(self, email: EmailMessage, source: str = 'smtp',
                login: typ.Optional[str] = None) -> bool:
        """Check whether a message meets every condition."""
        return not self.unmet(email, source, login)

    def unmet(self, email: EmailMessage, source: str = 'smtp',
              login: typ.Optional[str] = None) -> typ.List[str]:
        """The conditions (input, login, from, subject) a message fails."""
        _, sender_addr = parseaddr(email.from_)
        failed = []
        if self.input and source.lower() not in self.input:
            failed.append('input')
        if self.login and (login is None or not _matches_any(login, self.login)):
            failed.append('login')
        if not _matches_any(sender_addr or email.from_, self.from_):
            failed.append('from')
        if not _matches_any(email.subject, self.subject):
            failed.append('subject')
        return failed


def _matches_any(value: str, patterns: typ.List[str]) -> bool:
    if not patterns:
        return True
    value = value.lower()
    return any(fnmatchcase(value, pattern.lower()) for pattern in patterns)


class _SimpleSender(typ.NamedTuple):
    """A configured target for Apprise notifications.

    Attributes:
        config_yaml: The YAML configuration for Apprise.
        title_template: The template string for notification title texts.
        body_template: The template string for notification body texts.
        body_format: The content type for notifications. If None, this will be
            auto-detected from the body parts of emails.
        match: Extra conditions on the sender and subject. If the email does
            not meet them, MsgFlock keeps looking at the configurations that
            follow this one.
        name: The configuration's key exactly as written in the YAML.
    """
    config_yaml: str
    title_template: Template
    body_template: Template
    body_format: typ.Optional[apprise.NotifyFormat]
    match: _MatchRules = _MatchRules()
    name: str = ''


class RouteStep(typ.NamedTuple):
    """One configuration considered by `SimpleRouter.explain`.

    Attributes:
        key: The configuration's key, as written in the YAML.
        unmet: The match conditions the message failed; empty if it is used.
    """
    key: str
    unmet: typ.List[str]


class SimpleRouter(Router):  # pylint: disable=too-few-public-methods
    """A router that uses the rules in the YAML configuration file.

    Attributes:
        senders: A list of notification targets, each with a [key, sender]
            tuple, where key contains username and domain patterns that can be
            matched by fnmatch and sender is the Sender instance itself.
    """
    senders: typ.List[typ.Tuple[_Key, _SimpleSender]]

    def __init__(self, senders: typ.List[typ.Tuple[_Key, _SimpleSender]]):
        super().__init__()
        self.senders = senders

    async def email_to_apprise(
        self, logger: Logger, email: EmailMessage, auth_data: typ.Any, **kwargs) \
            -> typ.AsyncGenerator[AppriseNotification, None]:
        source = str(kwargs.get('source') or 'smtp')
        login = kwargs.get('login')
        for addr in email.to:
            try:
                rcpt = _parsercpt(addr)
            except ValueError:
                logger.error('Not a valid MsgFlock address: %s', addr)
                activity.note_route(addr, None, 'invalid')
                continue
            found = self._find(rcpt.key, email, source, login)
            if found is None:
                if self.get_sender(rcpt.key) is None:
                    logger.error('Recipient is not configured: %s', addr)
                    activity.note_route(addr, None, 'unknown')
                else:
                    logger.warning(
                        'No configuration for %s matches this message (input %s, '
                        'login %s, sender, subject)', addr, source, login or 'none')
                    activity.note_route(addr, None, 'no_match')
                continue
            rule, sender = found
            activity.note_route(addr, rule, 'matched')

            mapping = {
                'subject': email.subject,
                'from': email.from_,
                'body': email.body,
                'to': str(rcpt.key),
                'config': rcpt.key.as_configured(),
                # Apprise 2.x made NotifyType an Enum, whose str() is
                # 'NotifyType.INFO'; templates should see 'info'.
                'type': str(getattr(rcpt.notify_type, 'value', rcpt.notify_type))
            }
            yield AppriseNotification(
                config=sender.config_yaml,
                config_format='yaml',
                title=sender.title_template.safe_substitute(mapping),
                body=sender.body_template.safe_substitute(mapping),
                # Use the configuration body format if specified.
                body_format=sender.body_format or email.body_format,
                notify_type=rcpt.notify_type,
                attachments=email.attachments,
                route=rule
            )

    def _find(self, key: _Key, email: EmailMessage, source: str,
              login: str | None) -> tuple[str, _SimpleSender] | None:
        """The first configuration that takes a message, with its key as
        written in the YAML."""
        return next(
            ((sender.name or pattern_key.as_configured(), sender)
             for (pattern_key, sender) in self.senders
             if fnmatchcase(key.user, pattern_key.user)
             and fnmatchcase(key.domain, pattern_key.domain)
             and sender.match.matches(email, source, login)),
            None)

    def get_sender(self, key: _Key, email: EmailMessage | None = None,
                   source: str = 'smtp', login: str | None = None) \
            -> _SimpleSender | None:
        """Find a sender by recipient key.

        Args:
            key: The recipient key to look up.
            email: If given, skip senders whose match rules this email does
                not meet. If None, match rules are ignored.
            source: The input the message came through ('smtp' or 'api').
            login: The login or API token name it was sent with, if any.
        """
        return next(
            (sender for (pattern_key, sender) in self.senders
             if fnmatchcase(key.user, pattern_key.user)
             and fnmatchcase(key.domain, pattern_key.domain)
             and (email is None or sender.match.matches(email, source, login))),
            None)

    def explain(self, addr: str, email: EmailMessage, source: str = 'smtp',
                login: str | None = None) -> typ.List[RouteStep]:
        """Walk the configurations whose key fits an address, in order.

        The last step has no unmet conditions if a configuration takes the
        message. Raises ValueError for an address MsgFlock can't parse."""
        rcpt = _parsercpt(addr)
        steps = []
        for pattern_key, sender in self.senders:
            if not (fnmatchcase(rcpt.key.user, pattern_key.user)
                    and fnmatchcase(rcpt.key.domain, pattern_key.domain)):
                continue
            unmet = sender.match.unmet(email, source, login)
            steps.append(RouteStep(key=pattern_key.as_configured(), unmet=unmet))
            if not unmet:
                break
        return steps


def load_from_yaml(logger: Logger, configs_node: dict[str, typ.Any]) -> SimpleRouter:
    """Load a simple router from the YAML configs node."""
    if not isinstance(configs_node, dict):
        logger.critical('The configs node is not a YAML mapping')
        raise SystemExit(1)
    router = SimpleRouter(
        senders=[(_parse_simple_key(logger, key),
                  _load_simple_sender(logger, key, config))
                 for key, config in configs_node.items()]
    )
    if len(router.senders) < 1:
        logger.critical('No Apprise targets are configured')
        raise SystemExit(1)
    logger.info('Loaded configuration with %d recipient(s)', len(router.senders))
    return router


def _parse_simple_key(logger: Logger, key: str) -> _Key:
    def fatal():
        logger.critical(
            "Invalid config key '%s'; should be a string or an email address "
            'without periods in the username', key)
        raise SystemExit(1)
    if '@' in key:
        user, domain = _parseaddrparts(key)
        if not user or not domain or '.' in user:
            fatal()
        return _Key(user=user, domain=_normalize_domain(domain))
    if '.' in key:
        fatal()

    return _Key(user=key)


def _load_simple_sender(
        logger: Logger, key: str, config: dict[str, typ.Any]) -> _SimpleSender:
    if not isinstance(config, dict):
        logger.critical("YAML config node '%s' is not a mapping", key)
        raise SystemExit(1)

    if 'mailrise' in config:
        logger.critical("Config '%s' has a 'mailrise:' section; since the rename "
                        "to MsgFlock it is called 'msgflock:'", key)
        raise SystemExit(1)

    # Extract MsgFlock-specific values.
    mr_config = config.get('msgflock', {})
    config.pop('msgflock', None)
    title_template = mr_config.get('title_template', '$subject ($from)')
    body_template = mr_config.get('body_template', '$body')
    body_format = mr_config.get('body_format', None)
    if not any(body_format == c for c in (None,
                                          apprise.NotifyFormat.TEXT,
                                          apprise.NotifyFormat.HTML,
                                          apprise.NotifyFormat.MARKDOWN)):
        logger.critical('Invalid Apprise notification format: %s', body_format)
        raise SystemExit(1)

    return _SimpleSender(
        config_yaml=yaml.safe_dump(config),
        title_template=Template(title_template),
        body_template=Template(body_template),
        body_format=body_format,
        match=_load_match_rules(logger, key, mr_config.get('match')),
        name=str(key)
    )


def _load_match_rules(logger: Logger, key: str, node: typ.Any) -> _MatchRules:
    if node is None:
        return _MatchRules()
    if not isinstance(node, dict):
        logger.critical("'match' in YAML config node '%s' is not a mapping", key)
        raise SystemExit(1)
    unknown = set(node) - {'from', 'subject', 'input', 'login'}
    if unknown:
        logger.critical(
            "Unknown 'match' option(s) in YAML config node '%s': %s",
            key, ', '.join(sorted(str(u) for u in unknown)))
        raise SystemExit(1)

    def patterns(field: str) -> typ.List[str]:
        value = node.get(field)
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return value
        logger.critical(
            "'match.%s' in YAML config node '%s' must be a string or a list of "
            'strings', field, key)
        raise SystemExit(1)

    inputs = [i.lower() for i in patterns('input')]
    bad = [i for i in inputs if i not in INPUTS]
    if bad:
        logger.critical(
            "'match.input' in YAML config node '%s' must be one of %s, not: %s",
            key, ', '.join(INPUTS), ', '.join(bad))
        raise SystemExit(1)
    return _MatchRules(from_=patterns('from'), subject=patterns('subject'),
                       input=inputs, login=patterns('login'))
