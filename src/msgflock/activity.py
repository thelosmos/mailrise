"""
A diagnostic log of the messages MsgFlock receives and what became of them,
and a counter of how often each recipient (routing rule) is used.

Everything is kept in one SQLite file, by default ``activity.sqlite3`` in the
web interface's data folder. The log is pruned by age and by size; the
counters stay until they are reset.

The SMTP handler and the HTTP API open a `Trace` for each message and make it
current with `tracing`. The router and the Apprise delivery code add to the
current trace through `note_route` and `current`, so third-party routers need
no changes. When no log is configured, nothing is recorded.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import re
import sqlite3
import threading
import time
import typing as typ
from dataclasses import dataclass, field
from pathlib import Path

_logger = logging.getLogger(__name__)

UNKNOWN = '(unknown recipient)'
"""Counter for addresses that fit no recipient at all."""
NO_MATCH = '(no condition matched)'
"""Counter for addresses whose recipients' conditions all failed."""
INVALID = '(not a valid address)'
"""Counter for addresses MsgFlock can't read."""
SPECIAL_COUNTERS = (UNKNOWN, NO_MATCH, INVALID)

DEFAULTS = {'retention_days': 7, 'max_messages': 5000, 'store_preview': 1}
PREVIEW_CHARS = 200
_ERROR_CHARS = 500

STATUSES = {
    'delivered': 'Delivered',
    'partial': 'Partly failed',
    'failed': 'Failed',
    'no_route': 'No recipient',
    'rejected': 'Rejected',
    'nothing_sent': 'Nothing sent',
}
"""The outcomes of a message, with their labels."""

_URL = re.compile(r'\b([a-z][a-z0-9+.-]*)://[^\s\'"<>]+', re.IGNORECASE)
_TAG = re.compile(r'<[^>]*>')


def mask_urls(text: str) -> str:
    """Hide everything after the scheme of URLs in a text: Apprise URLs carry
    tokens and passwords."""
    return _URL.sub(lambda m: f'{m.group(1)}://…', text)


def preview(body: str, html: bool = False) -> str:
    """A short, one-line extract of a message body."""
    if html:
        body = _TAG.sub(' ', body)
    text = ' '.join(body.split())
    if len(text) > PREVIEW_CHARS:
        text = text[:PREVIEW_CHARS - 1] + '…'
    return text


@dataclass
class Delivery:
    """One attempt to notify one service."""
    rule: typ.Optional[str]
    service: str
    target: str
    ok: bool
    error: str = ''
    ms: int = 0


@dataclass
class Trace:  # pylint: disable=too-many-instance-attributes
    """What happened to one incoming message."""
    input: str
    client: str = ''
    login: typ.Optional[str] = None
    sender: str = ''
    recipients: list[str] = field(default_factory=list)
    subject: str = ''
    size: int = 0
    attachments: list[tuple[str, int]] = field(default_factory=list)
    body: str = ''
    html: bool = False
    started: float = field(default_factory=time.time)
    routes: list[tuple[str, typ.Optional[str], str]] = field(default_factory=list)
    deliveries: list[Delivery] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def route(self, address: str, rule: typ.Optional[str], outcome: str) -> None:
        """Note which recipient an address went to. `outcome` is 'matched',
        'unknown', 'no_match' or 'invalid'."""
        with self._lock:
            self.routes.append((address, rule, outcome))

    def delivered(self, delivery: Delivery) -> None:
        """Note the result of one service."""
        with self._lock:
            self.deliveries.append(delivery)

    def status(self) -> str:
        """The overall outcome, one of `STATUSES`."""
        if not any(outcome == 'matched' for _, _, outcome in self.routes):
            return 'no_route'
        if not self.deliveries:
            return 'nothing_sent'
        failed = sum(1 for d in self.deliveries if not d.ok)
        if not failed:
            return 'delivered'
        return 'failed' if failed == len(self.deliveries) else 'partial'


_current: contextvars.ContextVar[typ.Optional[Trace]] = contextvars.ContextVar(
    'msgflock_trace', default=None)
_active: typ.Optional['ActivityLog'] = None


