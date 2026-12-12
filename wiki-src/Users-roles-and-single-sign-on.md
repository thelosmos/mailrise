# Users, roles and single sign-on

The web interface can have as many users as you like, each with a role. People can sign in with a password, or with your existing login system through **single sign-on**: OpenID Connect (Authentik, Authelia, Keycloak, Pocket ID, Zitadel, Google, Microsoft Entra…) or a reverse proxy that signs people in itself and passes their name in a header.

None of this is required. Out of the box there's one admin with a password, created during [First-run setup](First-run-setup).

## Roles

| Role | Can |
|---|---|
| **Admin** | Everything, including the **Users** and **Sign-in** pages. |
| **Editor** | Change recipients, inputs, logins and the YAML, restore backups and send tests. See message bodies in the message log, change its settings, clear it and reset recipient counters. |
| **Viewer** | Look only: the overview, recipients (with the routing tester and counters), the message log (without message bodies) and inputs. Apprise URLs show only their service (`discord://…`), and the Logins, YAML, Backups and download pages are hidden because they contain passwords and tokens. |

Viewer is a good fit for family members or colleagues who just want to see what's set up.

## Managing users (password accounts)

Admins open **Users** in the top bar.

![Users page](images/users.png)

- **Add a user**: enter a user name, pick a role, choose **Password** under "Signs in with", and set a password (at least 10 characters).
- **Change a role**: pick the role in the user's row and click **Set**. It applies at their next click.
- **Reset** a password, **Disable** (signs them out at once, keeps the account) or **Delete** a user.
- Everyone can change their own password by clicking their name in the top-right corner. That signs out their other sessions.

The last enabled admin can't be demoted, disabled or deleted, so you can't lock yourself out by accident.

> Upgrading from a version with a single admin? Nothing to do: the old account becomes the first admin in `/data/users.json` and its password keeps working (the old file stays as `admin.json.migrated`).

## Locked out?

Set these two environment variables and restart the container:

```yaml
    environment:
      MSGFLOCK_WEB_ADMIN_RESET: "1"
      MSGFLOCK_WEB_ADMIN_PASSWORD: a-new-long-password
      # MSGFLOCK_WEB_ADMIN_USER: admin   # which account; "admin" by default
```

That account becomes an enabled admin with that password, even if it was disabled, demoted or signs in through SSO. **Remove `MSGFLOCK_WEB_ADMIN_RESET` afterwards**, or the password is reset at every start.

If you turned off password sign-in and your single sign-on stopped working, also set `MSGFLOCK_WEB_LOCAL_LOGIN: "on"`.

## Where single sign-on is set up

Admins use the **Sign-in** page in the top bar. It has four sections: **Passwords** (password sign-in on or off), **OpenID Connect**, **Trusted proxy headers** and **Groups to roles**. Settings are saved in `/data/auth.json`.

![Sign-in settings](images/signin.png)

