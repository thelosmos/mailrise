=============
Web interface
=============

MsgFlock includes an optional web interface for editing its configuration
file. It runs inside the MsgFlock process, so there is still only one
container, and every change you save is checked and applied immediately.

What it does
============

- **Recipients**: add, edit, reorder and delete the entries under
  ``configs``: the address or wildcard pattern, the conditions a message
  must meet (``msgflock.match``: input, login or token, sender, subject),
  the Apprise URLs and their
  tags, the title and body templates, the body format, and any other Apprise
  YAML keys. "Add a service" opens a guided form for any of the services your
  installed Apprise supports (more than 100), with every field and option Apprise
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
  is remembered in this browser (a ``msgflock_theme`` cookie).

Values can be written as ``!env_var NAME [default]`` in any field to read them
from the environment, as in a hand-written file.

Every save is validated with MsgFlock's own configuration loader and with
Apprise before it is written. Invalid changes are refused with the reason, so
a typo in the web interface can't stop MsgFlock.

Apprise API input
=================

Besides email, MsgFlock can accept notifications over HTTP the way an
`Apprise API <https://github.com/caronc/apprise-api>`_ server does. Turn it on
under **Inputs** (or add an ``http:`` section to the config). Anything that can
notify an Apprise API server can then send to MsgFlock, for example:

- An Apprise URL in another app: ``apprise://user:password@msgflock:8000/alerts``
  (``apprises://`` for HTTPS).
- ``curl``::

    curl -X POST http://msgflock:8000/notify/alerts -u user:password \
      -H 'Content-Type: application/json' \
      -d '{"title": "Backup", "body": "Finished", "type": "success"}'

Requests go to ``POST /notify/<recipient>`` (or ``POST /notify`` with an
``X-Apprise-Config-ID`` header), as JSON or a form, with ``body`` (required),
``title``, ``type`` (info, success, warning, failure), ``format`` (text,
markdown, html), ``tag`` (only notify URLs with that tag), and attachments as
multipart files or JSON ``attachments: [{filename, base64}]``. ``GET /status``
answers ``OK``.

Each request is routed exactly like an email to ``<recipient>@msgflock.local``:
the title is the subject, the sender is ``apprise-api@msgflock.local``, and the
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
    docker compose logs msgflock

The log shows a one-time **setup token**. Open ``https://<host>:8443``, enter
the token and choose the admin user name and password (at least 10
characters). If there is no configuration file yet, the SMTP server starts as
soon as you save a valid one.

With plain Docker::

    docker run -d --name msgflock -e MSGFLOCK_WEB=1 \
      -p 8025:8025 -p 8443:8443 -p 8000:8000 \
      -v msgflock-config:/config -v msgflock-data:/data \
      thelosmos/msgflock /config/msgflock.conf

Mount a *folder* for the configuration (``/config``) rather than a single
file, so the file can be replaced atomically when you save.

Without Docker, install the extra and pass ``--web``::

    pip install "msgflock[web]"
    MSGFLOCK_WEB_DATA=./data msgflock --web ./msgflock.conf

Applying changes
================

MsgFlock now reloads its configuration file whenever it changes, whether it was
saved from the web interface or edited by hand (and on ``SIGHUP``). New
recipients, templates and SMTP logins apply to the next connection without a
restart. If the new file is invalid, MsgFlock logs the error and keeps the
previous configuration.

These settings are bound when the SMTP listener starts, so they need a
container restart: listen address and port, TLS mode and certificate files,
the advertised hostname, ``import_code``, and turning SMTP authentication on or
off. The web interface tells you when a change needs one. Pass
``--no-reload`` to turn off file watching.

Message log and counters
========================

The **Messages** page lists every email and Apprise API request MsgFlock
received, newest first: when it came in, through which input and login, the
sender, the addresses, the subject, its size and attachments, and the reply the
sender got. Open an entry to see which recipient took each address (or why none
did) and one line per notified service, with Apprise's reason when a service
failed. Filter by result, input, recipient or text, page back to older
messages, and turn on "Refresh every 5 seconds" to watch messages arrive.

To show a result per service, a message is sent to each of a recipient's
services separately while the log is on. As before, if any service fails, an
email gets ``450`` and an Apprise API request gets ``424``.

- **What is stored**: metadata, plus the first 200 characters of the body
  (turn this off under *Log settings*; turning it off also removes the stored
  previews). Service URLs are reduced to scheme and host, and URLs in error
  messages are masked, so tokens and passwords are never written to the log.
- **Retention**: 7 days or 5,000 messages by default, whichever limit comes
  first. Change both under *Log settings*.
- **Who sees what**: every role sees the log; only editors and admins see body
  previews, change the settings, clear the log or reset counters.
- **Counters**: the **Recipients** page shows how many messages each recipient
  took, when it last did and how many had a failed service, plus counters for
  addresses that fit no recipient, addresses whose recipients' conditions all
  failed, and invalid addresses. Counters survive restarts and clearing the
  log; reset one or all of them on that page. A counter follows the
  recipient's name, so a renamed recipient starts again from zero (the old
  counter is listed until you reset it).

