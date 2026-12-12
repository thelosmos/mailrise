# What is MsgFlock?

## The problem

Lots of equipment can only tell you something is wrong by sending an email: security cameras, NAS boxes, UPS units, routers, printers, backup software, `cron` jobs on Linux servers. To make that work you normally need a real email account, and you have to type its password into every device. Then the alerts land in an inbox you rarely check, or in the spam folder.

## What MsgFlock does

MsgFlock pretends to be an email server on your network. Devices send their emails to it, and instead of storing them in a mailbox, MsgFlock immediately turns each one into a notification on the services you choose:

```
 camera ─┐                              ┌─► Discord
 NAS ────┼─ email ─►  MsgFlock  ─────── ┼─► Telegram / ntfy / Pushover
 server ─┘   (SMTP)   (your network)    └─► Home Assistant, Slack, Matrix, …
```

- The email subject becomes the notification title (by default `Subject (sender)`).
- The email body becomes the notification text.
- Attachments, such as camera snapshots, are passed along to services that support them.

Nothing is sent to a real mailbox, so there is no email account to create and no password to leak. Messages aren't kept as mail; the web interface only keeps a short [message log](Web-interface-tour#messages) for troubleshooting, which you can turn off.

## How MsgFlock knows where to send a notification

You create recipients. A recipient is an email address, plus the services it notifies. For example:

| Recipient address | Notifies |
|---|---|
| `alerts@msgflock.local` | your phone via ntfy |
| `cameras@msgflock.local` | a Discord channel |
| `family@msgflock.local` | Telegram and Pushover |

A device that should alert you about motion sends its email to `cameras@msgflock.local`, and the notification shows up in that Discord channel.

> `msgflock.local` is only a label. MsgFlock never contacts that domain, and the email never leaves your network on its way to MsgFlock. You can use your own domain if you like, see [Recipients and notification services](Recipients-and-notification-services).

You can also add `.success`, `.warning` or `.failure` to the name, for example `alerts.failure@msgflock.local`. Services that support it then show a different color or icon.

## Two ways in

- Email (SMTP), port 8025: for anything that can send email. This is the input Mailrise always had.
- Apprise API (HTTP), port 8000, off until you turn it on: for things that can talk to an [Apprise API](https://github.com/caronc/apprise-api) server, such as Home Assistant's Apprise integration, Apprise's own `apprise://` URLs, or a simple `curl` command. See [Apprise API input](Apprise-API-input).

Both reach the same recipients.

## The web interface

You don't have to write any configuration files. The web interface (on port 8443, over HTTPS) lets you add recipients, pick notification services from a searchable list with a form for each, send test notifications and restore old versions. Changes apply immediately, without restarting anything.

![Overview page](images/overview.png)

## What MsgFlock doesn't do

MsgFlock is not a mail server for reading or storing email, and it has no inbox. It doesn't deliver mail to normal email addresses unless you add an email service such as `mailto://` as a notification target. It isn't meant to be exposed to the internet either: run it on your home or office network.

Next: [Install with Docker Compose](Install-with-Docker-Compose).