Every setting can also be set with an environment variable (listed [below](#all-settings)). A variable overrides the page, and the page shows a box "Set by environment variables" listing each one and its value. Secrets show only as "set". This is handy if you keep your setup in a Compose file.

Before you start, it helps to give MsgFlock's web interface a proper HTTPS address, for example `https://msgflock.example.com`, behind a reverse proxy. See [HTTPS and reverse proxies](HTTPS-and-reverse-proxies). Most providers refuse redirect URLs with self-signed certificates or bare IP addresses.

## Groups to roles

Single sign-on users get their role from their groups at your provider. On the Sign-in page, under **Groups to roles**, list group names for each role, separated by commas:

| Setting | Example | Variable |
|---|---|---|
| Admin groups | `msgflock-admins` | `MSGFLOCK_WEB_ADMIN_GROUPS` |
| Editor groups | `msgflock-editors, it` | `MSGFLOCK_WEB_EDITOR_GROUPS` |
| Viewer groups | `family` | `MSGFLOCK_WEB_VIEWER_GROUPS` |
| Default role | No access | `MSGFLOCK_WEB_DEFAULT_ROLE` (`admin`, `editor`, `viewer`) |

- Case doesn't matter. A user in several groups gets the highest role.
- The role is worked out again at every sign-in (and on every request with proxy headers), so changing someone's groups at the provider changes their role here.
- Users are created automatically at their first sign-in.
- In none of the groups? They get the default role, or a "no access" page if there is none.
- Provider doesn't send groups? An admin can add the user on the **Users** page ahead of time: choose **Single sign-on (OpenID Connect)** or **Proxy header** under "Signs in with", leave the password empty and pick a role. That role is kept whenever none of their groups match.
- For safety, a single sign-on user whose name matches an existing **password** account is refused, so a provider can't take over a local account.

## Option 1: OpenID Connect

This is the standard "Sign in with …" button. MsgFlock sends people to your provider and gets back who they are.

### General steps

1. Note the **redirect URL**. It's shown at the top of the OpenID Connect section on the Sign-in page: `https://<your msgflock address>/auth/oidc/callback`.
2. At your provider, create a **confidential web client** (also called an application or OAuth2 provider) with that redirect URL. Note the **client ID**, **client secret** and **issuer URL**.
3. On MsgFlock's **Sign-in** page, tick **Enable OpenID Connect single sign-on**, enter a **Name** for the button (e.g. `Authentik`), the issuer URL, client ID and secret, and the groups for each role. **Save**.
4. Click **Check the saved provider**. It fetches the provider's discovery document and tells you if anything is wrong.
5. Open a private browser window and try **Sign in with …**. Keep your admin session open in the other window until it works.
6. Optional: once SSO works, untick **Allow sign-in with a password** under **Passwords**.

MsgFlock uses the authorization code flow with PKCE, checks the ID token's signature, issuer, audience and expiry, and reads groups from the ID token or the userinfo endpoint. Signing out ends the MsgFlock session only, not your session at the provider.

### Example: Authentik

In Authentik's admin interface:

1. **Applications → Providers → Create → OAuth2/OpenID Provider**.
   - Name: `MsgFlock`
   - Authorization flow: the default explicit or implicit consent flow
   - Client type: **Confidential**
   - Redirect URIs: `https://msgflock.example.com/auth/oidc/callback` (strict)
   - Keep the default scopes (`openid`, `email`, `profile`). Authentik's `profile` scope already includes the user's groups.
   - Copy the **Client ID** and **Client Secret**.
2. **Applications → Applications → Create**: name `MsgFlock`, slug `msgflock`, provider `MsgFlock`.
3. **Directory → Groups**: create `msgflock-admins` (and others if you like) and add people.

In MsgFlock (on the Sign-in page, or in your Compose file):

```yaml
    environment:
      MSGFLOCK_WEB_OIDC: "on"
      MSGFLOCK_WEB_OIDC_NAME: Authentik
      MSGFLOCK_WEB_OIDC_ISSUER: https://auth.example.com/application/o/msgflock/
      MSGFLOCK_WEB_OIDC_CLIENT_ID: the-client-id
      MSGFLOCK_WEB_OIDC_CLIENT_SECRET: the-client-secret
      MSGFLOCK_WEB_OIDC_SCOPES: openid profile email
      MSGFLOCK_WEB_ADMIN_GROUPS: msgflock-admins
      MSGFLOCK_WEB_VIEWER_GROUPS: family
```

The issuer is `https://<authentik>/application/o/<application slug>/`, with the trailing slash.

### Example: Authelia

Add a client to Authelia's `configuration.yml`, under `identity_providers.oidc` (the rest of the OIDC provider settings, such as the signing key, must already be set up; see [Authelia's OpenID Connect docs](https://www.authelia.com/configuration/identity-providers/openid-connect/clients/)):

```yaml
identity_providers:
  oidc:
    clients:
      - client_id: 'msgflock'
        client_name: 'MsgFlock'
        # A hashed secret: generate one with
        #   authelia crypto hash generate pbkdf2 --random --random.length 64
        # Put the hash here and the plain secret in MsgFlock.
        client_secret: '$pbkdf2-sha512$310000$...'
        public: false
        authorization_policy: 'two_factor'
        require_pkce: true
        pkce_challenge_method: 'S256'
        redirect_uris:
          - 'https://msgflock.example.com/auth/oidc/callback'
        scopes: ['openid', 'profile', 'email', 'groups']
        response_types: ['code']
        grant_types: ['authorization_code']
        token_endpoint_auth_method: 'client_secret_basic'
```

Restart Authelia. Then in MsgFlock:

```yaml
    environment:
      MSGFLOCK_WEB_OIDC: "on"
      MSGFLOCK_WEB_OIDC_NAME: Authelia
      MSGFLOCK_WEB_OIDC_ISSUER: https://auth.example.com
      MSGFLOCK_WEB_OIDC_CLIENT_ID: msgflock
      MSGFLOCK_WEB_OIDC_CLIENT_SECRET: the-plain-secret
      MSGFLOCK_WEB_ADMIN_GROUPS: admins
```

Groups come from Authelia's users file or LDAP. Authelia may put them only in the userinfo response rather than the ID token; MsgFlock fetches userinfo when the groups claim is missing.

### Other providers

| Provider | Issuer | Notes |
|---|---|---|
| Keycloak | `https://kc.example.com/realms/<realm>` | Add a "groups" mapper to the client, or set the groups claim to `realm_access.roles` to use realm roles. |
| Pocket ID | `https://id.example.com` | Groups are in the `groups` claim. |
| Zitadel | `https://<instance>.zitadel.cloud` | Roles are in a project roles claim; set the groups claim to its name or map users on the Users page. |
| Google | `https://accounts.google.com` | No groups: set the username claim to `email` and add users on the Users page with a role. |
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant-id>/v2.0` | Enable the groups claim in the app registration; Entra sends group IDs, so list those IDs. |

## Option 2: trusted proxy headers

Some reverse proxies sign people in **before** the request reaches the app (Authelia or Authentik with forward auth, oauth2-proxy, Cloudflare Access, Tailscale). They then pass the user name and groups in HTTP headers. MsgFlock can trust those headers, so people are signed in without seeing MsgFlock's login page.

**This is only safe if nothing can reach MsgFlock's web port except through the proxy.** Anyone who can talk to the port directly could send the headers themselves. MsgFlock only believes the headers from the addresses you list as trusted proxies, and ignores them (with a warning in the log) from anywhere else, but you should still not publish the web port.

Settings (Sign-in page → **Trusted proxy headers**, tick **Trust user and group headers from a reverse proxy**; or variables):

| Setting | Default | Variable |
|---|---|---|
| On/off | off | `MSGFLOCK_WEB_HEADER_AUTH` |
| Trusted proxies | (required) | `MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES`: IPs or CIDR ranges, comma separated |
| User header | `Remote-User` | `MSGFLOCK_WEB_HEADER_USER` |
| Groups header | `Remote-Groups` | `MSGFLOCK_WEB_HEADER_GROUPS` (comma or pipe separated) |
| Email header | `Remote-Email` | `MSGFLOCK_WEB_HEADER_EMAIL` |
| Sign-out URL | none | `MSGFLOCK_WEB_HEADER_LOGOUT_URL`: where **Sign out** sends people so they leave the proxy session too |

The trusted proxy is the address the request comes **from**, as MsgFlock sees it: usually your reverse proxy's container. The Sign-in page shows "This request came from …" to help you. With Docker, give the shared network a fixed subnet and trust that:

```yaml
networks:
  proxy:
    ipam:
      config:
        - subnet: 172.30.0.0/24
```

The role is checked on every request from the groups header, and the session ends when the header stops coming.

### Example: Authelia with Traefik (forward auth)

```yaml
services:
  msgflock:
    image: ghcr.io/thelosmos/msgflock:latest
    command: ["/config/msgflock.conf"]
    environment:
      MSGFLOCK_WEB: "1"
      MSGFLOCK_WEB_TLS: "off"
      MSGFLOCK_WEB_PORT: "8080"
      MSGFLOCK_WEB_FORWARDED_ALLOW_IPS: "172.30.0.0/24"
      MSGFLOCK_WEB_SMTP_HOST: "127.0.0.1"
      MSGFLOCK_WEB_HEADER_AUTH: "on"
      MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES: "172.30.0.0/24"
      MSGFLOCK_WEB_HEADER_LOGOUT_URL: "https://auth.example.com/logout"
      MSGFLOCK_WEB_ADMIN_GROUPS: "admins"
    ports:
      - "8025:8025"          # SMTP only; the web port is reached through Traefik
    networks: [proxy]
    labels:
      traefik.enable: "true"
      traefik.http.routers.msgflock.rule: "Host(`msgflock.example.com`)"
      traefik.http.routers.msgflock.entrypoints: "websecure"
      traefik.http.routers.msgflock.tls.certresolver: "letsencrypt"
      traefik.http.routers.msgflock.middlewares: "authelia@docker"
      traefik.http.services.msgflock.loadbalancer.server.port: "8080"
    volumes:
      - config:/config
      - data:/data

  # In your Authelia service's labels:
  #   traefik.http.middlewares.authelia.forwardAuth.address: "http://authelia:9091/api/authz/forward-auth"
  #   traefik.http.middlewares.authelia.forwardAuth.trustForwardHeader: "true"
  #   traefik.http.middlewares.authelia.forwardAuth.authResponseHeaders: "Remote-User,Remote-Groups,Remote-Email,Remote-Name"
```

Also add an `access_control` rule for `msgflock.example.com` in Authelia's configuration. The default header names already match Authelia.

### Example: Authentik proxy outpost with Traefik

Create a **Proxy Provider** in Authentik in **Forward auth (single application)** mode for `https://msgflock.example.com`, add it to an application and to the embedded outpost. Point a Traefik middleware at the outpost and pass its headers:

```yaml
      # On the Authentik server service:
      traefik.http.middlewares.authentik.forwardAuth.address: "http://authentik-server:9000/outpost.goauthentik.io/auth/traefik"
      traefik.http.middlewares.authentik.forwardAuth.trustForwardHeader: "true"
      traefik.http.middlewares.authentik.forwardAuth.authResponseHeaders: "X-authentik-username,X-authentik-groups,X-authentik-email"
```

Use `authentik@docker` as the MsgFlock router's middleware, and set in MsgFlock:

```yaml
      MSGFLOCK_WEB_HEADER_AUTH: "on"
      MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES: "172.30.0.0/24"
      MSGFLOCK_WEB_HEADER_USER: "X-authentik-username"
      MSGFLOCK_WEB_HEADER_GROUPS: "X-authentik-groups"
      MSGFLOCK_WEB_HEADER_EMAIL: "X-authentik-email"
      MSGFLOCK_WEB_HEADER_LOGOUT_URL: "https://msgflock.example.com/outpost.goauthentik.io/sign_out"
      MSGFLOCK_WEB_ADMIN_GROUPS: "msgflock-admins"
```

Authentik separates groups with `|`, which MsgFlock understands.

## All settings

| Variable | Default | Meaning |
|---|---|---|
| `MSGFLOCK_WEB_ADMIN_USER` | `admin` | First admin's name, and the account `MSGFLOCK_WEB_ADMIN_RESET` resets |
| `MSGFLOCK_WEB_ADMIN_PASSWORD` | none | First admin's password (skips the setup token), or the new password for a reset |
| `MSGFLOCK_WEB_ADMIN_RESET` | off | `1` resets that admin's password at start |
| `MSGFLOCK_WEB_LOCAL_LOGIN` | `on` | Allow sign-in with a password |
| `MSGFLOCK_WEB_OIDC` | `off` | Turn OpenID Connect on |
| `MSGFLOCK_WEB_OIDC_NAME` | `single sign-on` | Name on the "Sign in with …" button |
| `MSGFLOCK_WEB_OIDC_ISSUER` | none | Issuer URL of the provider |
| `MSGFLOCK_WEB_OIDC_CLIENT_ID` | none | Client ID |
| `MSGFLOCK_WEB_OIDC_CLIENT_SECRET` | none | Client secret (empty for a public client) |
| `MSGFLOCK_WEB_OIDC_SCOPES` | `openid profile email groups` | Scopes to ask for |
| `MSGFLOCK_WEB_OIDC_USERNAME_CLAIM` | `preferred_username` | Claim with the user name (falls back to `email`) |
| `MSGFLOCK_WEB_OIDC_GROUPS_CLAIM` | `groups` | Claim with the groups; dotted for nested (`realm_access.roles`) |
| `MSGFLOCK_WEB_OIDC_REDIRECT_URL` | from the browser address | Fixed redirect URL, if MsgFlock sees a different address than the browser |
| `MSGFLOCK_WEB_HEADER_AUTH` | `off` | Trust user headers from a proxy |
| `MSGFLOCK_WEB_HEADER_TRUSTED_PROXIES` | none (required) | Proxy IPs or CIDR ranges |
| `MSGFLOCK_WEB_HEADER_USER` | `Remote-User` | User name header |
| `MSGFLOCK_WEB_HEADER_GROUPS` | `Remote-Groups` | Groups header |
| `MSGFLOCK_WEB_HEADER_EMAIL` | `Remote-Email` | Email header |
| `MSGFLOCK_WEB_HEADER_LOGOUT_URL` | none | Where Sign out sends proxy users |
| `MSGFLOCK_WEB_ADMIN_GROUPS` | none | Groups that make a user an admin |
| `MSGFLOCK_WEB_EDITOR_GROUPS` | none | Groups that make a user an editor |
| `MSGFLOCK_WEB_VIEWER_GROUPS` | none | Groups that make a user a viewer |
| `MSGFLOCK_WEB_DEFAULT_ROLE` | none (no access) | Role for users in none of those groups |

## Troubleshooting sign-in

- **"Check the saved provider" fails**: the issuer URL is wrong (check the trailing slash for Authentik), or the container can't reach the provider. The container must be able to resolve and reach the issuer's address.
- **The provider says the redirect URL is invalid**: it must match exactly, including `https` and the host name people use. If MsgFlock is behind a proxy and builds the wrong address, set `MSGFLOCK_WEB_OIDC_REDIRECT_URL`, or set `MSGFLOCK_WEB_FORWARDED_ALLOW_IPS` so it sees the proxy's `X-Forwarded-Proto`.
- **"No access" after signing in**: none of the user's groups is mapped to a role and there's no default role. The log line `OpenID Connect sign-in refused: …` gives the reason. Check which groups your provider sends and the spelling under Groups to roles, or add the user on the Users page with a role.
- **Signed in with SSO but refused because of the name**: a password account with the same name exists. Delete or rename the local account, or sign in with the password.
- **Proxy headers are ignored**: the log says the request came from an untrusted address. Put that address or its subnet in the trusted proxies.
- **Locked out completely**: see [Locked out?](#locked-out).