Everything is kept in ``/data/activity.sqlite3``. Set
``MSGFLOCK_WEB_MESSAGE_LOG=off`` to record nothing. The log only exists while
the web interface runs inside MsgFlock (``--web`` or ``MSGFLOCK_WEB=1``).

Security
========

- **Accounts**: users and their roles are kept in ``/data/users.json``, with
  passwords as Argon2 hashes. See `Users, roles and single sign-on`_.
- **Sessions** are signed, HttpOnly, SameSite=Strict cookies that expire after
  12 hours (``MSGFLOCK_WEB_SESSION_HOURS``). Changing a password signs out
  that user's other sessions; disabling or deleting a user signs them out at
  once, and a new role applies at their next click. Every form is protected against cross-site request forgery.
- **Brute force**: five failed logins from one address lock it out for five
  minutes.
- **HTTPS**: the interface only serves HTTPS by default. Give it a certificate
  with ``MSGFLOCK_WEB_CERTFILE`` and ``MSGFLOCK_WEB_KEYFILE``; otherwise it
  generates a self-signed one in ``/data`` (your browser will warn about it
  once).

Users, roles and single sign-on
===============================

The web interface has any number of users, each with one role:

- **Admin**: everything, plus the **Users** and **Sign-in** pages.
- **Editor**: changes recipients, inputs, logins and the YAML, restores
  backups and sends tests.
