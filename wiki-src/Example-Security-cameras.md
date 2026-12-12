# Example: security cameras

Cameras and video recorders (NVRs) almost all support "email on motion", often with a snapshot attached. MsgFlock turns those emails into phone notifications with the picture.

## 1. Create a recipient for your cameras

In the web interface, **Recipients** → **Add a recipient**:

- **Address**: `cameras`
- **Apprise URLs**: a service that supports attachments, so snapshots come through. Good choices are ntfy, Telegram, Discord and Pushover. (The service list shows "attachments" for these.)
- **Title template** (optional): `$subject` (cameras often use odd sender names, so dropping `($from)` keeps it short).

Save, then click **Send test notification**.

## 2. Set up the camera

Every brand names things differently, but you're looking for **Email**, **SMTP** or **Notification → Email** in the camera's or NVR's settings. Fill in:

| Camera setting | Value |
|---|---|
| SMTP server | your MsgFlock server's IP, e.g. `192.168.1.20` |
| SMTP port | `8025` |
| SSL / TLS / Encryption | **Off / None** |
| Authentication / login | Off (see below if the camera requires one) |
| Sender address | something that identifies the camera, e.g. `frontdoor@cameras.lan` |
| Sender name | e.g. `Front Door` |
| Receiver / recipient 1 | `cameras@msgflock.local` |
| Attach image / snapshot | **On** |

Then enable email as an action for motion (or person/vehicle) events, often under **Event**, **Alarm** or **Linkage action**, and use the camera's **Test** button.

Where to look on common brands (menus vary by firmware):

- **Hikvision**: Configuration → Network → Advanced Settings → Email. Then Event → Motion Detection → Linkage Method → Send Email.
- **Dahua / Amcrest**: Setup → Network → SMTP (Email). Then Event → Video Detection → Send Email.
- **Reolink**: Settings → Network (or Notification) → Email → set up the mail server. Reolink apps may only offer known providers; choose a custom/other server if available.
- **Synology Surveillance Station**: Notification → Settings → Email. Choose a custom SMTP server.
- **Blue Iris**: Settings → Email → add a server, then add an Email alert action to each camera.

## 3. Cameras that insist on a password or SSL

Some cameras won't send unless you fill in a password, or only offer SSL.

- **Password required**: add an SMTP login under **Logins** → **SMTP**, restart MsgFlock, and enter the same login on the camera. See [Require a login](Send-email-to-MsgFlock#require-a-login).
- **SSL/TLS required**: set up TLS on the SMTP input, see [Encryption](Send-email-to-MsgFlock#encryption-tls). Most cameras accept a self-signed certificate. Use `onconnect` for "SSL" (often port 465) and `starttls` for "STARTTLS/TLS" (often port 587).
- **Fixed port 25**: map it with `"25:8025"`.

## 4. Route cameras differently (optional)

Send motion at the front door to your phone, and everything else to a quiet Discord channel, using [filters](Filters-and-templates):

| Order | Address | Filters | Service |
|---|---|---|---|
| 1 | `cameras` | sender `frontdoor@cameras.lan`, subject `*motion*` | ntfy (phone) |
| 2 | `cameras*` | none | Discord |

Every camera keeps sending to `cameras@msgflock.local`. If each camera signs in with its own [SMTP login](Send-email-to-MsgFlock#require-a-login), you can use **Login is** instead of the sender address. You can also give each camera its own address, such as `frontdoor@msgflock.local` and `garage@msgflock.local`, with one recipient each.

```yaml
configs:
  cameras:
    urls:
      - ntfys://home-cameras-7f3k9q
    msgflock:
      title_template: "$subject"
      match:
        from: "frontdoor@cameras.lan"
        subject: "*motion*"
  "cameras*":
    urls:
      - discord://WEBHOOK_ID/WEBHOOK_TOKEN
    msgflock:
      title_template: "$subject"
```

## Tips

- If cameras send many emails at once, some services rate-limit (Discord and Telegram especially). Reduce the camera's email interval, or use ntfy or Pushover for bursts.
- If the camera's subject is always the same, put the camera name in the title with `[$config] $subject` and separate addresses per camera.
- MsgFlock doesn't keep the snapshots; they're only passed to the services.
