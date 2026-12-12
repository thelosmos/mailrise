.. image:: https://raw.githubusercontent.com/thelosmos/msgflock/main/docs/logo/msgflock-wordmark-light-bg.svg#gh-light-mode-only
  :alt: MsgFlock
  :width: 320

.. image:: https://raw.githubusercontent.com/thelosmos/msgflock/main/docs/logo/msgflock-wordmark-dark-bg.svg#gh-dark-mode-only
  :alt: MsgFlock
  :width: 320


========
msgflock
========


A self-hosted notification gateway. Devices and apps send MsgFlock an email
or an Apprise API request, and MsgFlock turns it into a notification on any of
the 100+ services `Apprise <https://github.com/caronc/apprise>`_ supports.

.. |tests| image:: https://github.com/thelosmos/msgflock/actions/workflows/tests.yml/badge.svg
  :alt: Tests
  :target: https://github.com/thelosmos/msgflock/actions/workflows/tests.yml

.. |commit| image:: https://badgen.net/github/last-commit/thelosmos/msgflock/main
  :alt: Last commit

.. |ghcr| image:: https://img.shields.io/badge/image-ghcr.io%2Fthelosmos%2Fmsgflock-blue
  :alt: Container image
  :target: https://github.com/thelosmos/msgflock/pkgs/container/msgflock

|tests| |commit| |ghcr|

If you're new to MsgFlock, start with the `wiki <https://github.com/thelosmos/msgflock/wiki>`_.
It walks from installation to your first notification and has examples for
cameras, NAS devices and Home Assistant.

What MsgFlock does
==================

Cameras, NAS boxes, routers, servers, scripts and home automation all send
alerts, but many of them can only send an email, and each supports only a few
notification services. MsgFlock runs on your network, between those devices
and the services you use:

1. It takes messages in two ways:

   - Email (SMTP): anything that can send email points at MsgFlock instead
     of a real mail server. You don't need a mailbox or an email account, and
     you don't have to copy a Gmail password onto every device.
   - Apprise API (HTTP): MsgFlock answers like an
     `Apprise API <https://github.com/caronc/apprise-api>`_ server, so Home
     Assistant, ``apprise://`` URLs and a one-line ``curl`` can send to it.

2. It routes each message to a recipient. A recipient is an address such as
   ``alerts@msgflock.local``. MsgFlock picks the recipient from the address and,
   if you like, from the sender, the subject, which input the message came
   through, and the login or API token it was sent with. A suffix such as
   ``alerts.failure@`` sets the notification type (info, success, warning or
   failure).

3. It sends the message to every notification service of that recipient: Discord,
   Telegram, ntfy, Pushover, Slack, Matrix, Gotify, Home Assistant, email and
   the rest of Apprise's list. The subject becomes the title, the body the
   text (both adjustable with templates), and attachments such as camera
   snapshots are passed along where the service supports them.

.. image:: https://raw.githubusercontent.com/thelosmos/msgflock/main/src/msgflock/asset/homelab-diagram.png
  :alt: A block diagram demonstrating how MsgFlock accepts messages from a
        variety of sources and produces notifications for a variety of services

It runs as a single container (or a plain Python program) and includes:

- A web interface over HTTPS for the whole configuration: a guided form
  for every Apprise service, test buttons, a routing tester that shows which
  recipient a message would reach, a YAML editor, automatic backups, and
  light and dark mode.
- Users and roles (admin, editor, viewer) with optional single sign-on
  through OpenID Connect (Authentik, Authelia, Keycloak and others) or a
  trusted reverse proxy.
- Live reload: changes apply without a restart, whether saved in the web
  interface or in the YAML file by hand.

MsgFlock doesn't store messages as mail. The web interface keeps a short message log (sender, recipients, subject, result and a
200-character preview, for 7 days or 5,000 messages, in ``/data``), which you
can turn off with ``MSGFLOCK_WEB_MESSAGE_LOG=off``.

