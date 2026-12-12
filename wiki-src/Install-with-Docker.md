# Install with Docker

Use this page if you don't use Compose, or if you install containers through a NAS's app screen. If you can use Compose, [Install with Docker Compose](Install-with-Docker-Compose) is easier.

## The image

```
ghcr.io/thelosmos/msgflock:latest
```

- Works on `amd64` (most PCs and servers) and `arm64` (Raspberry Pi 4/5 with a 64-bit OS, Apple silicon, many NAS units).
- `latest` is the newest release. To pin a version use its number, such as `2.0.0` (or `2.0` / `2` to follow patch or minor updates). `main` is the newest unreleased code on the main branch, for testing only.
- Runs MsgFlock as a normal user, uid 999 and gid 999, not as root. The container starts as root only to hand the mounted folders to that user, so folders owned by root on the host work as they are. Set `PUID` / `PGID` to use another host account.

## One `docker run` command, with the web interface

```bash
docker run -d --name msgflock --restart unless-stopped \
  -e MSGFLOCK_WEB=1 -e MSGFLOCK_WEB_SMTP_HOST=127.0.0.1 \
  -p 8025:8025 -p 8443:8443 -p 8000:8000 \
  -v msgflock-config:/config -v msgflock-data:/data \
  ghcr.io/thelosmos/msgflock /config/msgflock.conf
```

Then read the setup token with `docker logs msgflock` and continue with [First-run setup](First-run-setup).

## Without the web interface

If you prefer to write the config file yourself, skip `MSGFLOCK_WEB` and port 8443:

```bash
mkdir -p /srv/msgflock
nano /srv/msgflock/msgflock.conf     # write your configuration, see below
docker run -d --name msgflock --restart unless-stopped \
  -p 8025:8025 \
  -v /srv/msgflock:/config \
  ghcr.io/thelosmos/msgflock /config/msgflock.conf
```

A minimal `msgflock.conf`:

```yaml
configs:
  alerts:
    urls:
      - ntfy://ntfy.sh/pick-a-long-random-topic-name
```

MsgFlock reloads the file when you save it, so you don't need to restart the container after an edit (except for a few settings, see [Configuration reference](Configuration-reference#what-needs-a-restart)).

## Ports and folders

| Container port | What | Needed? |
|---|---|---|
| 8025 | SMTP input (email) | Yes, unless you only use the Apprise API |
| 8443 | Web interface (HTTPS) | Only with `MSGFLOCK_WEB=1` |
| 8000 | Apprise API input | Only if you turn it on |

| Container path | What | Notes |
|---|---|---|
| `/config` | `msgflock.conf` | Mount a folder, not a single file, so saves from the web interface or an editor are picked up. Ownership is fixed automatically on start. |
| `/data` | Admin login, session key, self-signed certificate, backups | Only needed with the web interface. Ownership is fixed automatically on start. |

The last argument (`/config/msgflock.conf`) is the config file path. It is also the image's default, so you can leave it out. If `/config/msgflock.conf` doesn't exist, the image falls back to a single file mounted at `/etc/msgflock.conf` (older setups).

## Notes for NAS users

NAS systems hide Docker behind their own screens. The fields have different names, but you always need the same five things: the image, the three ports, the two folders, the environment variables `MSGFLOCK_WEB=1` and `MSGFLOCK_WEB_SMTP_HOST=127.0.0.1`, and the command (post arguments) `/config/msgflock.conf`.

### Unraid

- Add a container with repository `ghcr.io/thelosmos/msgflock`.
- Add two **Path** entries: container path `/config` → host path such as `/mnt/user/appdata/msgflock/config`, and `/data` → `/mnt/user/appdata/msgflock/data`.
- Add the ports 8025, 8443 and 8000, and the two variables.
- Under **Advanced view**, set **Post Arguments** to `/config/msgflock.conf`.
- Unraid can only pass through folders, not single files. Don't map anything onto `/etc`; that replaces the container's whole `/etc` and breaks Python.
- Folder ownership is fixed when the container starts. To match Unraid's usual `nobody:users` account, add the variables `PUID=99` and `PGID=100`.

### Synology (Container Manager)

- In **Registry**, add or search for `ghcr.io/thelosmos/msgflock`, or use **Project** and paste the Compose file from [Install with Docker Compose](Install-with-Docker-Compose). Project is the easiest route.
- Folders on your volumes are given to uid 999 when the container starts. Add `PUID` / `PGID` if you want them owned by your DSM account instead (`id` over SSH shows its numbers).
- DSM may already use port 8443 or 8000 for something else. If the container won't start because a port is taken, change the left-hand number, for example `"9443:8443"`, and use that port in your browser.

### TrueNAS SCALE

- Leave the container's user as root (the default). MsgFlock gives the host paths you mount for `/config` and `/data` to uid/gid 999 (or `PUID` / `PGID`) and then drops root itself.
- If you set the container's user to 999 yourself, make those host paths writable by 999 first, because a non-root container can't change their owner.

### Portainer

Use **Stacks → Add stack** and paste the Compose file from [Install with Docker Compose](Install-with-Docker-Compose).
