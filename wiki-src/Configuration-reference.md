# Configuration reference

Everything MsgFlock does is set in one YAML file, usually `/config/msgflock.conf` in Docker. The web interface writes it for you; this page is for checking a setting or editing by hand. The web interface's own settings are environment variables, listed further down.

New to YAML? Indentation matters (use spaces, not tabs), `key: value` makes a setting, and `- item` makes a list. Text with `*`, `[`, `:` or `#` must be in quotes.

## A complete example

```yaml
configs:                      # the recipients
  alerts:                     # alerts@msgflock.local
    urls:
      - ntfys://home-alerts-7f3k9q
      - discord://WEBHOOK_ID/WEBHOOK_TOKEN
    msgflock:
      title_template: "$subject ($from)"
      body_template: "$body"
      body_format: text       # text, html or markdown

  cameras:
    urls:
      - pover://USER_KEY@APP_TOKEN
    msgflock:
      match:
        from: "*@frontdoor.lan"
        subject: ["*motion*", "*person*"]
        input: smtp           # smtp, api, or both as a list
        login: camera         # an SMTP/API login or token name

  "cameras*":
    urls:
      - !env_var CAMERA_URL

  "*@*":                      # catch-all, last
    urls:
      - tgram://BOT_TOKEN/CHAT_ID

listen:                       # SMTP listener
  host: ""                    # all interfaces
  port: 8025

tls:                          # SMTP encryption
  mode: off                   # off, onconnect, starttls, starttlsrequire
  # certfile: /certs/fullchain.pem
  # keyfile: /certs/privkey.pem

smtp:
  enabled: true
  # hostname: msgflock.home.lan
  auth:
    basic:
      camera: a-password-made-for-this

http:                         # Apprise API input
  enabled: true
  listen:
    port: 8000
  auth:
    basic:
      homeassistant: another-password
    tokens:
      homeassistant: 3c1f0e9a8b7d...   # name: token

# import_code: /config/custom.py
```

## Recipients: `configs`

