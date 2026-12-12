# Recipients and notification services

A recipient is an email address MsgFlock accepts, plus the notification services (Apprise URLs) it sends to. This page explains addresses, notification types and Apprise URLs, with tips for popular services.

## Addresses

| You write | Devices send to | Notes |
|---|---|---|
| `alerts` | `alerts@msgflock.local` | A plain name gets the default domain `msgflock.local`. |
| `alerts@home.lan` | `alerts@home.lan` | Use your own domain if a device insists on a "real-looking" address. |
| `"cameras*"` | `cameras@msgflock.local`, `cameras-garage@msgflock.local`, … | Wildcards: `*` matches anything, `?` one character, `[abc]` one of a set. |
| `"*@home.lan"` | any name at `home.lan` | |
| `"*@*"` | anything at all | A catch-all. Put it last. |

Rules to remember:

- No dots in the name part. Dots are reserved for notification types (below). `my.alerts` is not allowed.
- A wildcard alone keeps the default domain. `"*"` means `*@msgflock.local`, not "everything". For everything, use `"*@*"`.
- The first match wins. MsgFlock checks recipients from top to bottom and uses the first one whose address fits (and whose [conditions](Filters-and-templates) match). Put specific addresses above wildcards. The tester at the bottom of the **Recipients** page shows which one a message would reach.
- Quote wildcards when writing YAML by hand: `"cameras*":`. The web interface does this for you.
- `msgflock.local` is only a label. MsgFlock never contacts it and no real mail is involved.
- Old addresses still work. Mail to `name@mailrise.xyz`, the default of the original Mailrise and of MsgFlock before 2.0, reaches the same recipient as `name@msgflock.local`.

An email can have several recipients (To, Cc). MsgFlock sends a notification for each one it knows.

## Notification types

Add `.info`, `.success`, `.warning` or `.failure` after the name:

```
backups.success@msgflock.local
backups.failure@msgflock.local
```

Both go to the `backups` recipient. Services that support types (Discord, Slack, Pushover priority, ntfy tags and others) show a different color or icon. Without a suffix the type is `info`. The type is also available to templates as `$type`.

## Apprise URLs

Each service is described by an Apprise URL, for example:

```
discord://WEBHOOK_ID/WEBHOOK_TOKEN
tgram://BOT_TOKEN/CHAT_ID
ntfys://my-topic
pover://USER_KEY@APP_TOKEN
```

You don't need to learn the formats: in the web interface, **Add a service…** gives you a form for every service and builds the URL. If you write YAML by hand, each service's format is on the [Apprise wiki](https://github.com/caronc/apprise/wiki) (every service in the form also has a **Setup guide** link).

A recipient can have several URLs; each notification goes to all of them. Keep secrets out of the file with `!env_var NAME`.

### Tips for popular services

| Service | What you need | Where to get it |
|---|---|---|
| ntfy | A topic name | Install the ntfy app and subscribe to a long, random topic. In the form, put it in **Targets** and leave **Hostname** empty for ntfy.sh, or fill it in for your own ntfy server. |
| Discord | Webhook ID and token | Channel → **Edit Channel** → **Integrations** → **Webhooks** → **New Webhook** → **Copy Webhook URL**. The URL is `https://discord.com/api/webhooks/ID/TOKEN`; paste it into the URL field and Apprise accepts it as is, or split it into the form's two fields. |
| Telegram | Bot token and chat ID | Create a bot with [@BotFather](https://t.me/BotFather) to get the token. Send your bot a message, then leave the chat ID empty: Apprise can detect it, or see the setup guide. |
| Pushover | User key and application token | Your user key is on the Pushover dashboard; create an application to get a token. |
| Gotify | Server address and app token | In Gotify, **Apps** → **Create application**. |
| Home Assistant | Server address and a long-lived access token | In Home Assistant, your profile → **Security** → **Long-lived access tokens**. This creates a persistent notification in HA; to reach the HA phone app, see [Example: Home Assistant](Example-Home-Assistant). |
| Email (`mailto://`) | An SMTP account | Forward to a real mailbox if you need to. |

Use **Send test notification** on the recipient page after adding a service.

## Attachments

Email attachments, such as camera snapshots, are passed to every URL of the recipient. Services that support attachments (the service list marks them, for example Discord, Telegram, ntfy, Pushover, Slack) include them; others send the text only.

## Writing it by hand

The same recipients in YAML:

```yaml
configs:
  alerts:
    urls:
      - ntfys://home-alerts-7f3k9q
      - discord://WEBHOOK_ID/WEBHOOK_TOKEN

  backups@home.lan:
    urls:
      - pover://USER_KEY@APP_TOKEN

  "*@*":
    urls:
      - !env_var CATCH_ALL_URL
```

The `-` before each URL matters: `urls` must be a list, even with one entry. Everything under a recipient other than `msgflock:` is passed to Apprise as an [Apprise YAML config](https://github.com/caronc/apprise/wiki/config_yaml), so Apprise features such as per-URL `tag` work. See the [Configuration reference](Configuration-reference).
