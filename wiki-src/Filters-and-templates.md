# Filters and templates

Filters (conditions) decide which recipient handles a message. Templates decide what the notification says.

## Filters: route by sender, subject, input or login

Normally an address maps to one recipient. Filters let one address go different places depending on:

- who sent the email (sender address),
- what the subject says,
- how it arrived: by email (SMTP) or through the [Apprise API](Apprise-API-input),
- which login or API token was used to send it.

Typical uses: all cameras send to `cameras@msgflock.local`, but the front door camera's motion alerts go to your phone while everything else goes to a quiet Discord channel. Or Home Assistant and your NAS both send to `alerts@`, and you want Home Assistant's messages (sent with its own token) somewhere else.

In the web interface, open a recipient and fill in **Only for some messages**:

![Recipient conditions](images/recipient-conditions.png)

- **Arrives through**: untick **SMTP (email)** or **Apprise API** to accept messages from only one input. Both ticked (the default) means no condition.
- **Login is any of**: one per line. An [SMTP login](Send-email-to-MsgFlock#require-a-login), an Apprise API login, or an API **token name** (see [Apprise API input](Apprise-API-input#logins-and-named-tokens)). The page lists the names you have. Messages sent **without** a login never match a login condition.
- **Sender address is any of**: one pattern per line, for example `*@frontdoor.lan`.
- **Subject is any of**: one pattern per line, for example `*motion*`.

How matching works:

- `*` matches anything and `?` one character. `*motion*` means "contains motion".
- Case is ignored. `*Motion*` and `*motion*` are the same.
- The sender is matched on the bare address: `Front Door <cam@frontdoor.lan>` is checked as `cam@frontdoor.lan`.
- Logins can use patterns too, for example `cam-*`.
- A list matches if **any** line matches.
- When several conditions are set, a message must meet **all** of them.

### What happens when a message doesn't match

MsgFlock moves on to the next recipient in the list whose address also fits. If none is left, that message isn't forwarded (the log says `No configuration for … matches this message`, and an Apprise API request gets a 404).

Because every recipient's address must be unique, the fallback uses a wildcard. The pattern looks like this:

| Order | Address | Filters | Result |
|---|---|---|---|
| 1 | `cameras` | sender `*@frontdoor.lan`, subject `*motion*` | Front door motion → phone |
| 2 | `cameras*` | none | Every other email to cameras@ → Discord |

![A recipient with filters](images/recipient.png)

In YAML:

```yaml
configs:
  cameras:
    urls:
      - pover://USER_KEY@APP_TOKEN
    msgflock:
      match:
        from: "*@frontdoor.lan"
        subject:
          - "*motion*"
          - "*person*"

  "cameras*":
    urls:
      - discord://WEBHOOK_ID/WEBHOOK_TOKEN
```

Requests through the [Apprise API input](Apprise-API-input) are filtered the same way: the title counts as the subject, and the sender is always `apprise-api@msgflock.local`.

### Example: one address, different services per sender app

Home Assistant sends with the API token named `homeassistant`; everything else (cron jobs, the NAS) emails `alerts@`. Home Assistant's messages go to ntfy, the rest to Discord:

| Order | Address | Conditions | Service |
|---|---|---|---|
| 1 | `alerts` | arrives through Apprise API, login `homeassistant` | ntfy |
| 2 | `alerts*` | none | Discord |

```yaml
configs:
  alerts:
    urls:
      - ntfys://home-alerts-7f3k9q
    msgflock:
      match:
        input: api
        login: homeassistant
  "alerts*":
    urls:
      - discord://WEBHOOK_ID/WEBHOOK_TOKEN
http:
  auth:
    tokens:
      homeassistant: 9f2c6b1e0d8a...
```

### Check your rules with the tester

At the bottom of the **Recipients** page, **Which recipient gets a message?** tries a message against the saved configuration without sending anything. Fill in the address, the input, the login or token name, the sender and the subject, and click **Test**. It shows which recipient takes the message, and for each recipient it skipped, which condition didn't match.

![Routing tester](images/route-tester.png)

## Templates: what the notification says

Each recipient has three settings under **Notification content**:

| Setting | Default | Meaning |
|---|---|---|
| **Title template** | `$subject ($from)` | The notification title. |
| **Body template** | `$body` | The notification text. |
| **Body format** | Automatic | `text`, `html` or `markdown`. Automatic uses the email's own format (HTML emails stay HTML). |

### Variables

Write a variable with a `$`. Use `${name}` when letters follow directly, as in `${subject}!`.

| Variable | Contains | Example |
|---|---|---|
| `$subject` | The email subject | `Motion detected` |
| `$from` | The sender as written in the email | `Front Door <cam@frontdoor.lan>` |
| `$body` | The email body text | `Motion on channel 1 at 14:02` |
| `$to` | The recipient's full address | `cameras@msgflock.local` |
| `$config` | The name part of the address, or the full address if it isn't on `msgflock.local` | `cameras` |
| `$type` | The notification type | `info`, `success`, `warning` or `failure` |

Unknown variables are left as they are, and a literal dollar sign is written `$$`.

### Examples

The subject alone as the title, without the sender:

```
Title template:  $subject
```

Put everything in the title (handy for services that show only one line, like a smartwatch) and leave the body empty:

```
Title template:  Urgent: ${body}
Body template:   (empty)
Body format:     text
```

Label notifications by the device:

```
Title template:  [$config] $subject
```

If you change the body template away from `$body`, set **Body format** explicitly (usually `text`), since MsgFlock can no longer tell what format your text is in.

In YAML:

```yaml
configs:
  telegram_and_discord:
    urls:
      - tgram://BOT_TOKEN
      - discord://WEBHOOK_ID/WEBHOOK_TOKEN
    msgflock:
      title_template: "Urgent: ${body}"
      body_template: ""
      body_format: text
```

### HTML emails

Many devices send HTML email. MsgFlock passes HTML to Apprise as HTML, and Apprise converts it to plain text for services that can't show HTML.
