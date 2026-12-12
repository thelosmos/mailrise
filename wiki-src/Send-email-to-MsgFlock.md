# Send email to MsgFlock (the SMTP input)

The SMTP input is how devices deliver email to MsgFlock. It's on by default and listens on port 8025.

## Settings for your devices

| Device setting | Value |
|---|---|
| SMTP server / mail server / host | The IP or name of the machine running MsgFlock, e.g. `192.168.1.20` |
| Port | `8025` (or whatever you mapped it to, e.g. `25`) |
| Security / encryption / SSL / TLS | None, unless you set up TLS below |
| Authentication | Off, unless you added SMTP logins below |
| Sender / From | Anything that looks like an address, e.g. `nas@home.lan` |
| Recipient / To | A recipient, e.g. `alerts@msgflock.local` or `alerts.failure@msgflock.local` |

If the device has a **test** button, use it, then check the MsgFlock log (`docker compose logs msgflock`). A line such as `Accepted email: nas@home.lan ➤ alerts@msgflock.local …` means the email arrived.

> MsgFlock accepts emails even for addresses it doesn't know, so a device's test can say "success" while nothing is sent. The log then shows `Recipient is not configured: …`. See [Troubleshooting](Troubleshooting).

## Devices that only allow port 25 (or 465, 587)

Some devices don't let you change the port. Map that port on the host to MsgFlock's 8025 in your Compose file:

```yaml
    ports:
      - "25:8025"
```

Make sure nothing else on the host (such as Postfix) already uses that port. Port 465 normally means TLS on connect and 587 normally means STARTTLS; see TLS below if your device insists on encryption.

## Require a login

By default anyone who can reach port 8025 can send notifications. On a trusted home network that's usually fine. To require a user name and password:

1. In the web interface, go to **Logins** → **SMTP**, enter a user name and password and click **Add or change login**.
2. Restart MsgFlock (`docker compose restart msgflock`). Turning authentication on or off needs a restart; changing logins later doesn't.
3. On each device, turn on authentication and enter the login.

Give each device its own login: recipients can then route by login (**Login is** under a recipient's conditions, see [Filters and templates](Filters-and-templates)).

Without TLS, the password travels unencrypted across your network. MsgFlock supports the `PLAIN` and `LOGIN` methods, which nearly every device uses.

In YAML:

```yaml
smtp:
  auth:
    basic:
      camera: a-password-made-for-this
      nas: another-password
```

## Encryption (TLS)

Some devices refuse to send without encryption. MsgFlock supports three TLS modes, set under **Inputs** → **SMTP** → **TLS** (restart needed):

| Mode | Device setting usually called | Typical port |
|---|---|---|
| `off` | None | 25 or 8025 |
| `starttls` | STARTTLS, TLS (optional) | 587 |
| `starttlsrequire` | STARTTLS required | 587 |
| `onconnect` | SSL, SSL/TLS, implicit TLS | 465 |

You need a certificate and key file (PEM format, not password protected), mounted into the container, for example a `./certs` folder mounted at `/certs`:

```yaml
tls:
  mode: starttls
  certfile: /certs/fullchain.pem
  keyfile: /certs/privkey.pem
```

Notes:

- With STARTTLS, SMTP logins are only accepted after the device has switched to TLS.
- Most devices accept a self-signed certificate. You can make one with:
  ```bash
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
    -keyout privkey.pem -out fullchain.pem -subj "/CN=msgflock"
  sudo chown 999:999 privkey.pem fullchain.pem
  ```
- For a trusted Let's Encrypt certificate that renews itself, let a proxy such as Traefik handle TLS, see [HTTPS and reverse proxies](HTTPS-and-reverse-proxies#smtp-with-tls-through-traefik).

## Other SMTP settings

| Setting | Default | Meaning |
|---|---|---|
| Address (`listen.host`) | all interfaces | Which network address to listen on. |
| Port (`listen.port`) | `8025` | The port inside the container. Usually change the host side of the port mapping instead. |
| Advertised hostname (`smtp.hostname`) | the machine's name | The name MsgFlock gives in its greeting. Rarely matters. |
| SMTP on/off (`smtp.enabled`) | on | Turn it off if you only use the [Apprise API input](Apprise-API-input). |

All of these need a restart.

## Test from a computer

With `curl` (installed on most systems):

```bash
printf 'From: test@home.lan\nTo: alerts@msgflock.local\nSubject: Hello\n\nIt works!\n' > mail.txt
curl smtp://192.168.1.20:8025 --mail-from test@home.lan \
  --mail-rcpt alerts@msgflock.local --upload-file mail.txt
```

With a login, add `--user camera:password`. More ways in [Example: Linux servers and scripts](Example-Linux-servers-and-scripts).
