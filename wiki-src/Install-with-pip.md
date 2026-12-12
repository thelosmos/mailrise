# Install with pip (without Docker)

Use this if you want to run MsgFlock directly on a Linux machine (or macOS/Windows for testing). You need Python 3.10 or newer and git.

> MsgFlock is not on PyPI yet, and `pip install mailrise` installs the original Mailrise, which has no web interface, Apprise API input or filters. Install MsgFlock from GitHub as shown below.

## Step 1: install

It's best to use a virtual environment so MsgFlock's packages don't mix with your system's:

```bash
sudo python3 -m venv /opt/msgflock
sudo /opt/msgflock/bin/pip install "msgflock[web] @ git+https://github.com/thelosmos/msgflock"
```

The `[web]` part adds the web interface and the Apprise API input. Leave it out if you need neither:

```bash
sudo /opt/msgflock/bin/pip install "msgflock @ git+https://github.com/thelosmos/msgflock"
```

Check that it worked:

```bash
/opt/msgflock/bin/msgflock --version
```

## Step 2: try it

```bash
mkdir -p ~/msgflock-test
MSGFLOCK_WEB_DATA=~/msgflock-test/data /opt/msgflock/bin/msgflock --web ~/msgflock-test/msgflock.conf
```

The log shows the setup token. Open `https://<this-machine>:8443` and continue with [First-run setup](First-run-setup). Press Ctrl+C to stop.

Without `--web`, write the config file yourself first (see [Configuration reference](Configuration-reference)) and run `msgflock /path/to/msgflock.conf`.

## Step 3: run it as a service (systemd)

Create a user and the folders:

```bash
sudo useradd --system --home /var/lib/msgflock --create-home msgflock
sudo mkdir -p /etc/msgflock
sudo chown msgflock:msgflock /etc/msgflock
```

Create `/etc/systemd/system/msgflock.service`:

```ini
[Unit]
Description=MsgFlock SMTP notification relay
After=network-online.target
Wants=network-online.target

[Service]
User=msgflock
Group=msgflock
Environment=MSGFLOCK_WEB_DATA=/var/lib/msgflock
Environment=MSGFLOCK_WEB_SMTP_HOST=127.0.0.1
ExecStart=/opt/msgflock/bin/msgflock --web /etc/msgflock/msgflock.conf
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Leave out `--web` and the two `Environment=` lines if you don't want the web interface. The config file's folder must be writable by the `msgflock` user when the web interface is on.

Start it and read the setup token:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now msgflock
journalctl -u msgflock -n 30
```

`systemctl reload msgflock` sends `SIGHUP`, which reloads the config file. MsgFlock also notices file changes on its own every 2 seconds.

## Updating

```bash
sudo /opt/msgflock/bin/pip install --upgrade "msgflock[web] @ git+https://github.com/thelosmos/msgflock"
sudo systemctl restart msgflock
```

## Command-line options

```
msgflock [--web] [--no-reload] [--reload-interval SECONDS] [-v | -vv] CONFIG
```

| Option | Meaning |
|---|---|
| `CONFIG` | Path to the config file. Use `-` to read it from standard input. |
| `--web` | Also serve the web interface (same as `MSGFLOCK_WEB=1`). |
| `--no-reload` | Don't reload the config file when it changes. |
| `--reload-interval` | Seconds between checks for changes (default 2). |
| `-v`, `-vv` | More detailed logs (info, debug). |
| `--version` | Print the version. |
