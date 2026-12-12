# Example: Linux servers and scripts

Linux servers send mail for `cron` job output, disk health (`smartd`), updates (`unattended-upgrades`), RAID (`mdadm`) and more. Point that mail at MsgFlock. For your own scripts, the [Apprise API input](Apprise-API-input) is often even simpler.

## Option 1: msmtp (send all system mail to MsgFlock)

`msmtp` is a tiny program that acts as `sendmail` and forwards everything to one SMTP server.

```bash
sudo apt install msmtp msmtp-mta      # Debian/Ubuntu; msmtp-mta provides "sendmail"
```

Create `/etc/msmtprc`:

```
defaults
logfile        /var/log/msmtp.log

account        msgflock
host           192.168.1.20
port           8025
auth           off
tls            off
from           %H@home.lan

account default : msgflock

# Send mail for local users (root, cron) to this recipient
aliases        /etc/aliases
```

and `/etc/aliases`:

```
root: server.failure@msgflock.local
default: server@msgflock.local
```

(`%H` becomes the machine's host name, so you can see which server sent it.)

Test:

```bash
printf 'Subject: Hello from %s\n\nmsmtp works.\n' "$(hostname)" | sendmail root
```

Now `cron` output, `smartd` and other tools that email root notify you. In crontab, `MAILTO=root` (the default) sends job output; set `MAILTO=""` on jobs that shouldn't.

If you created an [SMTP login](Send-email-to-MsgFlock#require-a-login), use `auth on`, `user …` and `password …` instead of `auth off`.

## Option 2: curl from a script (Apprise API)

With the [Apprise API input](Apprise-API-input) turned on, any script can notify with one command:

```bash
#!/bin/sh
if rsync -a /data /backup; then
  TYPE=success; MSG="Backup finished"
else
  TYPE=failure; MSG="Backup FAILED"
fi
curl -s -X POST http://192.168.1.20:8000/notify/backups \
  -H "Authorization: Bearer $MSGFLOCK_TOKEN" \
  -d "title=$(hostname) backup" -d "body=$MSG" -d "type=$TYPE"
```

Attach a file (a log, a picture):

```bash
curl -X POST http://192.168.1.20:8000/notify/backups \
  -H "Authorization: Bearer $MSGFLOCK_TOKEN" \
  -F title="Backup log" -F body="See attached" -F attach=@/var/log/backup.log
```

## Option 3: curl over SMTP (no extra software)

`curl` can also send email:

```bash
printf 'From: %s@home.lan\nTo: alerts@msgflock.local\nSubject: Disk almost full\n\n%s\n' \
  "$(hostname)" "$(df -h /)" > /tmp/mail.txt
curl -s smtp://192.168.1.20:8025 --mail-from "$(hostname)@home.lan" \
  --mail-rcpt alerts@msgflock.local --upload-file /tmp/mail.txt
```

## Option 4: Python

```python
import smtplib
from email.message import EmailMessage

msg = EmailMessage()
msg["From"] = "script@home.lan"
msg["To"] = "alerts@msgflock.local"
msg["Subject"] = "Job finished"
msg.set_content("All done.")

with smtplib.SMTP("192.168.1.20", 8025) as s:
    s.send_message(msg)
```

Or use the [Apprise](https://github.com/caronc/apprise) library itself with `apprise://user:pass@192.168.1.20:8000/alerts`.

## Monitoring tools

- **Uptime Kuma**: add a notification of type **SMTP (Email)** with host MsgFlock, port 8025, security **None**, and "To" `uptime.failure@msgflock.local`. Or choose the **Apprise** type with `apprise://user:pass@192.168.1.20:8000/uptime`.
- **Healthchecks, Grafana, Zabbix, Netdata, Watchtower** and others: use their email/SMTP settings with the values from [Send email to MsgFlock](Send-email-to-MsgFlock), or their Apprise support if they have it.

### Watchtower example

```yaml
  watchtower:
    image: containrrr/watchtower
    environment:
      WATCHTOWER_NOTIFICATIONS: email
      WATCHTOWER_NOTIFICATION_EMAIL_FROM: watchtower@home.lan
      WATCHTOWER_NOTIFICATION_EMAIL_TO: updates@msgflock.local
      WATCHTOWER_NOTIFICATION_EMAIL_SERVER: msgflock
      WATCHTOWER_NOTIFICATION_EMAIL_SERVER_PORT: 8025
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
```

(`msgflock` works as the server name when both containers are in the same Compose file.)