MsgFlock is built on `Mailrise <https://github.com/YoRyan/mailrise>`_ by Ryan
Young, the SMTP-to-Apprise gateway it started as a fork of, and keeps its MIT
license. Existing Mailrise configurations still work; see `Coming from
Mailrise`_. The `CHANGELOG <https://github.com/thelosmos/msgflock/blob/main/CHANGELOG.rst>`_
lists what changed.

    "After a few very negative experiences with mail providers and their
    detection of spam accounts in the last year... F––k email. I will never set
    up a mail account for notifications. And with Mailrise I don't have to
    anymore!"

    -- `u/Sarcism <https://www.reddit.com/r/selfhosted/comments/wwx0ue/comment/ilnqhkf/>`_

How it is configured
====================

Everything lives in one YAML file, which the web interface writes for you.
Each entry under ``configs`` is a recipient, and its value is an Apprise
`configuration <https://github.com/caronc/apprise/wiki/config_yaml>`__. A
minimal configuration with a single recipient for Pushover::

    configs:
      pushover:
        urls:
          - pover://[...]

Senders then address their email to::

    pushover@msgflock.local

or, for a red "failure" notification on services that support types::

    pushover.failure@msgflock.local

The same recipient is reachable over HTTP at ``POST /notify/pushover`` once the
Apprise API input is turned on. The full list of options is under
`Configuration`_ below.


Quick start
===========

With Docker Compose, download `docker-compose.yml <https://github.com/thelosmos/msgflock/blob/main/docker-compose.yml>`_ and
run::

    docker compose up -d
    docker compose logs msgflock

The log prints a one-time setup token. Open ``https://<your-server>:8443``
(accept the self-signed certificate warning), enter the token, create the admin
account, then add a recipient under **Recipients**. Devices can now send email
to ``<recipient>@msgflock.local`` through ``<your-server>:8025``.

The wiki's `First-run setup
<https://github.com/thelosmos/msgflock/wiki/First-run-setup>`_ page walks
through this one step at a time.


Installation
============

As a Docker container
---------------------

The image is published to the GitHub Container Registry as
``ghcr.io/thelosmos/msgflock`` for amd64 and arm64, with the web interface and
the Apprise API input included. ``latest`` is the newest release, and a release
is also tagged with its version (``2.0.0``, ``2.0`` and ``2``). ``main`` is the
newest unreleased code on the main branch, for testing.

The easiest setup is the included ``docker-compose.yml``, described above. It
mounts a *folder* at ``/config`` for the configuration file and another at
``/data`` for the web interface's login, certificate and backups.

Without the web interface, you can still run the image with a hand-written
configuration file, as with the original Mailrise. Put ``msgflock.conf`` in a
folder and mount that folder at ``/config``::

    docker run -d --name msgflock -p 8025:8025 \
      -v /path/to/config:/config \
      ghcr.io/thelosmos/msgflock

The image reads ``/config/msgflock.conf`` by default; give another path as the
container's command to use a different file. Mount a folder rather than a
single file: editors and the web interface replace the file when they save,
which a single-file bind mount does not pick up. Older setups that mount a
single file at ``/etc/msgflock.conf`` still work: when
``/config/msgflock.conf`` doesn't exist, the image uses that file instead.

MsgFlock runs as a non-root user (uid and gid 999). The container starts as
root only long enough to give ``/data``, ``/config`` and the configuration file
to that user, so host folders owned by root work as they are. Set ``PUID`` and
``PGID`` to run as a different host account instead. If you start the container
as another user yourself (``--user``), it can't change ownership: make the
folders writable by that user, for example ``chown -R 999:999 ./data``.

Notes for NAS users
^^^^^^^^^^^^^^^^^^^

Consumer NAS operating systems often conceal Docker's controls behind a GUI that
is opaque and difficult to troubleshoot. There are some known gotchas when using
MsgFlock with one:

* Unraid can only pass through directories, not files. Pass through a folder to
  ``/config`` and set the container's command (post arguments) to
  ``/config/msgflock.conf``. Never pass through your entire /etc directory;
  that breaks Python inside the container.
* TrueNAS SCALE and similar systems can run the container as root, which is
  fine: MsgFlock fixes the folder ownership and then drops to uid 999 (or
  ``PUID``/``PGID``) itself.

Web interface
-------------

