=============
Web interface
=============

Mailrise includes an optional web interface for editing its configuration
file. It runs inside the Mailrise process, so there is still only one
container, and every change you save is checked and applied immediately.

What it does
============

- **Recipients**: add, edit, reorder and delete the entries under
  ``configs``: the address or wildcard pattern, the conditions a message
  must meet (``mailrise.match``: input, login or token, sender, subject),
  the Apprise URLs and their
  tags, the title and body templates, the body format, and any other Apprise
  YAML keys. "Add a service" opens a guided form for any of the services your
  installed Apprise supports (about 200), with every field and option Apprise
  lists for it. "Edit" opens an existing URL back into the same form. URLs are
  built and checked by Apprise itself, so what you save is always valid. "Send test notification" sends straight through Apprise.
  Below the recipient list, "Which recipient gets a message?" tries an
  address, input, login, sender and subject against the saved file and shows
  which recipient would take it, and why the others were skipped. Nothing is
  sent.
- **Inputs**: turn the SMTP server and the Apprise API on or off, and set
  each one's address, port and TLS, plus ``import_code``.
- **Logins**: SMTP logins, and Apprise API logins and named bearer tokens.
- **YAML**: the whole file in a text editor, for anything else. Saving here
  keeps your comments; saving from the other pages rewrites the file without
  them.
- **Backups**: the previous version of the file is kept on every save
  (20 by default) and can be viewed or restored.
