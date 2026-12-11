"""
OpenID Connect sign-in (authorization code flow with PKCE).

Works with any provider that publishes discovery metadata, such as
Authentik, Authelia, Keycloak, Pocket ID, Zitadel, Google or Microsoft Entra.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
import typing as typ
from urllib.parse import urlencode

import httpx
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

DISCOVERY_PATH = '/.well-known/openid-configuration'
CACHE_SECONDS = 3600.0
SIGNING_ALGORITHMS = (
    'RS256', 'RS384', 'RS512', 'PS256', 'PS384', 'PS512',
    'ES256', 'ES384', 'ES512', 'EdDSA',
)


class OidcError(Exception):
    """Sign-in failed. The message is safe to show to the user."""


def pkce_pair() -> tuple[str, str]:
    """A PKCE code verifier and its S256 challenge."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode('ascii')).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
    return verifier, challenge


def discovery_url(issuer: str) -> str:
    """The discovery document URL for an issuer (or the URL itself if it
    already is one)."""
    issuer = issuer.strip()
    if issuer.endswith(DISCOVERY_PATH):
        return issuer
    return issuer.rstrip('/') + DISCOVERY_PATH


class OidcClient:
    """Talks to one OpenID Connect provider. Discovery metadata and signing
    keys are cached for an hour."""

    def __init__(
        self, transport: typ.Optional[httpx.AsyncBaseTransport] = None
    ) -> None:
        self.transport = transport
        self._meta: dict[str, tuple[float, dict[str, typ.Any]]] = {}
        self._keys: dict[str, tuple[float, KeySet]] = {}

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self.transport, timeout=10.0, follow_redirects=False
        )

    async def _get_json(self, url: str) -> dict[str, typ.Any]:
        try:
            async with self._http() as client:
                res = await client.get(url, headers={'Accept': 'application/json'})
        except httpx.HTTPError as exc:
            raise OidcError(f'Could not reach the identity provider ({exc}).') from exc
        if res.status_code != 200:
            raise OidcError(
                f'The identity provider answered {res.status_code} for {url}.'
            )
        try:
            data = res.json()
        except ValueError as exc:
            raise OidcError(f'The identity provider sent no JSON at {url}.') from exc
        if not isinstance(data, dict):
            raise OidcError(f'Unexpected answer from {url}.')
        return data

    async def metadata(self, issuer: str) -> dict[str, typ.Any]:
        """The provider's discovery metadata."""
        cached = self._meta.get(issuer)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        meta = await self._get_json(discovery_url(issuer))
        for key in ('issuer', 'authorization_endpoint', 'token_endpoint', 'jwks_uri'):
            if not meta.get(key):
                raise OidcError(f'The provider metadata has no "{key}".')
        self._meta[issuer] = (time.monotonic(), meta)
        return meta

    async def _key_set(self, jwks_uri: str, refresh: bool = False) -> KeySet:
        cached = self._keys.get(jwks_uri)
        if (
            not refresh
            and cached
            and time.monotonic() - cached[0] < CACHE_SECONDS
        ):
            return cached[1]
        try:
            keys = KeySet.import_key_set(
                typ.cast(typ.Any, await self._get_json(jwks_uri))
            )
        except (JoseError, ValueError, TypeError) as exc:
            raise OidcError('The provider signing keys could not be read.') from exc
        self._keys[jwks_uri] = (time.monotonic(), keys)
        return keys

    async def authorize_url(
        self,
        values: dict[str, typ.Any],
        redirect_uri: str,
        state: str,
        nonce: str,
        challenge: str,
    ) -> str:
        """Where to send the browser to sign in."""
        meta = await self.metadata(str(values['oidc_issuer']))
        params = {
            'response_type': 'code',
            'client_id': values['oidc_client_id'],
            'redirect_uri': redirect_uri,
            'scope': ' '.join(str(values['oidc_scopes']).replace(',', ' ').split()),
            'state': state,
            'nonce': nonce,
            'code_challenge': challenge,
            'code_challenge_method': 'S256',
        }
        endpoint = str(meta['authorization_endpoint'])
        joiner = '&' if '?' in endpoint else '?'
        return endpoint + joiner + urlencode(params)

    async def finish(
        self,
        values: dict[str, typ.Any],
        redirect_uri: str,
        code: str,
        verifier: str,
        nonce: str,
    ) -> dict[str, typ.Any]:
        """Exchange the authorization code, check the ID token, and return
        its claims, completed from the userinfo endpoint when the user name
        or groups claim is missing."""
        issuer = str(values['oidc_issuer'])
        meta = await self.metadata(issuer)
        client_id = str(values['oidc_client_id'])
        secret = str(values['oidc_client_secret'])
        form = {
            'grant_type': 'authorization_code',
            'code': code,
            'redirect_uri': redirect_uri,
            'code_verifier': verifier,
        }
        auth: typ.Optional[tuple[str, str]] = None
        methods = meta.get('token_endpoint_auth_methods_supported') or [
            'client_secret_basic'
        ]
        if not secret:
            form['client_id'] = client_id
        elif 'client_secret_basic' in methods:
            auth = (client_id, secret)
        else:
            form['client_id'] = client_id
            form['client_secret'] = secret
        try:
            async with self._http() as client:
                res = await client.post(
                    str(meta['token_endpoint']),
                    data=form,
                    auth=auth if auth else httpx.USE_CLIENT_DEFAULT,
                    headers={'Accept': 'application/json'},
                )
        except httpx.HTTPError as exc:
            raise OidcError(f'Could not reach the identity provider ({exc}).') from exc
        try:
            tokens = res.json()
        except ValueError:
            tokens = {}
        if res.status_code != 200 or not isinstance(tokens, dict):
            detail = tokens.get('error_description') or tokens.get('error') or ''
            raise OidcError(
                f'The identity provider refused the sign-in ({res.status_code}'
                f'{": " + str(detail) if detail else ""}). Check the client ID, '
                'secret and redirect URL.'
            )
        id_token = tokens.get('id_token')
        if not isinstance(id_token, str):
            raise OidcError('The identity provider sent no ID token.')
        claims = await self._verify(meta, id_token, client_id, nonce)

        username_claim = str(values['oidc_username_claim'])
        groups_claim = str(values['oidc_groups_claim'])
        access = tokens.get('access_token')
        missing = username_claim not in claims or (
            groups_claim and groups_claim not in claims
        )
        if missing and meta.get('userinfo_endpoint') and isinstance(access, str):
            info = await self._userinfo(str(meta['userinfo_endpoint']), access)
            if info.get('sub') == claims.get('sub'):
                for key, value in info.items():
                    claims.setdefault(key, value)
        return claims

    async def _verify(
        self, meta: dict[str, typ.Any], id_token: str, client_id: str, nonce: str
    ) -> dict[str, typ.Any]:
        supported = meta.get('id_token_signing_alg_values_supported') or ['RS256']
        algorithms = [a for a in supported if a in SIGNING_ALGORITHMS] or ['RS256']
        jwks_uri = str(meta['jwks_uri'])
        try:
            keys = await self._key_set(jwks_uri)
            try:
                token = jwt.decode(id_token, keys, algorithms=algorithms)
            except JoseError:
                # The provider may have rotated its keys.
                keys = await self._key_set(jwks_uri, refresh=True)
                token = jwt.decode(id_token, keys, algorithms=algorithms)
            registry = jwt.JWTClaimsRegistry(
                leeway=60,
                iss={'essential': True, 'value': meta['issuer']},
                aud={'essential': True, 'value': client_id},
                sub={'essential': True},
                exp={'essential': True},
                nonce={'essential': True, 'value': nonce},
            )
            registry.validate(token.claims)
        except (JoseError, ValueError) as exc:
            raise OidcError(f'The ID token is not valid ({exc}).') from exc
        claims = dict(token.claims)
        aud = claims.get('aud')
        if isinstance(aud, list) and len(aud) > 1 and claims.get('azp') != client_id:
            raise OidcError('The ID token was issued to another client.')
        return claims

    async def _userinfo(self, url: str, access_token: str) -> dict[str, typ.Any]:
        try:
            async with self._http() as client:
                res = await client.get(
                    url,
                    headers={
                        'Authorization': f'Bearer {access_token}',
                        'Accept': 'application/json',
                    },
                )
            data = res.json() if res.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}


def claim_groups(claims: dict[str, typ.Any], name: str) -> list[str]:
    """The groups in a claim, which may be a list or a comma-separated string.
    A dotted name such as realm_access.roles looks inside nested claims."""
    value: typ.Any = claims
    for part in name.split('.') if name else []:
        value = value.get(part) if isinstance(value, dict) else None
    if isinstance(value, str):
        return [g.strip() for g in value.split(',') if g.strip()]
    if isinstance(value, list):
        return [str(g) for g in value]
    return []