| Key | Type | Meaning |
|---|---|---|
| `configs.<name>` | mapping | A recipient. `<name>` is a name (`alerts` → `alerts@msgflock.local`), a full address (`alerts@home.lan`), or an [fnmatch](https://docs.python.org/3/library/fnmatch.html) pattern in quotes (`"cameras*"`, `"*@*"`). No dots in the name part. A bare pattern keeps the default domain, so `"*"` means `*@msgflock.local`. Checked in file order; the first match wins. |
| `configs.<name>.urls` | list | Apprise URLs to notify. Everything under `<name>` except `msgflock` is an [Apprise YAML config](https://github.com/caronc/apprise/wiki/config_yaml), so its other keys (such as per-URL `tag`) work too. |
| `configs.<name>.msgflock.title_template` | text | Notification title. Default `$subject ($from)`. See [templates](Filters-and-templates#templates-what-the-notification-says). |
| `configs.<name>.msgflock.body_template` | text | Notification body. Default `$body`. |
| `configs.<name>.msgflock.body_format` | `text`, `html` or `markdown` | Format of the body. Default: taken from the email. Set it if you change `body_template`. |
| `configs.<name>.msgflock.match.from` | text or list | Only handle emails whose sender address matches one of these patterns (case ignored, display name dropped). Otherwise MsgFlock tries the next recipient whose address fits. |
| `configs.<name>.msgflock.match.subject` | text or list | Like `match.from`, for the subject. |
| `configs.<name>.msgflock.match.input` | text or list | Only handle messages that arrive through these inputs: `smtp` (email) or `api` (the Apprise API). |
| `configs.<name>.msgflock.match.login` | text or list | Only handle messages sent with one of these logins (patterns allowed): an `smtp.auth.basic` user, an `http.auth.basic` user, or an `http.auth.tokens` token name. Messages sent without a login never match. With several `match` conditions, a message must meet all of them. |

Template variables: `$subject`, `$from`, `$body`, `$to`, `$config`, `$type`. See [Filters and templates](Filters-and-templates).

## SMTP input: `listen`, `tls`, `smtp`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `listen.host` | text | all interfaces | Address to listen on. |
| `listen.port` | number | `8025` | Port to listen on. |
| `tls.mode` | text | `off` | `off`, `onconnect` (TLS from the start, usually port 465), `starttls` (optional upgrade) or `starttlsrequire` (upgrade required). |
| `tls.certfile` | path | | Certificate chain, PEM, unencrypted. Required when TLS is on. |
| `tls.keyfile` | path | | Private key, PEM, unencrypted. Required when TLS is on. |
| `smtp.enabled` | true/false | `true` | Turn the SMTP input off (only allowed if the Apprise API input is on). |
| `smtp.hostname` | text | system name | Hostname given in the SMTP greeting. |
| `smtp.auth.basic` | mapping | | `user: password` pairs. With at least one, logins are required. With `starttls`, logins are only accepted after STARTTLS. |

## Apprise API input: `http`

The input is on when an `http:` section exists (unless `enabled: false`).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `http.enabled` | true/false | `true` | Turn the API off but keep its settings. |
| `http.listen.host` | text | all interfaces | Address to listen on. |
| `http.listen.port` | number | `8000` | Port to listen on. |
| `http.tls.certfile` | path | | With `keyfile`, serve HTTPS. |
| `http.tls.keyfile` | path | | Private key for `certfile`. |
| `http.auth.basic` | mapping | | `user: password` pairs for HTTP basic auth. |
| `http.auth.tokens` | mapping or list | | Tokens accepted as `Authorization: Bearer <token>`, written as `name: token`. The name is what `match.login` and the log use. A plain list also works; its tokens are named `token1`, `token2` and so on. With no logins and no tokens, the API is open. |

See [Apprise API input](Apprise-API-input) for the request format.

## Advanced: `import_code`

| Key | Type | Meaning |
|---|---|---|
| `import_code` | path | A Python file defining a module-level `router` (replaces the `configs` routing) and/or `authenticator` (replaces `smtp.auth`). See the [sample file](https://github.com/thelosmos/msgflock/blob/main/tests/noop_pluggable.py) and the [router API](https://github.com/thelosmos/msgflock/blob/main/src/msgflock/router.py). |

## Values from environment variables

Anywhere in the file, `!env_var NAME` is replaced by the environment variable `NAME`, and `!env_var NAME default` falls back to `default`:

```yaml
configs:
  alerts:
    urls:
      - !env_var ALERTS_URL
smtp:
  auth:
    basic:
      camera: !env_var CAMERA_PASSWORD
```

Pass the variables to the container under `environment:`. If a variable is missing and has no default, the configuration is rejected.

## What needs a restart

MsgFlock checks its config file every 2 seconds and reloads it when it changes (also on `SIGHUP`). If the new file is invalid, it logs the error and keeps the previous configuration.

Applied without a restart: recipients, URLs, filters (conditions), templates, SMTP logins (while authentication stays on), Apprise API logins and tokens.

Need a restart: SMTP listen address and port, TLS mode and files, `smtp.hostname`, `import_code`, turning SMTP authentication on or off, and turning the SMTP or Apprise API input on or off or changing its address, port or certificate. The web interface tells you when a save needs one.

The very first valid configuration, saved when MsgFlock was started without one, starts the inputs straight away.

## Web interface: environment variables

Set these on the container (or the shell running `msgflock`).

| Variable | Default | Meaning |
|---|---|---|
| `MSGFLOCK_WEB` | off | `1` turns the web interface on (same as `--web`). |
| `MSGFLOCK_WEB_HOST` | `0.0.0.0` | Address to listen on. |
| `MSGFLOCK_WEB_PORT` | `8443` | Port to listen on. |
| `MSGFLOCK_WEB_TLS` | `auto` | `auto` serves HTTPS; `off` serves HTTP, for use behind a reverse proxy. |
| `MSGFLOCK_WEB_CERTFILE` | self-signed | Certificate chain file. |
| `MSGFLOCK_WEB_KEYFILE` | self-signed | Private key file. |
| `MSGFLOCK_WEB_DATA` | `/data` | Folder for users, sign-in settings, session key, certificate and backups. |
| `MSGFLOCK_WEB_ADMIN_USER` | `admin` | Admin user name created on first start. |
| `MSGFLOCK_WEB_ADMIN_PASSWORD` | none | With this set, the admin account is created on first start without a setup token. |
| `MSGFLOCK_WEB_ADMIN_RESET` | off | `1` resets the `MSGFLOCK_WEB_ADMIN_USER` account to an enabled admin with `MSGFLOCK_WEB_ADMIN_PASSWORD` at start. Remove it afterwards. |
| `MSGFLOCK_WEB_SESSION_HOURS` | `12` | How long a sign-in lasts. |
| `MSGFLOCK_WEB_FORWARDED_ALLOW_IPS` | `127.0.0.1` | Proxies whose `X-Forwarded-*` headers are trusted. `*` trusts all. |
| `MSGFLOCK_WEB_SMTP_HOST` | `msgflock` | Where "Send a test email" connects. Use `127.0.0.1` when MsgFlock and the web interface share a container (the usual case). |
| `MSGFLOCK_WEB_BACKUPS` | `20` | How many backups to keep. |
| `MSGFLOCK_WEB_MESSAGE_LOG` | on | `off` keeps no [message log](Web-interface-tour#messages) or recipient counters. |

Sign-in and single sign-on settings (`MSGFLOCK_WEB_LOCAL_LOGIN`, `MSGFLOCK_WEB_OIDC_*`, `MSGFLOCK_WEB_HEADER_*`, `MSGFLOCK_WEB_*_GROUPS`, `MSGFLOCK_WEB_DEFAULT_ROLE`) are listed on [Users, roles and single sign-on](Users-roles-and-single-sign-on#all-settings).

## Command line

```
msgflock [--web] [--no-reload] [--reload-interval SECONDS] [-v | -vv] CONFIG
```

| Option | Meaning |
|---|---|
| `CONFIG` | Path to the config file (`-` reads standard input). In Docker this is the container's command, e.g. `/config/msgflock.conf`; the image's default is `/config/msgflock.conf` (it falls back to a single file mounted at `/etc/msgflock.conf`). |
| `--web` | Serve the web interface. |
| `--no-reload` | Don't watch the config file. |
| `--reload-interval` | Seconds between checks (default 2). |
| `-v` / `-vv` | Info / debug logging. |
| `--version` | Print the version. |

## Files in the data folder

| File | What |
|---|---|
| `users.json` | Users, roles and Argon2 password hashes. (`admin.json.migrated` is the old single-admin file, if you upgraded.) |
| `auth.json` | Sign-in settings saved from the Sign-in page. |
| `session.key` | Signs login cookies. Delete it to sign everyone out. |
| `selfsigned.crt`, `selfsigned.key` | The self-signed certificate, if you didn't provide one. Delete both to make a new one. |
| `backups/` | Previous versions of the config file. |
