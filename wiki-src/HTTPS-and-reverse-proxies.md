# HTTPS and reverse proxies

MsgFlock has up to three ports, and each handles encryption differently:

| Port | What | Encryption out of the box |
|---|---|---|
| 8443 | Web interface | **HTTPS** with a self-signed certificate |
| 8025 | SMTP input | none (optional TLS, see [Send email to MsgFlock](Send-email-to-MsgFlock#encryption-tls)) |
| 8000 | Apprise API input | none (optional HTTPS certificate) |

## Why the browser warns about the web interface

On first start, MsgFlock creates its own certificate in the data folder so the login page is encrypted from day one. Browsers don't trust self-made certificates, so they warn once. The connection is still encrypted. You have three ways to get rid of the warning:

1. Accept it in your browser. Fine for a home network.
2. Give MsgFlock a real certificate (below).
3. Put a reverse proxy in front that gets a Let's Encrypt certificate automatically (below). This is the most common choice if you already run one.

## Option 2: use your own certificate

Mount the certificate files and point MsgFlock at them:

```yaml
services:
  msgflock:
    # ...
    environment:
      MSGFLOCK_WEB: "1"
      MSGFLOCK_WEB_CERTFILE: /certs/fullchain.pem
      MSGFLOCK_WEB_KEYFILE: /certs/privkey.pem
    volumes:
      - config:/config
      - data:/data
      - ./certs:/certs:ro
```

The files must be readable by uid 999. Restart MsgFlock after renewing them.

## Option 3: behind a reverse proxy

A reverse proxy (Caddy, Nginx Proxy Manager, Traefik, SWAG…) receives HTTPS on port 443 with a trusted certificate and forwards to MsgFlock. There are two ways to connect it:

- Proxy to `https://msgflock:8443` and tell the proxy not to verify MsgFlock's self-signed certificate. Nothing changes in MsgFlock.
- Turn MsgFlock's own TLS off and proxy to plain HTTP. Simpler for most proxies:

```yaml
    environment:
      MSGFLOCK_WEB: "1"
      MSGFLOCK_WEB_TLS: "off"
      MSGFLOCK_WEB_PORT: "8080"
      MSGFLOCK_WEB_FORWARDED_ALLOW_IPS: "*"
    ports:
      - "8025:8025"
      # don't publish 8080: only the proxy should reach it
```

What these do:

| Variable | Why |
|---|---|
| `MSGFLOCK_WEB_TLS: "off"` | The proxy does HTTPS, so MsgFlock serves plain HTTP. |
| `MSGFLOCK_WEB_PORT: "8080"` | Plain HTTP on a different port, to avoid confusion. |
| `MSGFLOCK_WEB_FORWARDED_ALLOW_IPS: "*"` | Trust the proxy's `X-Forwarded-*` headers, so MsgFlock knows the original request was HTTPS and sees real client IPs (used for the login lockout). Use the proxy's IP instead of `*` if you can. |

With TLS off, the web interface only works through the HTTPS proxy. Login cookies are marked Secure, so signing in over plain `http://server:8080` fails. And don't publish port 8080 to your network, or the admin pages would be reachable without encryption.

Put MsgFlock and the proxy on the same Docker network so the proxy can reach it by the name `msgflock`.

### Caddy

```
msgflock.example.com {
    reverse_proxy msgflock:8080
}
```

### Nginx Proxy Manager

Add a **Proxy Host**: domain `msgflock.example.com`, scheme `http`, forward hostname `msgflock`, port `8080`. On the **SSL** tab request a Let's Encrypt certificate and turn on **Force SSL**.

### Traefik (labels)

```yaml
    labels:
      traefik.enable: "true"
      traefik.http.routers.msgflock.rule: "Host(`msgflock.example.com`)"
      traefik.http.routers.msgflock.entrypoints: "websecure"
      traefik.http.routers.msgflock.tls.certresolver: "letsencrypt"
      traefik.http.services.msgflock.loadbalancer.server.port: "8080"
```

### Nginx

```nginx
server {
    listen 443 ssl;
    server_name msgflock.example.com;
    # ssl_certificate ...; ssl_certificate_key ...;

    location / {
        proxy_pass http://msgflock:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## Signing in through the proxy

If your proxy already signs people in (Authelia, Authentik, oauth2-proxy…), MsgFlock can use that instead of its own login, or offer a "Sign in with …" button through OpenID Connect. See [Users, roles and single sign-on](Users-roles-and-single-sign-on).

## The Apprise API behind a proxy

The API on port 8000 is plain HTTP and can be proxied the same way (for example `notify.example.com` → `msgflock:8000`). Clients then use `apprises://user:pass@notify.example.com/alerts`. Alternatively give it a certificate directly under **Inputs** → **Apprise API**.

## SMTP with TLS through Traefik

Let's Encrypt certificates are easiest to renew in a proxy. Traefik can terminate TLS for raw TCP, so MsgFlock can stay in plain mode while devices connect with TLS on port 465:

```yaml
services:
  msgflock:
    image: ghcr.io/thelosmos/msgflock:latest
    # ...
    labels:
      traefik.tcp.routers.msgflock.rule: "HostSNI(`*`)"
      traefik.tcp.routers.msgflock.tls: "true"
      traefik.tcp.routers.msgflock.tls.certresolver: "letsencrypt"
      traefik.tcp.routers.msgflock.tls.domains[0].main: "mail.example.com"
      traefik.tcp.routers.msgflock.entrypoints: "mailsecure"
      traefik.tcp.services.msgflock.loadbalancer.server.port: "8025"
```

and in `traefik.yml`:

```yaml
entryPoints:
  mailsecure:
    address: ":465"
```

Devices then connect to `mail.example.com`, port 465, with SSL/TLS (TLS on connect).

## Should I expose MsgFlock to the internet?

Generally, no. MsgFlock is built for your local network. If devices outside your network need to send, prefer a VPN (WireGuard, Tailscale). If you must expose a port, require [SMTP logins](Send-email-to-MsgFlock#require-a-login) and TLS, protect the API with a token, and never expose the web interface without a proxy and a strong password.
