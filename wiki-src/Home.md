<img src="https://raw.githubusercontent.com/thelosmos/msgflock/main/docs/logo/msgflock-wordmark-light-bg.svg#gh-light-mode-only" alt="MsgFlock" width="300">
<img src="https://raw.githubusercontent.com/thelosmos/msgflock/main/docs/logo/msgflock-wordmark-dark-bg.svg#gh-dark-mode-only" alt="MsgFlock" width="300">

# MsgFlock documentation

MsgFlock is a self-hosted notification gateway. Your cameras, NAS, router, servers, scripts and Home Assistant send it an ordinary email (SMTP) or an Apprise API request over HTTP. MsgFlock picks a recipient by the address and, if you like, by the sender, subject, input or login, then delivers the message as a notification to Discord, Telegram, ntfy, Pushover, Slack, Matrix, Home Assistant or any other of the 100+ services [Apprise](https://github.com/caronc/apprise) supports. It runs in one container, with a web interface (users, roles and single sign-on, guided service forms, a routing tester, dark mode) so you don't have to edit YAML by hand.

This wiki covers [thelosmos/msgflock](https://github.com/thelosmos/msgflock). MsgFlock is built on [Mailrise](https://github.com/YoRyan/mailrise) by Ryan Young, which it started as a fork of. Coming from Mailrise? See [Coming from Mailrise](Coming-from-Mailrise) for the few renames.

## New here? Follow these pages in order

1. [What is MsgFlock?](What-is-MsgFlock) explains the idea in plain words, with no setup.
2. [Install with Docker Compose](Install-with-Docker-Compose) gets MsgFlock running in about five minutes. This is the recommended way.
3. [First-run setup](First-run-setup) creates your admin account and your first notification, and sends a test.
4. [Send email to MsgFlock](Send-email-to-MsgFlock) shows how to point your devices at it.

After that, pick what you need from the list below.

## All pages

**Getting started**
- [What is MsgFlock?](What-is-MsgFlock)
- [Install with Docker Compose](Install-with-Docker-Compose) (recommended)
- [Install with Docker](Install-with-Docker), including Unraid, Synology and TrueNAS
- [Install with pip](Install-with-pip) (no Docker)
- [First-run setup](First-run-setup)
- [Coming from Mailrise](Coming-from-Mailrise)

**Using MsgFlock**
- [Web interface tour](Web-interface-tour)
- [Recipients and notification services](Recipients-and-notification-services)
- [Filters and templates](Filters-and-templates)
- [Send email to MsgFlock](Send-email-to-MsgFlock) (the SMTP input)
- [Apprise API input](Apprise-API-input) (the HTTP input)
- [HTTPS and reverse proxies](HTTPS-and-reverse-proxies)
- [Users, roles and single sign-on](Users-roles-and-single-sign-on) (Authentik, Authelia and others)

**Examples**
- [Security cameras](Example-Security-cameras)
- [NAS devices](Example-NAS-devices) (Synology, TrueNAS, Unraid, Proxmox)
- [Home Assistant](Example-Home-Assistant)
- [Linux servers and scripts](Example-Linux-servers-and-scripts)

**Reference**
- [Configuration reference](Configuration-reference) (every YAML key, environment variable and command-line option)
- [Troubleshooting](Troubleshooting)
- [FAQ](FAQ)

## Words used in this wiki

| Word | Meaning |
|---|---|
| Recipient | An email address that MsgFlock knows, such as `alerts@msgflock.local`. Each recipient sends its notifications to one or more services. |
| Apprise URL | A one-line description of where a notification goes, such as `discord://webhook_id/webhook_token`. The web interface builds these for you. |
| SMTP | The protocol devices use to send email. MsgFlock's SMTP input listens on port **8025**. |
| Apprise API | An HTTP way of sending notifications. MsgFlock's Apprise API input listens on port **8000**. |
| Web interface | The admin pages, at `https://your-server:8443`. |
| Config file | `msgflock.conf`, a YAML file holding everything above. The web interface edits it for you. |
