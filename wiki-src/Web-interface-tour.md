# Web interface tour

The web interface is at `https://<server>:8443` when `MSGFLOCK_WEB=1` is set. Every page is listed in the bar at the top.

Every page also has the **Auto / Light / Dark** theme switch at the top right (see [Light and dark mode](#light-and-dark-mode)).

MsgFlock checks every save before writing it: the new configuration goes through MsgFlock's own loader and through Apprise, and if anything is wrong you see why and nothing is saved. A typo can't take MsgFlock down that way. Saved changes apply straight away because MsgFlock watches its config file and reloads it. A few listener settings need a restart, and the page tells you when (see [what needs a restart](Configuration-reference#what-needs-a-restart)).

## Overview

![Overview](images/overview.png)

- Whether the configuration is valid.
- Your recipients, the inputs that are on, and facts about the config file (path, last change, number of backups, Apprise version).
- **Download YAML** saves a copy of the config file.
- **Send a test email through MsgFlock** sends a real email into the SMTP server, the way a device would. Use it to test the whole path.

## Recipients

![Recipients](images/recipients.png)

The list of addresses MsgFlock accepts, with any conditions shown under each address. Order matters: MsgFlock uses the first recipient whose address fits and whose conditions match, so put specific entries above wildcards. Use the ↑ and ↓ buttons to reorder.

The **Used** column counts how many messages each recipient took, when it last took one and how many had a failed service. Click the count to see those messages on the [Messages](#messages) page. Under the list, **Messages no recipient took** counts addresses that fit no recipient, addresses whose recipients' conditions all failed, and invalid addresses. Counters keep counting across restarts until an editor or admin clicks **Reset** (one counter) or **Reset all counters**. A counter belongs to the recipient's name, so renaming a recipient starts a new count.

![Recipient counters](images/recipient-counters.png)

Below that, **Which recipient gets a message?** is a tester: enter an address, how it arrives (SMTP or Apprise API), the login or token name, the sender and the subject, and click **Test**. It shows which recipient would take the message and why the others were skipped. Nothing is sent.

![Routing tester](images/route-tester.png)

Click a recipient to edit it:

![Editing a recipient](images/recipient.png)

| Section | What it does |
|---|---|
| **Address** | The name (`alerts` means `alerts@msgflock.local`), a full address on your own domain, or a wildcard pattern. No dots in the name part. |
| **Only for some messages** | Optional conditions: which input it arrives through, which login or API token sent it, the sender and the subject. See [Filters and templates](Filters-and-templates). |
| **Apprise URLs** | Where notifications go. **Add a service…** opens a guided form; **Edit** reopens a URL in that form; you can also paste a URL. **Tags** are optional labels that the [Apprise API](Apprise-API-input) can use to pick some URLs. |
| **Notification content** | Title and body templates and the body format. See [Filters and templates](Filters-and-templates). |
| **Extra Apprise settings (YAML)** | Any other Apprise YAML keys for this recipient. Most people never need this. |

**Send test notification** sends a notification to this recipient's URLs right away, without going through email.

### The guided service form

![Choosing a service](images/service-picker.png)

Search by name or URL prefix. The list comes from your installed Apprise, so every service it supports is there (more than 100). Each service has a **Setup guide** link to Apprise's page for it, which explains where to find tokens and IDs.

![Service form](images/service-form.png)

- Required fields have a **\***. Secret fields are hidden; click **Show** to see what you typed.
- **Options for this service** holds the service's optional settings.
- **General options** holds settings every service shares, such as retries and timeouts.
- The **Apprise URL** at the bottom is built by Apprise itself, and checked as you type.

Any field can hold `!env_var NAME` to read the value from an environment variable instead of storing it in the file.

## Messages

![Messages](images/messages.png)

A log of every email and Apprise API request MsgFlock received, newest first. Use it to find out why a notification didn't arrive.

- The boxes at the top count the last 24 hours: received, delivered, failed, and refused or with no recipient. Click one to see those messages.
- Each line shows the time (in your browser's time zone), the result, the input (SMTP or API) and the subject. Click a line to see the details:
  - who sent it, from which IP address and with which login or API token;
  - the reply the device got (for example `250 OK` or `450 failed to send notification`);
  - **Routing**: which recipient took each address, or why none did;
  - **Services**: one row per notification service with **Sent** or **Failed**, and for a failure the reason Apprise gave, such as a wrong token or a connection error.
- Filter by result (**Anything not delivered** is the quickest way to find problems), input, recipient, or text in the subject, sender, address or login.
- Turn on **Refresh every 5 seconds** and send from a device to watch its message arrive.

| Result | Meaning |
|---|---|
| **Delivered** | Every service of the recipient accepted the notification. |
| **Partly failed** | Some services worked and some failed. The device gets a temporary error and will retry (see [I get the same notification twice](Troubleshooting#i-get-the-same-notification-twice)). |
| **Failed** | Every service failed. |
| **No recipient** | No recipient took the address: it isn't configured, or the recipient's conditions didn't match. |
| **Rejected** | MsgFlock refused it, for example an API request without a valid token, or an email it couldn't read. |

**Log settings** (editors and admins) sets how long messages are kept (7 days and at most 5,000 messages by default) and whether the first 200 characters of each body are kept. **Clear the log** deletes all messages. Viewers see the log but not the message bodies. Service URLs are shortened to the service and host, so passwords and tokens never appear in the log.

The log is kept in `/data/activity.sqlite3`. Set `MSGFLOCK_WEB_MESSAGE_LOG=off` to turn it off.

## Inputs

![Inputs](images/inputs.png)

How notifications reach MsgFlock:

- **SMTP (email)**: on/off, the listening address and port, the advertised hostname, and TLS. See [Send email to MsgFlock](Send-email-to-MsgFlock).
- **Apprise API (HTTP)**: on/off, address, port, an optional HTTPS certificate, and a ready-made `curl` example for your server. See [Apprise API input](Apprise-API-input).
- **Advanced**: `import_code`, for custom Python routing. Most people leave this empty.

These settings are read when MsgFlock starts, so changing them needs a restart (`docker compose restart msgflock`).

## Logins

![Logins](images/logins.png)

- **SMTP**: user names and passwords devices must use to send email. With at least one login, MsgFlock requires authentication. Turning authentication on or off needs a restart; adding or changing logins does not.
- **Apprise API**: user names and passwords for HTTP basic auth, and named **bearer tokens** (enter a name such as `homeassistant` and click **Generate a token**). The name is how recipients refer to the token under **Login is**, and how the log names it. With no logins and no tokens, the API is open to anyone who can reach port 8000.

Give each app its own login or token. Then you can route their messages separately and revoke one without touching the others.

These passwords are stored as written in the config file, so use passwords made only for this, or `!env_var NAME`.

## YAML

![YAML editor](images/yaml.png)

The whole config file in a text editor. **Check** validates it without saving. Saving here keeps your comments and formatting; saving from any other page rewrites the file without comments.

## Backups

![Backups](images/backups.png)

A copy of the previous file is kept every time the configuration is saved (the last 20, change with `MSGFLOCK_WEB_BACKUPS`). Click one to view it and **Restore** to go back to it.

## Light and dark mode

The **Auto / Light / Dark** switch at the top right of every page, including the sign-in page, sets the color theme. **Auto** (the default) follows your device's light or dark setting. Your choice is remembered in that browser with a cookie (`msgflock_theme`), so each browser or device can have its own.

![Dark mode](images/overview-dark.png)

## Users and Sign-in (admins only)

- **Users**: add people with a role (admin, editor or viewer), change roles, reset passwords, disable or delete accounts.
- **Sign-in**: turn password sign-in on or off, and set up single sign-on with OpenID Connect or trusted proxy headers, including which groups get which role. Settings made with environment variables are listed at the top and can't be changed here.

What each role can do, and step-by-step Authentik and Authelia setups, are on [Users, roles and single sign-on](Users-roles-and-single-sign-on). Editors don't see these two pages; viewers also don't see Logins, YAML and Backups.

## Your account

Click your user name in the top-right corner to change your password. Changing it signs out your other sessions. **Sign out** is next to it.

Forgot the admin password? See [Locked out?](Users-roles-and-single-sign-on#locked-out)
