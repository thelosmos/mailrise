# Frequently asked questions

### Do I need an email account or a domain?
No. MsgFlock isn't connected to any real email system. Devices hand their emails straight to MsgFlock on your network. `msgflock.local` in the addresses is just a label that's never contacted.

### Does MsgFlock store my emails?
Not as mail. Each email is turned into notifications. When the web interface is on, MsgFlock also keeps a short message log for troubleshooting: sender, recipients, subject, which services worked, and the first 200 characters of the body. It keeps 7 days or 5,000 messages, whichever comes first, in `/data/activity.sqlite3`. You can stop it keeping bodies, shorten the time or clear the log on the **Messages** page, or turn the log off with `MSGFLOCK_WEB_MESSAGE_LOG=off`. Service passwords and tokens are never written to it. The container log also keeps a one-line summary of each email.

### Can MsgFlock forward to a normal email address?
Yes, by adding an email service (`mailto://` or `mailtos://`) as one of a recipient's URLs. You need an SMTP account (Gmail, Fastmail…) for that service. MsgFlock does not deliver email itself.

### Which notification services are supported?
Everything [Apprise](https://github.com/caronc/apprise/wiki) supports, more than 100 services: ntfy, Discord, Telegram, Pushover, Slack, Microsoft Teams, Matrix, Gotify, Signal, WhatsApp, Home Assistant, email, SMS providers, webhooks and many more. The **Add a service…** list in the web interface shows exactly what your installation supports.

### Do I have to use the web interface?
No. It's off unless you set `MSGFLOCK_WEB=1`. You can keep writing `msgflock.conf` by hand; it's reloaded automatically when you save it.

### Can I use the web interface and still edit the file by hand?
Yes. Hand edits are picked up within 2 seconds and show up in the web interface. Note that saving from the forms (not the YAML page) removes comments from the file.

### Can several people have their own login?
Yes. Admins add users on the **Users** page, each as an admin, editor or viewer. People can also sign in through Authentik, Authelia, Keycloak or another single sign-on provider. See [Users, roles and single sign-on](Users-roles-and-single-sign-on).

### How secure is it?
- The web interface uses HTTPS, Argon2-hashed passwords, signed cookies, CSRF protection, a lockout after five failed sign-ins, and roles so not everyone sees passwords and tokens. Single sign-on is optional.
- SMTP and API logins are stored in the config file as written. Use passwords made only for MsgFlock, or `!env_var`.
- By default anyone on your network can send through the SMTP input. Add [SMTP logins](Send-email-to-MsgFlock#require-a-login) if that matters to you.
- Keep MsgFlock on your local network. See [Should I expose MsgFlock to the internet?](HTTPS-and-reverse-proxies#should-i-expose-msgflock-to-the-internet)

### Does it work on a Raspberry Pi?
Yes, on a 64-bit OS (Raspberry Pi 3, 4, 5 or Zero 2 W with 64-bit Raspberry Pi OS). The image is built for `arm64`. 32-bit systems aren't supported by the image; use [pip](Install-with-pip) there.

### Does it work on Windows or macOS?
In Docker Desktop, yes, with the normal instructions. With pip, MsgFlock runs on Windows and macOS too, which is handy for testing.

### What ports does it use?
8025 (SMTP), 8443 (web interface, HTTPS) and 8000 (Apprise API, only when turned on). You can map any of them to other host ports.

### Why does my device need port 25, 465 or 587?
Those are the standard email ports. Map the one your device needs to MsgFlock's port, for example `"25:8025"`. For 465 and 587 the device usually expects encryption; see [TLS](Send-email-to-MsgFlock#encryption-tls).

### How do I make some notifications urgent or colored?
Send to `name.failure@msgflock.local` (or `.warning`, `.success`). Over the API, set `"type": "failure"`. Services that support it change the color, icon or priority.

### Can one email go to several services?
Yes. Add several URLs to the recipient; each notification goes to all of them. You can also send one email to several recipient addresses.

### Can I send different devices' emails to different places without giving each its own address?
Yes, with [filters](Filters-and-templates) on the sender, the subject, the input (email or Apprise API) or the login or API token used.

### Why do I sometimes get a notification twice?
When one of a recipient's services fails, MsgFlock tells the sending device to retry, so the services that worked receive it again. That way nothing is lost. See [Troubleshooting](Troubleshooting#i-get-the-same-notification-twice).

### How do I back up my settings?
Back up the `/config` folder (or volume); `msgflock.conf` holds everything. The `/data` folder holds the admin login and the web interface's own backups. **Download YAML** on the Overview page saves a copy too.

### Where's the Docker Hub image?
MsgFlock publishes to the GitHub Container Registry: `ghcr.io/thelosmos/msgflock`. Use that.

### How is MsgFlock related to Mailrise?
MsgFlock started as a fork of [Mailrise](https://github.com/YoRyan/mailrise) by Ryan Young and was renamed in version 2.0. It adds a web interface, automatic reload, an Apprise API input, routing conditions, Apprise 2.x and current Python. See [Coming from Mailrise](Coming-from-Mailrise) to move a setup over.

### Is MsgFlock on PyPI?
Not yet. PyPI's `mailrise` is the original project, without MsgFlock's features. To install MsgFlock with pip, see [Install with pip](Install-with-pip).

### I used to send to `@mailrise.xyz`. Do I have to change my devices?
No. Mail to `name@mailrise.xyz` still reaches the recipient `name`. New devices can use `name@msgflock.local`.

### How do I update?
Docker Compose: `docker compose pull && docker compose up -d`. Your settings are kept in the volumes.

### Something's wrong, where do I start?
The log: `docker compose logs msgflock`. Then [Troubleshooting](Troubleshooting).
