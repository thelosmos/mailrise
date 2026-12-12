# Coming from Mailrise

MsgFlock started as a fork of [Mailrise](https://github.com/YoRyan/mailrise) by Ryan Young and was renamed MsgFlock in version 2.0. This page is for two kinds of readers:

- you run the original Mailrise (`yoryan/mailrise`), or
- you ran this project before 2.0, when it was still called Mailrise (`ghcr.io/thelosmos/mailrise`).

Either way the steps are the same. Your recipients, Apprise URLs, logins and templates stay as they are. Only the names below change, and the old names stop working, so go through the whole list.

## What gets renamed

| Before | Now |
|---|---|
| Image `yoryan/mailrise` or `ghcr.io/thelosmos/mailrise` | `ghcr.io/thelosmos/msgflock` |
| Config file `mailrise.conf` | `msgflock.conf` |
| `mailrise:` section inside a recipient | `msgflock:` |
| Environment variables `MAILRISE_...` (for example `MAILRISE_WEB`) | `MSGFLOCK_...` (`MSGFLOCK_WEB`) |
| Commands `mailrise`, `mailrise-web` | `msgflock`, `msgflock-web` |
| `import mailrise.router` in an `import_code` file | `import msgflock.router` |
| Compose service and container `mailrise` | `msgflock` (any name works) |

One thing doesn't need changing: devices that send to `name@mailrise.xyz` keep working. MsgFlock's own default is now `name@msgflock.local`, and both reach the same recipient.

If you miss something, MsgFlock tells you. A `mailrise:` section stops it from starting with a message that says to rename it, and every `MAILRISE_...` variable shows up in the log as `Ignoring MAILRISE_WEB: since the rename to MsgFlock it is called MSGFLOCK_WEB`.

## Docker Compose

1. Stop the old container: `docker compose down`.
2. Rename the config file inside your config folder:

   ```bash
   mv config/mailrise.conf config/msgflock.conf
   ```

   If you use a named volume instead of a folder, rename it inside the volume (run `docker volume ls` to see your volume's real name):

   ```bash
   docker run --rm -v mailrise_config:/config alpine mv /config/mailrise.conf /config/msgflock.conf
   ```

3. If any recipient has a `mailrise:` section, rename it to `msgflock:`:

   ```bash
   sed -i 's/^\(\s*\)mailrise:/\1msgflock:/' config/msgflock.conf
   ```

4. Update your Compose file. The changed lines are marked:

   ```yaml
   services:
     msgflock:                                     # was mailrise
       image: ghcr.io/thelosmos/msgflock:latest    # was .../mailrise
       restart: unless-stopped
       command: ["/config/msgflock.conf"]          # was mailrise.conf
       environment:
         MSGFLOCK_WEB: "1"                         # was MAILRISE_WEB
         MSGFLOCK_WEB_SMTP_HOST: "127.0.0.1"       # was MAILRISE_WEB_SMTP_HOST
       ports:
         - "8025:8025"
         - "8443:8443"
       volumes:
         - ./config:/config
         - ./data:/data
   ```

   Rename every `MAILRISE_` variable you set to `MSGFLOCK_`, including sign-in ones such as `MAILRISE_WEB_OIDC_CLIENT_SECRET`.

5. `docker compose up -d`, then check `docker compose logs msgflock` for "Ignoring MAILRISE_" lines.

The `/data` folder (web interface users, sign-in settings, certificate, backups) carries over unchanged. Everyone signs in once more, because the session cookie has a new name.

## Docker without the web interface

If you only mount a hand-written file, rename it and change the image and path:

```yaml
services:
  msgflock:
    image: ghcr.io/thelosmos/msgflock:latest       # was yoryan/mailrise
    volumes:
      - ./msgflock.conf:/etc/msgflock.conf:ro       # was mailrise.conf
    ports:
      - "8025:8025"
```

To also get the web interface, follow [Install with Docker Compose](Install-with-Docker-Compose) and put your file in the config folder as `msgflock.conf`. The first save from the forms rewrites the file without comments; use the **YAML** page if you want to keep them. Every save keeps a backup on the **Backups** page.

## pip

```bash
pip uninstall mailrise
pip install "msgflock[web] @ git+https://github.com/thelosmos/msgflock"
```

Then rename your config file, change `mailrise` to `msgflock` in your systemd unit's `ExecStart`, and rename any `MAILRISE_` variables in it. See [Install with pip](Install-with-pip).

## Also check

- Custom routers (`import_code`): change `mailrise.` imports to `msgflock.`. The router API itself is unchanged. If your router uses Apprise directly, check it against Apprise 2.x.
- Single sign-on: group names you chose yourself (such as `mailrise-admins`) keep working as long as the **Sign-in** page or the `MSGFLOCK_WEB_*_GROUPS` variables still name them.
- Python: 3.10 or newer.

## What's different from the original Mailrise

| | Original Mailrise | MsgFlock |
|---|---|---|
| Config file | edited by hand | by hand or with the web interface |
| Applying changes | restart the container | automatic reload |
| Inputs | SMTP | SMTP and, optionally, the Apprise API |
| Routing | by address | by address, sender, subject, input and login |
| Apprise | 1.4 era | 1.4 to 2.x (current) |
| Python | older versions | 3.10+ (tested 3.10 to 3.14) |
