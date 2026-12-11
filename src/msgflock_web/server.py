"""
Serving the web interface: TLS setup and running uvicorn, either inside the
MsgFlock process or on its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import ipaddress
import logging
import socket
import typing as typ
from pathlib import Path

import uvicorn

from msgflock_web.settings import Settings

_logger = logging.getLogger(__name__)


def self_signed_certificate(data_dir: Path) -> tuple[str, str]:
    """Return (certfile, keyfile) for a self-signed certificate in the data
    folder, creating it on first use."""
    certfile = data_dir / 'selfsigned.crt'
    keyfile = data_dir / 'selfsigned.key'
    if certfile.exists() and keyfile.exists():
        return str(certfile), str(keyfile)

    # pylint: disable=import-outside-toplevel
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    hostname = socket.gethostname()
    name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, 'MsgFlock web interface')]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    alt_names: list[x509.GeneralName] = [
        x509.DNSName('localhost'),
        x509.DNSName(hostname),
        x509.IPAddress(ipaddress.ip_address('127.0.0.1')),
    ]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(alt_names), critical=False)
        .sign(key, hashes.SHA256())
    )
    data_dir.mkdir(parents=True, exist_ok=True)
    keyfile.touch(mode=0o600)
    keyfile.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    _logger.warning(
        'Generated a self-signed certificate for the web interface. Browsers '
        'will warn about it; provide MSGFLOCK_WEB_CERTFILE/KEYFILE or use a '
        'reverse proxy for a trusted certificate.'
    )
    return str(certfile), str(keyfile)


def uvicorn_config(app: typ.Any, settings: Settings) -> uvicorn.Config:
    """The uvicorn configuration for these settings."""
    tls: dict[str, str] = {}
    if settings.tls != 'off':
        if settings.certfile and settings.keyfile:
            tls = {'ssl_certfile': settings.certfile, 'ssl_keyfile': settings.keyfile}
        else:
            certfile, keyfile = self_signed_certificate(settings.data_dir)
            tls = {'ssl_certfile': certfile, 'ssl_keyfile': keyfile}
    elif settings.secure_cookies:
        _logger.warning(
            'MSGFLOCK_WEB_TLS=off: serve the web interface through an HTTPS '
            'reverse proxy. Login cookies are only sent over HTTPS.'
        )
    return uvicorn.Config(
        app,
        host=settings.host,
        port=settings.port,
        log_level='warning',
        # The app handles X-Forwarded-* itself (after noting the direct peer
        # for trusted header sign-in), with the same trusted proxies.
        proxy_headers=False,
        server_header=False,
        access_log=False,
        ssl_certfile=tls.get('ssl_certfile'),
        ssl_keyfile=tls.get('ssl_keyfile'),
    )


class EmbeddedServer(uvicorn.Server):
    """A uvicorn server that leaves signal handling to MsgFlock."""

    @contextlib.contextmanager
    def capture_signals(self) -> typ.Generator[None, None, None]:
        yield


def start_embedded(
    loop: asyncio.AbstractEventLoop,
    settings: Settings,
    on_saved: typ.Callable[[], typ.Any],
) -> EmbeddedServer:
    """Start the web interface on MsgFlock's event loop."""
    from msgflock_web.app import create_app  # pylint: disable=import-outside-toplevel

    app = create_app(settings, on_saved=on_saved)
    server = EmbeddedServer(uvicorn_config(app, settings))
    scheme = 'http' if settings.tls == 'off' else 'https'
    _logger.info(
        'Web interface listening on %s://%s:%d', scheme, settings.host, settings.port
    )
    loop.create_task(server.serve())
    return server


def run_standalone() -> None:
    """Run only the web interface (useful for development)."""
    logging.basicConfig(
        level=logging.INFO, format='[%(asctime)s] %(levelname)s:%(name)s:%(message)s'
    )
    from msgflock_web.app import create_app  # pylint: disable=import-outside-toplevel
    # pylint: disable-next=import-outside-toplevel
    from msgflock.skeleton import warn_old_env_vars

    warn_old_env_vars()
    settings = Settings.from_env()
    uvicorn.Server(uvicorn_config(create_app(settings), settings)).run()
