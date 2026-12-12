=========
Changelog
=========

Version 2.0.0 (unreleased)
==========================

The fork of Mailrise is now called **MsgFlock**. This release is a clean break:
the old names stop working, except for the old ``mailrise.xyz`` domain. See
"Coming from Mailrise" in the README for the steps.

- BREAKING: Python packages ``msgflock`` and ``msgflock_web``, commands
  ``msgflock`` and ``msgflock-web``, the ``msgflock[web]`` extra
- BREAKING: the per-recipient ``mailrise:`` section is now ``msgflock:``
- BREAKING: environment variables ``MAILRISE_*`` are now ``MSGFLOCK_*``
- BREAKING: images ``ghcr.io/thelosmos/msgflock`` and ``thelosmos/msgflock``;
  default config file ``msgflock.conf``; container user ``msgflock`` (still uid
  999)
- Docker: the image now reads ``/config/msgflock.conf`` by default (it was
  ``/etc/msgflock.conf``), so mounting a folder at ``/config`` is enough. A
  single file mounted at ``/etc/msgflock.conf`` is still used when
  ``/config/msgflock.conf`` doesn't exist
- Releases: images are tagged per environment. Pull requests push ``:pr-N``
  (dev), ``main`` pushes ``:main`` and ``:sha-<commit>`` (staging), and a
  ``vX.Y.Z`` tag pushes ``:X.Y.Z``, ``:X.Y``, ``:X`` and ``:latest``
  (production) and creates the GitHub release. ``:latest`` now means the
  newest release instead of the newest commit on ``main``, and the ``:stable``
  tag is gone. See ``docs/environments.rst``
- Plain recipient names now default to ``@msgflock.local``; mail to
  ``@mailrise.xyz`` still reaches the same recipients
- Web interface cookies were renamed, so everyone signs in once more
- Web interface: **Messages** page with a log of incoming emails and Apprise
  API requests, the recipient each address went to and the result of every
  service (with Apprise's reason for failures); per-recipient hit counters on
  the Recipients page. Kept in ``/data/activity.sqlite3`` (7 days or 5,000
  messages by default); ``MSGFLOCK_WEB_MESSAGE_LOG=off`` turns it off

The changes below came before the rename, in the thelosmos/mailrise fork.

- FIX: Start with Apprise 2.3 and later, which rejected the default asset
  settings; support Apprise 1.4 through 2.x
- Require Python 3.10 or later (the code already needed it) and test on 3.10
  to 3.14 in CI
- Rebuild the container image on Python 3.14 and publish it to
  ``ghcr.io/thelosmos/mailrise``
- Add ``mailrise.match`` rules to choose a configuration by sender and subject
- Add ``mailrise.match.input`` and ``mailrise.match.login`` to route by input
  (SMTP or the Apprise API) and by the login or API token used; API tokens
  can be named (``http.auth.tokens`` as a mapping)
- Run flake8 and mypy in CI
- Add a configuration web interface (``mailrise --web``) and reload the
  configuration file when it changes
- Add an Apprise-API-compatible HTTP input (``http:``) and ``smtp.enabled``
- Web interface: Inputs page for SMTP and the Apprise API, API logins and
  tokens, and a guided form for every Apprise service
- Web interface: "Arrives through" and "Login is" conditions on recipients,
  named API tokens, and a tester that shows which recipient gets a message
- Web interface: light and dark mode, following the system setting by default,
  with a remembered Auto/Light/Dark switch
- Web interface: multiple users with admin, editor and viewer roles, OpenID
  Connect single sign-on and trusted proxy header sign-in, with groups mapped
  to roles; the single admin of earlier versions becomes the first admin

Version 1.4.0
=============

:Date: July 21, 2023

- FIX: Make it possible to run Mailrise on Windows
- Upgrade to Apprise v1.4.5
- Add custom routers for programmable notification routing
- Add custom authenticators for programmable authentication

Version 1.3.0
=============

:Date: December 26, 2022

- FIX: Docker image not responding to stop signal
- Upgrade to Apprise v1.2.0
- Upgrade to aiosmtpd v1.4.3, which fixes broken STARTTLS
- Add support for multipart messages produced by Blue Iris
- Add basic authentication
- Add config name wildcarding with fnmatch
- Add more logging messages (-v/-vv) to ease troubleshooting
- Add !env_var directive to read configuration data from environment variables

Version 1.2.1
=============

:Date: February 5, 2022

- Upgrade to Apprise v0.9.7, which, notably, now converts HTML markup to plain text for notifications

Version 1.2.0
=============

:Date: August 28, 2021

- Add the ability to use a full email address as a sender target
- Upgrade to Apprise v0.9.4

Version 1.1.0
=============

:Date: July 16, 2021

- Add customizable template strings for the notification title and body

Version 1.0.1
=============

:Date: June 30, 2021

- FIX: Custom icons not working

Version 1.0.0
=============

:Date: June 30, 2021

- The first public release!
- Based on Apprise v0.9.3