- **Send a test email** through the SMTP server, to check the whole path.
- **Light and dark mode**: the switch at the top right of every page picks
  Auto (follow the device's setting, the default), Light or Dark. The choice
  is remembered in this browser (a ``mailrise_theme`` cookie).

Values can be written as ``!env_var NAME [default]`` in any field to read them
from the environment, as in a hand-written file.

Every save is validated with Mailrise's own configuration loader and with
Apprise before it is written. Invalid changes are refused with the reason, so
a typo in the web interface can't stop Mailrise.

Apprise API input
=================

Besides email, Mailrise can accept notifications over HTTP the way an
`Apprise API <https://github.com/caronc/apprise-api>`_ server does. Turn it on
under **Inputs** (or add an ``http:`` section to the config). Anything that can
notify an Apprise API server can then send to Mailrise, for example:

- An Apprise URL in another app: ``apprise://user:password@mailrise:8000/alerts``
  (``apprises://`` for HTTPS).
- ``curl``::

    curl -X POST http://mailrise:8000/notify/alerts -u user:password \
      -H 'Content-Type: application/json' \
      -d '{"title": "Backup", "body": "Finished", "type": "success"}'

Requests go to ``POST /notify/<recipient>`` (or ``POST /notify`` with an
``X-Apprise-Config-ID`` header), as JSON or a form, with ``body`` (required),
``title``, ``type`` (info, success, warning, failure), ``format`` (text,
markdown, html), ``tag`` (only notify URLs with that tag), and attachments as
multipart files or JSON ``attachments: [{filename, base64}]``. ``GET /status``
answers ``OK``.

Each request is routed exactly like an email to ``<recipient>@mailrise.xyz``:
the title is the subject, the sender is ``apprise-api@mailrise.xyz``, and the
type works like the ``.failure`` suffix. Only configured recipients can be
reached; requests can't bring their own Apprise URLs.

Protect the API with logins or tokens on the **Logins** page; with neither, it
is open to anyone who can reach its port. Each token has a name. To send a
token's or login's messages somewhere of their own, tick only "Apprise API"
under "Arrives through" on a recipient and put the name under "Login is"
(``match.input: api`` and ``match.login: <name>`` in the YAML). It listens on port 8000 by default.

Running it
==========

With Docker Compose, use the ``docker-compose.yml`` in the repository::

    docker compose up -d
    docker compose logs mailrise

The log shows a one-time **setup token**. Open ``https://<host>:8443``, enter
the token and choose the admin user name and password (at least 10
characters). If there is no configuration file yet, the SMTP server starts as
soon as you save a valid one.

With plain Docker::

    docker run -d --name mailrise -e MAILRISE_WEB=1 \
      -p 8025:8025 -p 8443:8443 -p 8000:8000 \
      -v mailrise-config:/config -v mailrise-data:/data \
      thelosmos/mailrise /config/mailrise.conf

Mount a *folder* for the configuration (``/config``) rather than a single
file, so the file can be replaced atomically when you save.

Without Docker, install the extra and pass ``--web``::

    pip install "mailrise[web]"
    MAILRISE_WEB_DATA=./data mailrise --web ./mailrise.conf

Applying changes
================

Mailrise now reloads its configuration file whenever it changes, whether it was
saved from the web interface or edited by hand (and on ``SIGHUP``). New
recipients, templates and SMTP logins apply to the next connection without a
restart. If the new file is invalid, Mailrise logs the error and keeps the
previous configuration.

These settings are bound when the SMTP listener starts, so they need a
container restart: listen address and port, TLS mode and certificate files,
the advertised hostname, ``import_code``, and turning SMTP authentication on or
off. The web interface tells you when a change needs one. Pass
``--no-reload`` to turn off file watching.

Security
========

- **Login**: one admin account. The password is stored as an Argon2 hash in
  ``/data/admin.json``. To create it without the setup token, set
  ``MAILRISE_WEB_ADMIN_USER`` and ``MAILRISE_WEB_ADMIN_PASSWORD`` before the
  first start. To reset a forgotten password, delete ``admin.json`` and
  restart to get a new setup token.
- **Sessions** are signed, HttpOnly, SameSite=Strict cookies that expire after
  12 hours (``MAILRISE_WEB_SESSION_HOURS``). Changing the password signs out
  other sessions. Every form is protected against cross-site request forgery.
- **Brute force**: five failed logins from one address lock it out for five
  minutes.
- **HTTPS**: the interface only serves HTTPS by default. Give it a certificate
  with ``MAILRISE_WEB_CERTFILE`` and ``MAILRISE_WEB_KEYFILE``; otherwise it
  generates a self-signed one in ``/data`` (your browser will warn about it
  once).

Behind a reverse proxy
----------------------

To get a trusted certificate automatically, put a reverse proxy such as Caddy
in front. Either proxy to the HTTPS port, or turn the interface's own TLS off
and let the proxy handle it::

    environment:
      MAILRISE_WEB: "1"
      MAILRISE_WEB_TLS: "off"
      MAILRISE_WEB_PORT: "8080"
      MAILRISE_WEB_FORWARDED_ALLOW_IPS: "*"

and in the ``Caddyfile``::

    mailrise.example.com {
        reverse_proxy mailrise:8080
    }

Don't publish port 8080 to the outside when TLS is off. Login cookies are
marked Secure, so they only work through the HTTPS proxy.

Settings
========

==================================== ============= ====================================================
Variable                             Default       Meaning
==================================== ============= ====================================================
``MAILRISE_WEB``                     off           ``1`` turns the web interface on (same as ``--web``)
``MAILRISE_WEB_HOST``                ``0.0.0.0``   Address to listen on
``MAILRISE_WEB_PORT``                ``8443``      Port to listen on
``MAILRISE_WEB_TLS``                 ``auto``      ``auto`` (HTTPS) or ``off`` (behind a proxy)
``MAILRISE_WEB_CERTFILE``            (self-signed) Certificate chain file
``MAILRISE_WEB_KEYFILE``             (self-signed) Private key file
``MAILRISE_WEB_DATA``                ``/data``     Admin login, session key, certificate, backups
``MAILRISE_WEB_ADMIN_USER``          ``admin``     Admin user name created on first start
``MAILRISE_WEB_ADMIN_PASSWORD``      (none)        Admin password created on first start
``MAILRISE_WEB_SESSION_HOURS``       ``12``        How long a login lasts
``MAILRISE_WEB_FORWARDED_ALLOW_IPS`` ``127.0.0.1`` Proxies trusted for ``X-Forwarded-*``
``MAILRISE_WEB_SMTP_HOST``           ``mailrise``  SMTP host used by "Send a test email"
``MAILRISE_WEB_BACKUPS``             ``20``        Backups to keep
==================================== ============= ====================================================
