# Apprise API input (sending over HTTP)

Besides email, MsgFlock can accept notifications over HTTP, in the same format as an [Apprise API](https://github.com/caronc/apprise-api) server. Anything that can notify an Apprise API server can send to MsgFlock: Home Assistant's Apprise integration, other apps that take an Apprise URL, or a one-line `curl` in a script.

Requests go to the same recipients as email, so you set up services once and use them from both.

## Turn it on

1. In the web interface, open **Inputs** and switch **Apprise API (HTTP)** on. Keep port `8000` unless it's taken.
2. Click **Save**, then restart MsgFlock (`docker compose restart msgflock`).
3. Make sure port 8000 is published in your Compose file (`- "8000:8000"`; the example file already has it).
4. Open **Logins** → **Apprise API** and add a login or **Generate a token**. Without either, anyone who can reach port 8000 can send notifications.

Check it works: `curl http://<server>:8000/status` answers `OK`.

![Inputs page](images/inputs.png)

## Send a notification

### With curl

```bash
curl -X POST http://192.168.1.20:8000/notify/alerts \
  -u myuser:mypassword \
  -H 'Content-Type: application/json' \
  -d '{"title": "Backup", "body": "Finished without errors", "type": "success"}'
```

With a token instead of a login:

```bash
curl -X POST http://192.168.1.20:8000/notify/alerts \
  -H 'Authorization: Bearer YOUR_TOKEN' \
  -d 'title=Backup' -d 'body=Finished without errors'
```

### With an Apprise URL

In any app that accepts Apprise URLs:

```
apprise://myuser:mypassword@192.168.1.20:8000/alerts
```

Use `apprises://` if you gave the API an HTTPS certificate. The last part (`alerts`) is the recipient.

### From Home Assistant

See [Example: Home Assistant](Example-Home-Assistant).

## Request reference

`POST /notify/<recipient>`, or `POST /notify` with the recipient in an `X-Apprise-Config-ID` header. The body can be JSON (`Content-Type: application/json`) or a form (`application/x-www-form-urlencoded` or `multipart/form-data`).

| Field | Required | Meaning |
|---|---|---|
| `body` | yes (unless there are attachments) | The notification text. |
| `title` | no | The title. Treated like an email subject for templates and filters. |
| `type` | no | `info` (default), `success`, `warning` or `failure`. |
| `format` | no | `text` (default), `markdown` or `html`. |
| `tag` | no | Only notify the recipient's URLs that have this tag. |
| attachments | no | Multipart file fields, or in JSON `"attachments": [{"filename": "snap.jpg", "base64": "..."}]`. Up to 32 MB per request. |

`GET /status` answers `OK` and needs no login, for health checks.

Answers:

| Status | Meaning |
|---|---|
| `200` `{"success": true}` | Sent. |
| `400` | Something is missing or wrong in the request (the message says what). |
| `401` | Login or token missing or wrong. |
| `404` | No recipient matches. |
| `424` | MsgFlock accepted it, but a notification service failed. Check the log. |
| `503` | The API is not configured. |

## How a request is handled

Each request is treated exactly like an email to `<recipient>@msgflock.local`:

- the title is the subject,
- the sender is `apprise-api@msgflock.local` (useful in sender [filters](Filters-and-templates)),
- the type works like the `.failure` suffix on an email address,
- recipient templates apply.

Only recipients you configured can be reached. Unlike a real Apprise API server, MsgFlock doesn't accept Apprise URLs inside requests, so nobody can use it to send to arbitrary services.

## Logins and named tokens

Each API login has a user name, and each token has a name (for example `homeassistant`, `backup-script`). MsgFlock logs which login or token sent a request, and recipients can use it as a condition: tick only **Apprise API** under **Arrives through** and put the name under **Login is** to give one app's messages a destination of their own. See [Filters and templates](Filters-and-templates#example-one-address-different-services-per-sender-app).

## Tags

Give URLs a tag on the recipient page (the **Tags** column), then send with `"tag": "phone"` to notify only those URLs. Without a tag, every URL of the recipient is notified.

## HTTPS

The API serves plain HTTP unless you give it a certificate under **Inputs** (certificate and key file paths inside the container). Or put it behind a reverse proxy, see [HTTPS and reverse proxies](HTTPS-and-reverse-proxies). Over plain HTTP, logins and tokens cross your network unencrypted.

## YAML

```yaml
http:
  enabled: true
  listen:
    host: ""        # all interfaces
    port: 8000
  tls:              # optional
    certfile: /certs/fullchain.pem
    keyfile: /certs/privkey.pem
  auth:
    basic:
      homeassistant: a-long-random-password
    tokens:
      backup-script: 3c1f0e9a...   # name: token

# Optional: only use the HTTP input
smtp:
  enabled: false
```

Without Docker, the API needs the web extra: `pip install "msgflock[web] @ git+https://github.com/thelosmos/msgflock"`.
