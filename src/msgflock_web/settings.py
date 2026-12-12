"""
Runtime settings for the web interface, read from environment variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def _env(name: str, default: str = '') -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    """Settings for one web interface instance.

    Attributes:
        config_path: The MsgFlock configuration file to edit.
        data_dir: Where the admin login, session key, certificates and config
            backups are kept.
        host: Address to listen on.
        port: Port to listen on.
        tls: "auto" (use certfile/keyfile, or a generated self-signed
            certificate), or "off" (plain HTTP, for use behind a reverse proxy).
        certfile: TLS certificate chain file.
        keyfile: TLS private key file.
        admin_user: Admin user name to create on first start.
        admin_password: Admin password to create on first start.
        session_hours: How long a login lasts.
        forwarded_allow_ips: Proxies trusted to set X-Forwarded-* headers.
        smtp_host: How to reach MsgFlock's SMTP listener for test emails.
        backups: How many previous config versions to keep.
    """

    config_path: Path
    data_dir: Path
    host: str
    port: int
    tls: str
    certfile: str
    keyfile: str
    admin_user: str
    admin_password: str
    session_hours: float
    forwarded_allow_ips: str
    smtp_host: str
    backups: int

    @property
    def activity_path(self) -> Optional[Path]:
        """Where the message log and recipient counters are kept, or None if
        MSGFLOCK_WEB_MESSAGE_LOG=off turned them off."""
        if _env('MSGFLOCK_WEB_MESSAGE_LOG').lower() in ('0', 'off', 'false', 'no'):
            return None
        return self.data_dir / 'activity.sqlite3'

    @property
    def secure_cookies(self) -> bool:
        """Mark cookies Secure unless explicitly told the UI is served over HTTP."""
        return _env('MSGFLOCK_WEB_INSECURE_COOKIES').lower() not in ('1', 'true', 'yes')

    @classmethod
    def from_env(cls) -> Settings:
        """Read settings from MSGFLOCK_WEB_* environment variables."""
        return cls(
            config_path=Path(_env('MSGFLOCK_CONFIG', '/config/msgflock.conf')),
            data_dir=Path(_env('MSGFLOCK_WEB_DATA', '/data')),
            host=_env('MSGFLOCK_WEB_HOST', '0.0.0.0'),
            port=int(_env('MSGFLOCK_WEB_PORT', '8443')),
            tls=_env('MSGFLOCK_WEB_TLS', 'auto').lower(),
            certfile=_env('MSGFLOCK_WEB_CERTFILE'),
            keyfile=_env('MSGFLOCK_WEB_KEYFILE'),
            admin_user=_env('MSGFLOCK_WEB_ADMIN_USER', 'admin'),
            admin_password=os.environ.get('MSGFLOCK_WEB_ADMIN_PASSWORD', ''),
            session_hours=float(_env('MSGFLOCK_WEB_SESSION_HOURS', '12')),
            forwarded_allow_ips=_env('MSGFLOCK_WEB_FORWARDED_ALLOW_IPS', '127.0.0.1'),
            smtp_host=_env('MSGFLOCK_WEB_SMTP_HOST', 'msgflock'),
            backups=int(_env('MSGFLOCK_WEB_BACKUPS', '20')),
        )