def current() -> typ.Optional[Trace]:
    """The trace of the message being handled, if it is being recorded."""
    return _current.get()


def note_route(address: str, rule: typ.Optional[str], outcome: str) -> None:
    """Record a routing decision on the current trace, if any."""
    trace = _current.get()
    if trace is not None:
        trace.route(address, rule, outcome)


def configure(log: typ.Optional['ActivityLog']) -> None:
    """Make `log` the one incoming messages are recorded in (None: stop)."""
    global _active  # pylint: disable=global-statement
    _active = log


def active() -> typ.Optional['ActivityLog']:
    """The log messages are recorded in, if any."""
    return _active


@contextlib.contextmanager
def tracing(trace: Trace) -> typ.Iterator[typ.Optional[Trace]]:
    """Make a trace current while a message is handled. Yields None (and
    records nothing) when no log is configured."""
    if _active is None:
        yield None
        return
    token = _current.set(trace)
    try:
        yield trace
    finally:
        _current.reset(token)


def finish(trace: typ.Optional[Trace], response: str,
           status: typ.Optional[str] = None) -> None:
    """Store a finished trace with the reply the sender got."""
    log = _active
    if trace is None or log is None:
        return
    try:
        log.record(trace, response, status)
    except Exception:  # pylint: disable=broad-except
        _logger.exception('Could not write to the message log')


class _CaptureHandler(logging.Handler):
    """Collects Apprise's warnings and errors for the delivery that is being
    made in the current context."""

    def emit(self, record: logging.LogRecord) -> None:
        sink = _capture.get()
        if sink is not None:
            try:
                sink.append(record.getMessage())
            except Exception:  # pylint: disable=broad-except
                pass


_capture: contextvars.ContextVar[typ.Optional[list[str]]] = contextvars.ContextVar(
    'msgflock_capture', default=None)
_handler_lock = threading.Lock()
_handler_installed = False


def _install_capture() -> None:
    global _handler_installed  # pylint: disable=global-statement
    with _handler_lock:
        if not _handler_installed:
            handler = _CaptureHandler(level=logging.WARNING)
            logging.getLogger('apprise').addHandler(handler)
            _handler_installed = True


@contextlib.contextmanager
def capture_errors() -> typ.Iterator[list[str]]:
    """Collect what Apprise logs (warnings and errors) in this context, which
    usually says why a service failed."""
    _install_capture()
    sink: list[str] = []
    token = _capture.set(sink)
    try:
        yield sink
    finally:
        _capture.reset(token)


def error_text(messages: list[str]) -> str:
    """Condense captured Apprise messages into one masked line."""
    seen: list[str] = []
    for message in messages:
        message = ' '.join(message.split())
        if message and message not in seen:
            seen.append(message)
    text = mask_urls(' · '.join(seen[-3:]))
    if len(text) > _ERROR_CHARS:
        text = text[:_ERROR_CHARS - 1] + '…'
    return text


class Message(typ.NamedTuple):
    """A stored log entry."""
    id: int
    ts: float
    input: str
    client: str
    login: typ.Optional[str]
    sender: str
    recipients: list[str]
    subject: str
    size: int
    attachments: list[tuple[str, int]]
    preview: str
    status: str
    response: str
    routes: list[tuple[str, typ.Optional[str], str]]
    deliveries: list[Delivery]
    ms: int


class Counter(typ.NamedTuple):
    """How often a recipient was used, since `since`."""
    rule: str
    hits: int
    delivered: int
    failed: int
    last_hit: typ.Optional[float]
    since: float


_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    input TEXT NOT NULL,
    client TEXT NOT NULL DEFAULT '',
    login TEXT,
    sender TEXT NOT NULL DEFAULT '',
    recipients TEXT NOT NULL DEFAULT '[]',
    subject TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    attachments TEXT NOT NULL DEFAULT '[]',
    preview TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    response TEXT NOT NULL DEFAULT '',
    routes TEXT NOT NULL DEFAULT '[]',
    deliveries TEXT NOT NULL DEFAULT '[]',
    rules TEXT NOT NULL DEFAULT '',
    ms INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS messages_ts ON messages (ts);
