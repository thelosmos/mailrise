# Troubleshooting

The quickest place to look is the **Messages** page of the web interface. It shows every message MsgFlock received, which recipient took it, and what each service answered, including the error when a service failed. **Anything not delivered** filters it to the problems. See [Messages](Web-interface-tour#messages).

The container **log** has the same information and more:

```bash
docker compose logs --tail 100 msgflock      # or: docker logs msgflock
```

For more detail, add `-v` (or `-vv` for debug) to the container's command, e.g. `command: ["-v", "/config/msgflock.conf"]`, and restart.

## Quick check: which part is failing?

Work through these in order. The first one that fails tells you where to look.

1. **Does the service work?** On the recipient page, click **Send test notification**. If nothing arrives, the Apprise URL or the service is the problem, see [No notification arrives](#no-notification-arrives).
2. **Does MsgFlock's email path work?** On the Overview page, **Send a test email through MsgFlock**. If (1) worked and this doesn't, see [The test email fails](#the-test-email-fails).
3. **Does the device reach MsgFlock?** Send from the device and look for `Accepted email:` in the log. If there's no such line, see [The device can't connect](#the-device-cant-connect).
4. **Is the address right?** If the log shows `Recipient is not configured`, see [Log messages](#log-messages).
5. **Do your conditions send it somewhere else?** Use **Which recipient gets a message?** at the bottom of the **Recipients** page. It shows which recipient takes a message and which condition made the others skip it.

## The web interface

**The page doesn't load.**
- Use `https://`, not `http://`, and port 8443: `https://192.168.1.20:8443`.
- Check `MSGFLOCK_WEB: "1"` is set and the log says `Web interface listening on https://0.0.0.0:8443`.
- Check port 8443 is published (`ports:`) and not used by something else (Synology DSM uses 5001/443, some NAS apps use 8443; map another host port such as `"9443:8443"`).

**The browser says "Your connection is not private".** Expected with the built-in self-signed certificate. Continue anyway, or see [HTTPS and reverse proxies](HTTPS-and-reverse-proxies).

**I can't find the setup token.** It's printed each time MsgFlock starts without any user: `docker compose logs msgflock | grep "setup token"`. If `MSGFLOCK_WEB_ADMIN_PASSWORD` was set on first start, there is no token: sign in with that account.

**I forgot the admin password, or single sign-on stopped working.** Another admin can reset it on the **Users** page. Otherwise set `MSGFLOCK_WEB_ADMIN_RESET: "1"` and `MSGFLOCK_WEB_ADMIN_PASSWORD` and restart, then remove the reset variable. See [Locked out?](Users-roles-and-single-sign-on#locked-out).

**A page is missing, or I get "not allowed".** Your role doesn't include it: editors don't see Users and Sign-in, viewers only see the overview, recipients and inputs. Ask an admin. Single sign-on problems are covered in [Troubleshooting sign-in](Users-roles-and-single-sign-on#troubleshooting-sign-in).

**"Too many failed logins. Try again in … s."** After five failed sign-ins from one address, it's locked for five minutes. Wait and try again.

**Sign-in does nothing behind a reverse proxy.** With `MSGFLOCK_WEB_TLS: "off"`, you must use the proxy's `https://` address, and set `MSGFLOCK_WEB_FORWARDED_ALLOW_IPS`. See [HTTPS and reverse proxies](HTTPS-and-reverse-proxies#option-3-behind-a-reverse-proxy).

**"Permission denied" when saving, or MsgFlock can't write `/data` (`setup-token.tmp`, `activity.sqlite3`).** Images from 12 December 2026 on fix the folder ownership themselves when the container starts as root (the default), so pull the latest image first. If you start the container with a `user:` / `--user` setting, it can't change ownership: make the mounted folders writable by that user, for example `sudo chown -R 999:999 ./config ./data`.

**My change didn't take effect.** Some settings need a restart; the page says so after saving. See [what needs a restart](Configuration-reference#what-needs-a-restart).

**The comments in my config file disappeared.** Saving from the forms rewrites the file without comments. Restore the old version from **Backups** if needed, and use the **YAML** page for edits when you want to keep comments.

## The device can't connect

- Use the **server's LAN IP**, not `localhost` or `127.0.0.1` (those mean the device itself).
- Port **8025**, unless you mapped another host port. Many devices default to 25; change it or map `"25:8025"`.
- Security/SSL/TLS **off**, unless you set up TLS. A device trying TLS against a plain server (or the reverse) fails with a vague "connection" or "handshake" error.
- Is the port published? `docker compose ps` should show `0.0.0.0:8025->8025/tcp`.
- A firewall on the server can block it. Test from another computer:
  ```bash
  curl -v telnet://192.168.1.20:8025
  ```
  You should see `220 ... MsgFlock`. Press Ctrl+C to quit.
- Some devices fail if authentication is on in their settings but MsgFlock has no logins, or the reverse. Match them.

## The device says the test worked, but nothing arrives

MsgFlock accepts emails to addresses it doesn't know, so devices report success either way. On the **Messages** page such a message shows **No recipient**, and its **Routing** section says why. In the log:

- `Recipient is not configured: x@msgflock.local`: the address doesn't match any recipient. Check spelling and the domain (`@msgflock.local` unless you configured another). A dot in the name part is only allowed for a type suffix such as `.failure`; `my.alerts@…` looks for a recipient called `my.alerts`, which can't exist.
- `No configuration for x@msgflock.local matches this message (input …, login …, sender, subject)`: the recipient exists but its [conditions](Filters-and-templates) didn't match, and there's no fallback recipient. Try the message in the routing tester on the **Recipients** page. Remember that a login condition never matches a message sent without a login.
- `Notification failed`: see the next section.

## No notification arrives

When MsgFlock accepted the email but the service didn't deliver:

- Open the message on the **Messages** page: the **Services** table shows which service failed and Apprise's reason. The log has the same error in the lines just after `Accepted email:` (wrong token, unknown chat, HTTP 401/404…).
- Click **Send test notification** on the recipient page. If that fails too, edit the URL with the guided form and check every field against the service's **Setup guide**.
- The container needs internet access to reach cloud services, and DNS that works inside Docker.
- Services limit how often you can send (Discord, Telegram, Pushover). Bursts from cameras can be dropped.
- For ntfy on the public server, check you subscribed to exactly the same topic name.

## I get the same notification twice

If one of a recipient's services fails, MsgFlock answers the sending device with a temporary error (450) so the device tries again later. When it retries, the services that already worked get the message again. Fix or remove the failing service (the log names it) and the duplicates stop.

## The test email fails

"Send a test email through MsgFlock" connects to `MSGFLOCK_WEB_SMTP_HOST`. In the usual one-container setup this must be `127.0.0.1` (the example Compose file sets it). Also check the SMTP input is on and has started (`SMTP server listening on 0.0.0.0:8025` in the log). If you require SMTP logins, the test email can't sign in; test from a device or with `curl --user` instead.

## MsgFlock doesn't start

Read the last lines of the log. Common causes:

| Log says | Fix |
|---|---|
| `Cannot read configuration file /etc/msgflock.conf` | The config path is wrong or not mounted. Put `msgflock.conf` in a folder mounted at `/config`. Images built before 2026-12-12 also need the command `/config/msgflock.conf`; without it they read `/etc/msgflock.conf`. |
| `No usable configuration at … yet` | Normal on first start with the web interface: add a recipient. Without the web interface, write a valid file. |
| `YAML root node is not a mapping` / a YAML parser error | Indentation or quoting problem in the file. Check the line it mentions; use spaces, not tabs; quote patterns like `"*@*"`. |
| `No Apprise targets are configured` | `configs` is empty. Add at least one recipient. |
| `YAML config node 'x' is not a mapping` | A recipient is missing its `urls:` block or is indented wrongly. |
| `Invalid Apprise notification format` | `body_format` must be `text`, `html` or `markdown`. |
| `TLS enabled, but certificate and key files not specified` | Set `tls.certfile` and `tls.keyfile`, or `tls.mode: off`. |
| `Environment variable X not defined and no default value provided` | Pass that variable to the container, or give a default: `!env_var X fallback`. |
| `Both the SMTP server and the HTTP API are turned off` | Turn at least one input on. |
| `The HTTP API needs extra packages` / `The web interface is not installed` | Without Docker, install with `[web]`: see [Install with pip](Install-with-pip). |
| `Could not start the SMTP server` / `address already in use` | Another program uses the port. Change the host side of the port mapping. |
| `Configuration reload failed; keeping the previous configuration` | A hand edit made the file invalid. MsgFlock keeps running on the old config; fix the file (the error is logged just above). |

## Log messages

| Message | Meaning |
|---|---|
| `Accepted email: from ➤ to …` | An email arrived. |
| `Accepted Apprise API request for x from IP` | An API request arrived. |
| `Recipient is not configured: …` | No recipient matches the address. |
| `No configuration for … matches this message (…)` | Conditions excluded the message and there's no fallback. |
| `Not a valid MsgFlock address: …` | The recipient isn't a usable email address (for example, no `@`). |
| `Failed to parse … message` | The email's structure couldn't be read; the device gets error 554. Please [open an issue](https://github.com/thelosmos/msgflock/issues) with the device model. |
| `Notification failed: …` | A service rejected the notification; the device gets error 450 and may retry. |
| `These settings changed but need a restart to take effect: …` | Restart MsgFlock to apply them. |

## Still stuck?

[Open an issue](https://github.com/thelosmos/msgflock/issues) with: how you installed MsgFlock, the relevant part of your config (**remove passwords and tokens**), the device you send from, and the log lines around the problem (run with `-v`).
