# Example: NAS devices and servers

NAS systems report disk failures, high temperatures, finished backups and updates by email. Point them at MsgFlock and those reports become notifications.

First create a recipient, for example `nas`, with the services you want (see [First-run setup](First-run-setup)). If you like colored notifications, the NAS can't set the type itself, but you can create one address per kind of alert, e.g. `nas@msgflock.local` and `nas.failure@msgflock.local` both reach the `nas` recipient.

The settings are always the same:

| Setting | Value |
|---|---|
| Server | your MsgFlock server's IP, e.g. `192.168.1.20` |
| Port | `8025` |
| Security | None (or STARTTLS/SSL if you [enabled TLS](Send-email-to-MsgFlock#encryption-tls)) |
| Authentication | Off (or the [SMTP login](Send-email-to-MsgFlock#require-a-login) you created) |
| From | e.g. `nas@home.lan` |
| To | `nas@msgflock.local` |

> If MsgFlock runs **on the same NAS** in Docker, use the NAS's own LAN IP as the server, not `localhost`.

Menu names below are from recent versions and may differ on yours.

## Synology DSM

1. **Control Panel** → **Notification** → **Email**.
2. Tick **Enable email notifications**.
3. **Service provider**: **Custom SMTP server**.
4. **SMTP server**: MsgFlock's IP. **SMTP port**: `8025`. Leave **Requires a secure connection (SSL/TLS)** unticked.
5. Leave **Authentication** off (or enter your SMTP login).
6. Enter a **sender email** and add the **recipient** `nas@msgflock.local`.
7. Click **Send a test email**, then **Apply**.

Under **Notification** → **Rules** (or **Advanced**), choose which events send an email.

## TrueNAS SCALE

1. **System** → **General Settings** → **Email** → **Settings**.
2. **Send Mail Method**: **SMTP**.
3. **From Email**: e.g. `truenas@home.lan`. **Outgoing Mail Server**: MsgFlock's IP. **Mail Server Port**: `8025`. **Security**: **Plain (No Encryption)**. Leave **SMTP Authentication** off.
4. **Send Test Mail**. (TrueNAS sends the test to the admin user's email address, so set that user's email to `nas@msgflock.local` under **Credentials** → **Users** first.)
5. Under **System** → **Alert Settings**, add an **Email** alert service with `nas@msgflock.local`.

## Unraid

1. **Settings** → **Notification Settings** → **SMTP Settings**.
2. **Email address** (sender): e.g. `unraid@home.lan`. **Recipients**: `nas@msgflock.local`.
3. **Mail server**: MsgFlock's IP. **Mail server port**: `8025`. **Use SSL/TLS**: **No**. **Authentication method**: **None**.
4. Click **Test**.
5. In **Notification Settings**, tick **Email** for the notification types you want.

## Proxmox VE (8.1 and later)

1. **Datacenter** → **Notifications** → **Notification Targets** → **Add** → **SMTP**.
2. **Server**: MsgFlock's IP. **Encryption**: **Insecure** (no TLS). **Port**: `8025`. Untick **Authenticate**.
3. **From Address**: e.g. `pve@home.lan`. **Recipient(s)**: add `nas@msgflock.local` under **Additional Recipient(s)**.
4. Save, select the target and click **Test**.
5. Edit the **Notification Matchers** (e.g. `default-matcher`) to send to the new target.

Older Proxmox versions send mail through Postfix. Set `relayhost = [192.168.1.20]:8025` in `/etc/postfix/main.cf`, run `systemctl reload postfix`, and set root's email (Datacenter → Users → root) to `nas@msgflock.local`.

## UPS (NUT, APC PowerChute) and other appliances

Anything with an "SMTP server" field works the same way. For tools that call a script on events (NUT's `NOTIFYCMD`, `apcupsd`), the [Apprise API](Apprise-API-input) with `curl` is often easier than email; see [Example: Linux servers and scripts](Example-Linux-servers-and-scripts).