The web interface is off unless you set ``MSGFLOCK_WEB=1`` (or pass ``--web``).
It is served by the MsgFlock process itself on port 8443 over HTTPS, has a
login, validates each change with MsgFlock and Apprise before saving, and
MsgFlock applies saved changes without a restart. See `docs/web.rst
<https://github.com/thelosmos/msgflock/blob/main/docs/web.rst>`_ for all of its settings, including running it behind a reverse
proxy.

With pip
--------

MsgFlock is not on PyPI yet (the `mailrise package on PyPI
<https://pypi.org/project/mailrise/>`_ is the original project, without
MsgFlock's features). Install it from GitHub (Python 3.10 or later, and ``git``, are needed)::

    pip install "msgflock[web] @ git+https://github.com/thelosmos/msgflock"

Leave out ``[web]`` if you need neither the web interface nor the Apprise API
input.

Once installed, you should write a configuration file and then configure MsgFlock
to run as a service. Here is the suggested systemd unit file::

    [Unit]
    Description=MsgFlock SMTP notification relay
    After=network-online.target

    [Service]
    ExecStart=/usr/local/bin/msgflock /etc/msgflock.conf
    Restart=on-failure

    [Install]
    WantedBy=multi-user.target

Add ``--web`` to the command line (and set ``MSGFLOCK_WEB_DATA`` to a writable
folder) to serve the web interface too.

From source
-----------

This repository is structured like any other Python package. To install it in
editable mode for development or debugging purposes, use::

    pip install -e .[testing,web]

Run the tests with ``pytest``. CI also runs ``flake8`` and ``mypy``. To build a
wheel, use::

    tox -e build

If you are using Visual Studio Code, a
`development container <https://code.visualstudio.com/docs/remote/containers>`_
is included with all the Python tooling necessary for working with MsgFlock.

Configuration
=============

You can edit everything below in the web interface. This section describes the
file it writes, for those who prefer to edit it by hand.

The ``msgflock`` program accepts a path to a YAML configuration file that
encapsulates the daemon's entire configuration. The root node of this file should
be a dictionary. MsgFlock accepts the following keys (periods denote
sub-dictionaries):

====================================== ========== ==========================================================================
Key                                    Type       Value
====================================== ========== ==========================================================================
configs.<name>                         dictionary ``<name>`` denotes the email address associated with the configuration.
                                                  Senders should address their emails to this address. ``<name>`` can be a
                                                  full email address, such as ``notify@mydomain.com``, or it can be a
                                                  username only, such as ``notify``, in which case the default
                                                  ``msgflock.local`` domain will be added (resulting in the full email address
                                                  ``notify@msgflock.local``).

                                                  `fnmatch <https://docs.python.org/3/library/fnmatch.html>`_ pattern
                                                  matching tokens are also accepted here, though they are considered special
                                                  characters in YAML and therefore must be enclosed in quoted strings.
                                                  Please also note that the domain component still defaults to
                                                  ``msgflock.local``, so to match any username on any domain, use ``*@*``.

                                                  Please note that the period character is reserved for sender flags, so it
                                                  cannot be used in the username component of the address.
                                                  ``bad.address`` is not okay, and neither is ``bad.address@mydomain.com``.

                                                  The dictionary value is the Apprise
                                                  `YAML configuration <https://github.com/caronc/apprise/wiki/config_yaml>`_
                                                  itself, exactly as it would be specified in a standalone file for Apprise.

                                                  In addition to the Apprise configuration, some MsgFlock-exclusive options
                                                  can be specified under this key. See the ``msgflock`` options below.
configs.<name>.msgflock.title_template string     The template string used to create notification titles. See "Template
                                                  strings" below.

                                                  Defaults to ``$subject ($from)``.
configs.<name>.msgflock.body_template  string     The template string used to create notification body texts. See "Template
                                                  strings" below.

                                                  Defaults to ``$body``.
configs.<name>.msgflock.body_format    string     Sets the data type for notification body texts. Must be ``text``,
                                                  ``html``, or ``markdown``. Apprise
                                                  `uses <https://github.com/caronc/apprise/wiki/Development_API#notify--send-notifications>`_
                                                  this information to determine whether or not the upstream notification
                                                  service can handle the provided content.

                                                  If not specified here, the data type is inferred from the body part of the
                                                  email message. So if you have your body template set to anything but the
                                                  default value of ``$body``, you might want to set a data type here.
configs.<name>.msgflock.match.from     string or  Only use this configuration if the sender's email address matches this
                                       list       `fnmatch <https://docs.python.org/3/library/fnmatch.html>`_ pattern, or
                                                  one of the patterns in a list. Matching ignores case, and the display name
                                                  is left out, so ``Front Door <cam@frontdoor.lan>`` is matched as
                                                  ``cam@frontdoor.lan``.

                                                  If the email doesn't match, MsgFlock moves on to the next configuration
                                                  whose ``<name>`` fits the recipient, in file order. If none is left, the
                                                  email is not forwarded for that recipient. Since every ``<name>`` must be
                                                  unique, add the fallback under a wildcard such as ``"cameras*"``.
configs.<name>.msgflock.match.subject  string or  Like ``match.from``, but matched against the email subject. When several
                                       list       ``match`` conditions are set, the message has to meet all of them.
configs.<name>.msgflock.match.input    string or  Only use this configuration for messages that arrive through these inputs:
                                       list       ``smtp`` (email) or ``api`` (the Apprise API, see ``http``).
configs.<name>.msgflock.match.login    string or  Only use this configuration for messages sent with one of these logins,
                                       list       as fnmatch patterns: an ``smtp.auth.basic`` user, an ``http.auth.basic``
                                                  user, or an ``http.auth.tokens`` token name. Messages sent without a
                                                  login never match.
import_code                            string     Allows advanced users to supply their own Python code to replace key
                                                  components of MsgFlock. Place the path to the Python source file here.
                                                  See "Custom routers and authenticators" below. Custom routers ignore any
                                                  data in the ``configs`` section, and custom authenticators ignore any
                                                  data in the ``smtp.auth`` section.
listen.host                            string     Specifies the network address to listen on.

                                                  Defaults to all interfaces.
listen.port                            number     Specifies the network port to listen on.

                                                  Defaults to 8025.
tls.mode                               string     Selects the operating mode for TLS encryption. Must be ``off``,
                                                  ``onconnect``, ``starttls``, or ``starttlsrequire``.

                                                  Defaults to off.
tls.certfile                           string     If TLS is enabled, specifies the path to the certificate chain file. This
                                                  file must be unencrypted and in PEM format. For testing purposes, you can
                                                  use the ``openssl`` command to
                                                  `create <https://aiosmtpd.aio-libs.org/en/latest/smtp.html#enabling-starttls>`_
                                                  a self-signed certificate.
tls.keyfile                            string     If TLS is enabled, specifies the path to the key file. This file must be
                                                  unencrypted and in PEM format. For testing purposes, you can use the
                                                  ``openssl`` command to
                                                  `create <https://aiosmtpd.aio-libs.org/en/latest/smtp.html#enabling-starttls>`_
                                                  a self-signed certificate.
smtp.auth.basic                        dictionary Enables basic authentication with a static username and password list.
                                                  Each entry in the dictionary represents a valid login. The key is the
                                                  username, while the value is the password.

                                                  Note that credentials will be sent over plaintext unless some form of TLS
                                                  is enabled.
smtp.hostname                          string     Specifies the hostname used when responding to the EHLO command.

                                                  Defaults to the system FQDN.
smtp.enabled                           boolean    Set to ``false`` to turn the SMTP server off, for example if only the
                                                  HTTP API below is used. Defaults to true.
http                                   dictionary Turns on the Apprise API input: an HTTP server that accepts
                                                  notifications the way an Apprise API server does
                                                  (``POST /notify/<name>``), so Apprise's ``apprise://`` URLs, Home
                                                  Assistant and scripts can send to MsgFlock. Requests are routed through
                                                  ``configs`` like emails, with the title as the subject. Needs
                                                  ``pip install "msgflock[web]"`` (included in the Docker image). See
                                                  ``docs/web.rst``.
http.enabled                           boolean    Set to ``false`` to turn the HTTP API off but keep its settings.
http.listen.host                       string     The network address to listen on. Defaults to all interfaces.
http.listen.port                       number     The network port to listen on. Defaults to 8000.
http.tls.certfile                      string     With ``http.tls.keyfile``, serve HTTPS using this certificate chain.
http.tls.keyfile                       string     The private key for ``http.tls.certfile``.
http.auth.basic                        dictionary HTTP basic auth logins (username: password), like ``smtp.auth.basic``.
http.auth.tokens                       dictionary Bearer tokens accepted in an ``Authorization: Bearer`` header, as
                                       or list    ``name: token``. The name is what ``match.login`` refers to. A plain list
                                                  also works; its tokens are named ``token1``, ``token2`` and so on. With
                                                  no logins and no tokens, the API is open to anyone who can reach it.
====================================== ========== ==========================================================================

.. _template-strings:

Template strings
----------------

You can use Python's `template strings
<https://docs.python.org/3/library/string.html#template-strings>`_ to specify
custom templates that MsgFlock will construct your notifications from. Templates
make use of variables that communicate information about the email message. Use
dollar signs (``$``) to insert variables.

The following variables are available for both title and body templates:

========== ====================================================================================
Identifier Value
========== ====================================================================================
subject    The email subject.
from       The sender's full address.
body       The full contents of the email body.
to         The full email address of the selected Apprise configuration.
config     The name of the selected Apprise configuration, unless it uses a custom domain, in
           which case this is equivalent to the "to" variable.
type       The class of Apprise notification. This is "info", "success", "warning", or
           "failure".
========== ====================================================================================

Sample file
-----------

If you are new to YAML syntax, you may find the `Online YAML Parser
<https://yaml-online-parser.appspot.com/>`_, which converts YAML syntax to the
underlying JSON structure, a useful aid.

.. code-block:: yaml

    configs:

      # You can send to this config with "basic_assistant@msgflock.local".
      #
      # The "-" is *very* important, even when configuring just a single URL.
      # Apprise requires urls to be a YAML *list*.
      #
      basic_assistant:
        urls:
          - hasio://HOST/ACCESS_TOKEN

      # You can send to this config with "telegram_and_discord@msgflock.local".
      #
      telegram_and_discord:
        urls:
          - tgram://MY_BOT_TOKEN
          - discord://WEBHOOK_ID/WEBHOOK_TOKEN
        # You can also control the layout of the message with custom template
        # strings.
        msgflock:
          title_template: "Urgent: ${body}"
          body_template: ""
          body_format: text

      # You can send to this config with "my_cool_name@mycooldomain.com".
      #
      my_cool_name@mycooldomain.com:
        urls:
          - pover://USER_KEY@TOKEN

      # You can send to this config with "cameras@msgflock.local", but it only
      # handles motion alerts from the front door camera. Any other email to
      # "cameras" falls through to the "cameras*" config below.
      #
      cameras:
        urls:
          - pover://USER_KEY@TOKEN
        msgflock:
          match:
            from: "*@frontdoor.lan"
            subject:
              - "*motion*"
              - "*person*"

      "cameras*":
        urls:
          - discord://WEBHOOK_ID/WEBHOOK_TOKEN

      # We also support wildcards with the fnmatch library; see
      # https://docs.python.org/3/library/fnmatch.html for the full syntax.
      #
      # YAML requires characters like "*" and "[" to be enclosed in quoted
      # strings.
      #
      # This pattern matches addresses like "awesomeperson@mycooldomain.com"
      # and "awesomemail@mycooldomain.com".
      #
      "awesome*@mycooldomain.com":
        urls:
          - pover://USER_KEY@TOKEN

      # Of course, it's also possible to pattern match by the domain.
      #
      "my_cool_name@*.net":
        urls:
          - pover://USER_KEY@TOKEN

      # Wildcard targets are evaluated in the order they appear in the
      # configuration file, and MsgFlock uses the first match. So, this config
      # will catch any addresses not matched by the previous targets.
      #
      # Note that if you use "*" as your pattern, MsgFlock will expand that to
      # "*@msgflock.local", which is probably not the catch-all target you wanted.
      #
      "*@*":
        urls:
          - discord://WEBHOOK_ID/WEBHOOK_TOKEN
          # You can also insert environment variables, a feature lifted directly
          # from Home Assistant. This is useful for reading secrets from
          # container orchestrators like Kubernetes.
          - !env_var MY_SECRET_URL

    # Finally, you can enable TLS encryption and/or SMTP authentication if you
    # want them.

    tls:
      mode: starttls
      certfile: /path/to/certificate.pem
      keyfile: /path/to/privatekey.pem

    smtp:
      auth:
        basic:
          username: password
          AzureDiamond: hunter2

Easy TLS with Traefik
---------------------

Given the popularity of Let's Encrypt, it can be a pain to get MsgFlock to work
with automatic certificate renewals. For easy TLS setup, I recommend running
MsgFlock in plaintext mode while using a fully-featured ACME client like Traefik
to handle encryption for you.

docker-compose.yml:

.. code-block:: yaml

    msgflock:
      image: ghcr.io/thelosmos/msgflock
      container_name: msgflock
      restart: unless-stopped
      volumes:
        - ./config:/config:ro   # holds msgflock.conf
      labels:
        traefik.tcp.routers.msgflock.rule: "HostSNI(`*`)"
        traefik.tcp.routers.msgflock.tls: "true"
        traefik.tcp.routers.msgflock.tls.certresolver: "letsencrypt"
        traefik.tcp.routers.msgflock.tls.domains[0].main: "my.public.msgflock.domain.com"
        traefik.tcp.routers.msgflock.tls.domains[0].sans: ""
        traefik.tcp.routers.msgflock.entrypoints: "mailsecure"

traefik.yml:

.. code-block:: yaml

    entryPoints:
      mailsecure:
        address: ":465"

    certificatesResolvers:
      letsencrypt:
        # ...

SMTP clients can then connect to my.public.msgflock.domain.com, on port 465,
using the TLS-on-connect mode.

Custom routers and authenticators
---------------------------------

If you are handy with Python and want to overcome the limitations of the
configuration format, you can replace MsgFlock's notification
routing and SMTP authentication logic with your own. Use the ``import_code``
directive in your configuration file with the path to a Python source file.

The router class, if provided, should be stored in a module-level variable named
``router``. The authenticator callback, if provided, should be stored in a
module-level variable named ``authenticator``.

For further details, refer to the
`sample file used for testing
<https://github.com/thelosmos/msgflock/blob/main/tests/noop_pluggable.py>`_, the
`MsgFlock router API
<https://github.com/thelosmos/msgflock/blob/main/src/msgflock/router.py>`_, and
the `aiosmtpd authenticator callback
<https://aiosmtpd.aio-libs.org/en/latest/auth.html#authenticator-callback>`_.

Coming from Mailrise
--------------------

MsgFlock 2.0 renamed everything that said "mailrise". The old names no longer
work, so an existing setup needs these changes (your Apprise URLs, recipients
and logins stay as they are):

======================================  ======================================
Mailrise                                MsgFlock
======================================  ======================================
``mailrise:`` in each recipient          ``msgflock:``
``MAILRISE_*`` environment variables     ``MSGFLOCK_*`` (for example
                                         ``MSGFLOCK_WEB=1``)
``mailrise`` and ``mailrise-web``        ``msgflock`` and ``msgflock-web``
commands
``mailrise.conf`` (compose:              ``msgflock.conf`` (compose:
``/config/mailrise.conf``)               ``/config/msgflock.conf``)
``ghcr.io/thelosmos/mailrise`` image     ``ghcr.io/thelosmos/msgflock``
``import mailrise.router`` in            ``import msgflock.router``
``import_code`` files
``recipient@mailrise.xyz``               ``recipient@msgflock.local``
======================================  ======================================

The last row is the one exception: email sent to ``@mailrise.xyz`` still reaches
the recipient of the same name, so devices you set up before keep working.

With Docker Compose, rename the config file inside the ``/config`` folder (or
volume), take the new `docker-compose.yml <https://github.com/thelosmos/msgflock/blob/main/docker-compose.yml>`_, carry over
your environment variables with their new names, and start it again. Web
interface users and settings in ``/data`` carry over unchanged; everyone signs in
again once because the session cookie was renamed.

Further reading
---------------

- `Wiki <https://github.com/thelosmos/msgflock/wiki>`_: beginner guides,
  example setups, troubleshooting and an FAQ.
- `docs/web.rst <https://github.com/thelosmos/msgflock/blob/main/docs/web.rst>`_: the web interface and the Apprise API input.
- `Apprise wiki <https://github.com/caronc/apprise/wiki>`_: the URL format of
  every notification service.
