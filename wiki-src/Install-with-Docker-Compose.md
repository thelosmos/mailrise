# Install with Docker Compose

This is the recommended way to run MsgFlock. It takes about five minutes.

## What you need

- A computer that stays on: a home server, a NAS, a Raspberry Pi 4 or 5 (64-bit OS), or a small VM. The image runs on `amd64` and `arm64`.
- **Docker** with the **Compose** plugin. Check by running `docker compose version`. If that fails, install Docker by following [Docker's instructions](https://docs.docker.com/engine/install/) for your system.
- The server's IP address on your network, for example `192.168.1.20`. You will use it in the browser and on your devices.

## Step 1: create a folder

```bash
mkdir msgflock
cd msgflock
```

## Step 2: create `docker-compose.yml`

Create a file called `docker-compose.yml` in that folder with this content. (It's the same as the [one in the repository](https://github.com/thelosmos/msgflock/blob/main/docker-compose.yml), without the `build:` line.)

```yaml
services:
  msgflock:
    image: ghcr.io/thelosmos/msgflock:latest
    container_name: msgflock
    restart: unless-stopped
    command: ["/config/msgflock.conf"]
    environment:
      MSGFLOCK_WEB: "1"
      MSGFLOCK_WEB_SMTP_HOST: "127.0.0.1"
    ports:
      - "8025:8025"   # SMTP: devices send email here
      - "8443:8443"   # web interface (HTTPS)
      - "8000:8000"   # Apprise API input, if you turn it on
    volumes:
      - config:/config   # msgflock.conf
      - data:/data       # admin login, certificate, backups

volumes:
  config:
  data:
```

What each part means:

| Line | Why it's there |
|---|---|
| `image` | Downloads MsgFlock from the GitHub Container Registry. |
| `restart: unless-stopped` | Starts MsgFlock again after a reboot. |
| `command` | Tells MsgFlock where its config file is (inside the container). |
| `MSGFLOCK_WEB: "1"` | Turns on the web interface. |
| `MSGFLOCK_WEB_SMTP_HOST` | Lets the "Send a test email" button reach MsgFlock inside the same container. |
| `ports` | Makes the three ports reachable from your network. The number on the left is the port on your server; change it if it's already in use. |
| `volumes` | Keeps your settings when the container is updated or recreated. |

> **Tip:** if you'd rather see the files on disk, replace the two volumes with folders, for example `./config:/config` and `./data:/data`, Docker creates them if they're missing, and MsgFlock gives them to its user (uid 999) when it starts. Add `PUID` and `PGID` under `environment` to have them owned by your own account instead.

## Step 3: start it

```bash
docker compose up -d
```

Docker downloads the image and starts MsgFlock in the background.

## Step 4: find the setup token

```bash
docker compose logs msgflock
```

Look for a line like this:

```
WARNING:msgflock_web.app:No admin account yet. Open the web interface and use this setup token to create one: 3kP9x…
```

Copy the token (everything after `create one:`). You'll also see this, which is normal on a first start:

```
WARNING:msgflock.skeleton:No usable configuration at /config/msgflock.conf yet. The SMTP server will start once a valid configuration is saved from the web interface.
```

## Step 5: open the web interface

In your browser, go to `https://<server-ip>:8443`, for example `https://192.168.1.20:8443`. Note the **https**.

Your browser will warn that the connection is not private. That's expected: MsgFlock made its own certificate. Click **Advanced** and then **Proceed** (Chrome/Edge) or **Accept the Risk and Continue** (Firefox). To get rid of the warning for good, see [HTTPS and reverse proxies](HTTPS-and-reverse-proxies).

Now continue with [First-run setup](First-run-setup).

## Everyday commands

Run these in the `msgflock` folder.

| To… | Run |
|---|---|
| See the logs | `docker compose logs -f msgflock` (Ctrl+C to stop watching) |
| Restart | `docker compose restart msgflock` |
| Stop | `docker compose down` (your settings are kept) |
| Update to the latest version | `docker compose pull && docker compose up -d` |

## Optional settings

Add these under `environment:` if you need them. The full list is in the [Configuration reference](Configuration-reference#web-interface-environment-variables).

```yaml
      # Create the admin account without a setup token:
      MSGFLOCK_WEB_ADMIN_USER: admin
      MSGFLOCK_WEB_ADMIN_PASSWORD: a-long-password-here
      # Use your own certificate (mount it into the container too):
      MSGFLOCK_WEB_CERTFILE: /certs/fullchain.pem
      MSGFLOCK_WEB_KEYFILE: /certs/privkey.pem
```

If a device can only send email to port 25, map it to MsgFlock's port with `"25:8025"` under `ports:`. MsgFlock itself keeps listening on 8025 inside the container.