- **Viewer**: sees the overview, recipients (with the routing tester) and
  inputs, read-only. Apprise URLs only show their service (``discord://…``),
  and the Logins, YAML, Backups and download pages are hidden, because they
  contain passwords and tokens.

The first admin is created with the setup token, or from
``MSGFLOCK_WEB_ADMIN_USER`` and ``MSGFLOCK_WEB_ADMIN_PASSWORD``. Admins add,
disable and delete users and reset passwords on the **Users** page. The last
enabled admin can't be demoted, disabled or deleted.

Upgrading from a version with a single admin moves ``/data/admin.json`` into
``users.json`` as an admin (the old file is kept as ``admin.json.migrated``).

**Locked out?** Set ``MSGFLOCK_WEB_ADMIN_PASSWORD`` and
``MSGFLOCK_WEB_ADMIN_RESET=1`` and restart: the ``MSGFLOCK_WEB_ADMIN_USER``
account (``admin`` by default) becomes an enabled password admin with that
password. Remove ``MSGFLOCK_WEB_ADMIN_RESET`` afterwards.

Sign-in settings
----------------

Admins set up single sign-on on the **Sign-in** page, which saves to
``/data/auth.json``. Every setting also has an environment variable (see
the table below). A variable wins over the page; the page lists every
variable that is set and its value, showing secrets only as "set".

**OpenID Connect** works with Authentik, Authelia, Keycloak, Pocket ID,
Zitadel, Google, Microsoft Entra and other providers. Create a web client at
the provider with the redirect URL the page shows
(``https://<host>/auth/oidc/callback``), and enter the issuer URL, client ID
and secret. MsgFlock reads the provider's discovery document and uses the
authorization code flow with PKCE, state and nonce, and checks the ID token's
signature, issuer, audience and expiry. The user name comes from
``preferred_username`` (or ``email``), and groups from the ``groups`` claim or
the userinfo endpoint; a dotted claim name such as ``realm_access.roles``
reaches nested claims (Keycloak).

**Trusted proxy headers** are for a reverse proxy that signs people in itself
(Authelia, Authentik's proxy outpost, oauth2-proxy, Cloudflare Access,
Tailscale) and passes the user name and groups in headers, by default
``Remote-User``, ``Remote-Groups`` and ``Remote-Email``. For Authentik use
``X-authentik-username`` and ``X-authentik-groups``. The headers are only
believed from the addresses in ``MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES`` (the
proxy's own address as MsgFlock sees it, not ``X-Forwarded-For``) and
ignored, with a warning in the log, from anywhere else. **Make sure nothing
can reach the web port except through the proxy.** Set the proxy's sign-out
URL so that "Sign out" also ends the proxy session.

**Groups to roles**: list group names for each role, separated by commas
(case doesn't matter). A user gets the highest role any of their groups
grants, again at every sign-in, and is created at their first sign-in. With
no matching group they get the default role, or no access when there is
none. An admin can also add a single sign-on user on the Users page with a
role of its own; that role is kept when none of their groups match, which is
useful with providers that don't send groups. A single sign-on name that
matches a password account is refused, so a provider can't take over a
local account.

Once single sign-on works you can turn off password sign-in. If that locks
you out, set ``MSGFLOCK_WEB_LOCAL_LOGIN=on`` and restart.

Behind a reverse proxy
----------------------

To get a trusted certificate automatically, put a reverse proxy such as Caddy
in front. Either proxy to the HTTPS port, or turn the interface's own TLS off
and let the proxy handle it::

    environment:
      MSGFLOCK_WEB: "1"
      MSGFLOCK_WEB_TLS: "off"
      MSGFLOCK_WEB_PORT: "8080"
      MSGFLOCK_WEB_FORWARDED_ALLOW_IPS: "*"

and in the ``Caddyfile``::

    msgflock.example.com {
        reverse_proxy msgflock:8080
    }

Don't publish port 8080 to the outside when TLS is off. Login cookies are
marked Secure, so they only work through the HTTPS proxy.

Settings
========

==================================== ============= ====================================================
Variable                             Default       Meaning
==================================== ============= ====================================================
``MSGFLOCK_WEB``                     off           ``1`` turns the web interface on (same as ``--web``)
``MSGFLOCK_WEB_HOST``                ``0.0.0.0``   Address to listen on
``MSGFLOCK_WEB_PORT``                ``8443``      Port to listen on
``MSGFLOCK_WEB_TLS``                 ``auto``      ``auto`` (HTTPS) or ``off`` (behind a proxy)
``MSGFLOCK_WEB_CERTFILE``            (self-signed) Certificate chain file
``MSGFLOCK_WEB_KEYFILE``             (self-signed) Private key file
``MSGFLOCK_WEB_DATA``                ``/data``     Users, sign-in settings, session key, certificate, backups
``MSGFLOCK_WEB_ADMIN_USER``          ``admin``     Admin user name created on first start
``MSGFLOCK_WEB_ADMIN_PASSWORD``      (none)        Admin password created on first start
``MSGFLOCK_WEB_ADMIN_RESET``         off           ``1`` resets that admin's password at start
``MSGFLOCK_WEB_SESSION_HOURS``       ``12``        How long a login lasts
``MSGFLOCK_WEB_FORWARDED_ALLOW_IPS`` ``127.0.0.1`` Proxies trusted for ``X-Forwarded-*``
``MSGFLOCK_WEB_SMTP_HOST``           ``msgflock``  SMTP host used by "Send a test email"
``MSGFLOCK_WEB_BACKUPS``             ``20``        Backups to keep
``MSGFLOCK_WEB_MESSAGE_LOG``         on            ``off`` records no message log or counters
==================================== ============= ====================================================

Sign-in settings (each also on the **Sign-in** page; a variable wins):

======================================== ================================= ==================================================
Variable                                 Default                           Meaning
======================================== ================================= ==================================================
``MSGFLOCK_WEB_LOCAL_LOGIN``             ``on``                            Allow sign-in with a password
``MSGFLOCK_WEB_OIDC``                    ``off``                           Turn OpenID Connect on
``MSGFLOCK_WEB_OIDC_NAME``               ``single sign-on``                Name on the "Sign in with ..." button
``MSGFLOCK_WEB_OIDC_ISSUER``             (none)                            Issuer URL of the provider
``MSGFLOCK_WEB_OIDC_CLIENT_ID``          (none)                            Client ID
``MSGFLOCK_WEB_OIDC_CLIENT_SECRET``      (none)                            Client secret (empty for a public client)
``MSGFLOCK_WEB_OIDC_SCOPES``             ``openid profile email groups``   Scopes to ask for
``MSGFLOCK_WEB_OIDC_USERNAME_CLAIM``     ``preferred_username``            Claim with the user name
``MSGFLOCK_WEB_OIDC_GROUPS_CLAIM``       ``groups``                        Claim with the groups (dotted for nested)
``MSGFLOCK_WEB_OIDC_REDIRECT_URL``       (from the browser address)        Redirect URL, when it must be fixed
``MSGFLOCK_WEB_HEADER_AUTH``             ``off``                           Trust user headers from a proxy
``MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES``  (none, required)                  Proxy IPs or CIDR ranges, comma-separated
``MSGFLOCK_WEB_HEADER_USER``             ``Remote-User``                   User name header
``MSGFLOCK_WEB_HEADER_GROUPS``           ``Remote-Groups``                 Groups header (comma or pipe separated)
``MSGFLOCK_WEB_HEADER_EMAIL``            ``Remote-Email``                  Email header
``MSGFLOCK_WEB_HEADER_LOGOUT_URL``       (none)                            Where "Sign out" sends proxy users
``MSGFLOCK_WEB_ADMIN_GROUPS``            (none)                            Groups that make a user an admin
``MSGFLOCK_WEB_EDITOR_GROUPS``           (none)                            Groups that make a user an editor
``MSGFLOCK_WEB_VIEWER_GROUPS``           (none)                            Groups that make a user a viewer
``MSGFLOCK_WEB_DEFAULT_ROLE``            (none: no access)                 Role for users in none of those groups
======================================== ================================= ==================================================