CREATE TABLE IF NOT EXISTS counters (
    rule TEXT PRIMARY KEY,
    hits INTEGER NOT NULL DEFAULT 0,
    delivered INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    last_hit REAL,
    since REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
"""


class ActivityLog:
    """The message log and recipient counters in one SQLite file."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False,
                                   isolation_level=None, timeout=5)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            try:
                self._db.execute('PRAGMA journal_mode=WAL')
            except sqlite3.DatabaseError:
                pass
            self._db.executescript(_SCHEMA)
        self.prune()

    def close(self) -> None:
        """Close the database."""
        with self._lock:
            self._db.close()

    # ---- settings ----

    def settings(self) -> dict[str, int]:
        """Retention and privacy settings, with defaults filled in."""
        with self._lock:
            rows = self._db.execute('SELECT key, value FROM settings').fetchall()
        values = dict(DEFAULTS)
        values.update({row['key']: int(row['value']) for row in rows
                       if row['key'] in DEFAULTS})
        return values

    def update_settings(self, **values: int) -> None:
        """Change settings (retention_days, max_messages, store_preview)."""
        with self._lock:
            for key, value in values.items():
                if key not in DEFAULTS:
                    raise KeyError(key)
                self._db.execute(
                    'INSERT INTO settings (key, value) VALUES (?, ?) '
                    'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
                    (key, int(value)))
        self.prune()
        if not values.get('store_preview', 1):
            with self._lock:
                self._db.execute("UPDATE messages SET preview = ''")

    # ---- writing ----

    def record(self, trace: Trace, response: str,
               status: typ.Optional[str] = None) -> int:
        """Store a finished message and count its routes. Returns its id."""
        settings = self.settings()
        status = status or trace.status()
        now = time.time()
        text = preview(trace.body, trace.html) if settings['store_preview'] else ''
        rules = sorted({rule for _, rule, outcome in trace.routes
                        if outcome == 'matched' and rule})
        deliveries = [d.__dict__ for d in trace.deliveries]
        with self._lock:
            self._db.execute('BEGIN')
            try:
                cursor = self._db.execute(
                    'INSERT INTO messages (ts, input, client, login, sender, '
                    'recipients, subject, size, attachments, preview, status, '
                    'response, routes, deliveries, rules, ms) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (trace.started, trace.input, trace.client, trace.login,
                     trace.sender, json.dumps(trace.recipients), trace.subject,
                     trace.size, json.dumps(trace.attachments), text, status,
                     response, json.dumps(trace.routes), json.dumps(deliveries),
                     ''.join(f'|{r}|' for r in rules),
                     int((now - trace.started) * 1000)))
                for _, rule, outcome in trace.routes:
                    name = rule if outcome == 'matched' and rule else {
                        'unknown': UNKNOWN, 'no_match': NO_MATCH,
                        'invalid': INVALID}.get(outcome)
                    if name is None:
                        continue
                    sent = [d for d in trace.deliveries if d.rule == name]
                    ok = bool(sent) and all(d.ok for d in sent)
                    failed = any(not d.ok for d in sent)
                    self._db.execute(
                        'INSERT INTO counters (rule, hits, delivered, failed, '
                        'last_hit, since) VALUES (?, 1, ?, ?, ?, ?) '
                        'ON CONFLICT(rule) DO UPDATE SET hits = hits + 1, '
                        'delivered = delivered + excluded.delivered, '
                        'failed = failed + excluded.failed, '
                        'last_hit = excluded.last_hit',
                        (name, int(ok), int(failed), trace.started, now))
                self._db.execute('COMMIT')
            except BaseException:
                self._db.execute('ROLLBACK')
                raise
            message_id = int(cursor.lastrowid or 0)
        if message_id % 50 == 0:
            self.prune()
        return message_id

    def prune(self) -> int:
        """Drop messages past the retention limits. Returns how many."""
        settings = self.settings()
        cutoff = time.time() - settings['retention_days'] * 86400
        with self._lock:
            removed = self._db.execute(
                'DELETE FROM messages WHERE ts < ?', (cutoff,)).rowcount
            removed += self._db.execute(
                'DELETE FROM messages WHERE id <= (SELECT id FROM messages '
                'ORDER BY id DESC LIMIT 1 OFFSET ?)',
                (max(settings['max_messages'], 1),)).rowcount
        return max(removed, 0)

    def clear(self) -> None:
        """Delete every logged message (counters stay)."""
        with self._lock:
            self._db.execute('DELETE FROM messages')

    def reset_counters(self, rule: typ.Optional[str] = None) -> None:
        """Reset one recipient's counter, or all of them."""
        with self._lock:
            if rule is None:
                self._db.execute('DELETE FROM counters')
            else:
                self._db.execute('DELETE FROM counters WHERE rule = ?', (rule,))

    # ---- reading ----

    def messages(self, limit: int = 100, before: typ.Optional[int] = None,
                 status: str = '', input_: str = '', rule: str = '',
                 search: str = '') -> list[Message]:
        """Logged messages, newest first, with optional filters."""
        where, args = self._filters(status, input_, rule, search)
        if before:
            where.append('id < ?')
            args.append(before)
        sql = 'SELECT * FROM messages'
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY id DESC LIMIT ?'
        args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [_message(row) for row in rows]

    def message(self, message_id: int) -> typ.Optional[Message]:
        """One logged message."""
        with self._lock:
            row = self._db.execute(
                'SELECT * FROM messages WHERE id = ?', (message_id,)).fetchone()
        return _message(row) if row else None

    @staticmethod
    def _filters(status: str, input_: str, rule: str,
                 search: str) -> tuple[list[str], list[typ.Any]]:
        where: list[str] = []
        args: list[typ.Any] = []
        if status == 'problems':
            where.append("status NOT IN ('delivered')")
        elif status:
            where.append('status = ?')
            args.append(status)
        if input_:
            where.append('input = ?')
            args.append(input_)
        if rule:
            where.append("rules LIKE ? ESCAPE '\\'")
            args.append('%|' + _like(rule) + '|%')
        if search:
            pattern = '%' + _like(search) + '%'
            where.append(
                "(subject LIKE ? ESCAPE '\\' OR sender LIKE ? ESCAPE '\\' "
                "OR recipients LIKE ? ESCAPE '\\' OR login LIKE ? ESCAPE '\\')")
            args.extend([pattern] * 4)
        return where, args

    def summary(self, since: float) -> dict[str, int]:
        """Message counts by status since a time."""
        with self._lock:
            rows = self._db.execute(
                'SELECT status, COUNT(*) AS n FROM messages WHERE ts >= ? '
                'GROUP BY status', (since,)).fetchall()
        counts = {row['status']: int(row['n']) for row in rows}
        counts['total'] = sum(counts.values())
        return counts

    def stored(self) -> int:
        """How many messages the log holds."""
        with self._lock:
            return int(self._db.execute(
                'SELECT COUNT(*) FROM messages').fetchone()[0])

    def counters(self) -> dict[str, Counter]:
        """Every recipient's counter, by recipient key."""
        with self._lock:
            rows = self._db.execute('SELECT * FROM counters').fetchall()
        return {row['rule']: Counter(
            rule=row['rule'], hits=int(row['hits']),
            delivered=int(row['delivered']), failed=int(row['failed']),
            last_hit=row['last_hit'], since=float(row['since'])) for row in rows}


def _like(text: str) -> str:
    return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def _message(row: sqlite3.Row) -> Message:
    return Message(
        id=int(row['id']), ts=float(row['ts']), input=row['input'],
        client=row['client'], login=row['login'], sender=row['sender'],
        recipients=json.loads(row['recipients']), subject=row['subject'],
        size=int(row['size']),
        attachments=[tuple(a) for a in json.loads(row['attachments'])],
        preview=row['preview'], status=row['status'], response=row['response'],
        routes=[tuple(r) for r in json.loads(row['routes'])],
        deliveries=[Delivery(**d) for d in json.loads(row['deliveries'])],
        ms=int(row['ms']))


_logs: dict[Path, ActivityLog] = {}


def open_log(path: Path) -> ActivityLog:
    """The log stored at `path`, opened once per process."""
    key = Path(path).resolve()
    if key not in _logs:
        _logs[key] = ActivityLog(key)
    return _logs[key]
