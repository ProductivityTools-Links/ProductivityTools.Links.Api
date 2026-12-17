import base64
import hashlib
import hmac
import os
import secrets
import uuid
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

import jwt

from OAuth import (
    ACCESS_TOKEN_LIFETIME,
    ALLOWED_EMAILS,
    AUTHORIZATION_CODE_LIFETIME,
    DEFAULT_CONSENT_BASE_URL,
    DEFAULT_ISSUER,
    DEFAULT_SCOPE,
    OAuthError,
    REFRESH_TOKEN_LIFETIME,
    SCOPE_READ,
    SCOPE_WRITE,
    SUPPORTED_SCOPES,
)
from OAuth.client_resolver import is_loopback_host, is_safe_redirect_uri_format


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def compute_sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_pkce_s256(code_verifier: str, expected_code_challenge: str) -> bool:
    if not code_verifier or not expected_code_challenge:
        return False
    if len(code_verifier) < 43 or len(code_verifier) > 128:
        return False
    try:
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    except UnicodeEncodeError:
        return False
    computed = _b64url(digest)
    return hmac.compare_digest(computed, expected_code_challenge)


def normalize_requested_scopes(requested_scope: str) -> str:
    if not requested_scope or not str(requested_scope).strip():
        return DEFAULT_SCOPE

    supported = set(SUPPORTED_SCOPES)
    matched = []
    seen = set()
    for token in str(requested_scope).split():
        if token in supported and token not in seen:
            seen.add(token)
            matched.append(token)

    # Some MCP clients send generic scopes like "openid profile" or "mcp"
    if not matched:
        return DEFAULT_SCOPE

    # mcp:write implies mcp:read
    if SCOPE_WRITE in matched and SCOPE_READ not in matched:
        matched.insert(0, SCOPE_READ)

    return " ".join(matched)


def _append_query_params(base_url: str, params: dict) -> str:
    sep = "&" if "?" in base_url else "?"
    parts = [
        f"{quote(str(k), safe='')}={quote(str(v), safe='')}"
        for k, v in params.items()
        if v is not None and v != ""
    ]
    if not parts:
        return base_url
    return f"{base_url}{sep}{'&'.join(parts)}"


class McpOAuthService:
    def __init__(self, store, client_resolver, signing_key_provider):
        self._store = store
        self._client_resolver = client_resolver
        self._signing_key_provider = signing_key_provider

    def get_issuer(self, fallback_origin=None) -> str:
        configured = os.getenv("OAUTH_ISSUER", "").strip()
        if configured:
            return configured.rstrip("/")
        if fallback_origin:
            parsed = urlparse(fallback_origin)
            if is_loopback_host(parsed.hostname or ""):
                return fallback_origin.rstrip("/")
        return DEFAULT_ISSUER

    def get_resource(self, fallback_origin=None) -> str:
        configured = os.getenv("OAUTH_RESOURCE", "").strip()
        if configured:
            return configured.rstrip("/")
        return f"{self.get_issuer(fallback_origin)}/mcp"

    def get_consent_base_url(self) -> str:
        configured = os.getenv("OAUTH_CONSENT_BASE_URL", "").strip()
        return (configured or DEFAULT_CONSENT_BASE_URL).rstrip("/")

    def register_client(self, request_data: dict) -> dict:
        if not isinstance(request_data, dict):
            raise OAuthError("invalid_client_metadata", "Request body must be JSON object.")
        raw_uris = request_data.get("redirect_uris")
        if not isinstance(raw_uris, list) or len(raw_uris) == 0:
            raise OAuthError("invalid_client_metadata", "At least one redirect_uri is required.")

        valid_uris = []
        seen = set()
        for uri in raw_uris:
            if not isinstance(uri, str) or uri in seen:
                continue
            seen.add(uri)
            if not is_safe_redirect_uri_format(uri):
                raise OAuthError(
                    "invalid_redirect_uri",
                    f"Redirect URI '{uri}' must be HTTPS or an http://localhost loopback URI.",
                )
            valid_uris.append(uri)

        if not valid_uris:
            raise OAuthError("invalid_client_metadata", "At least one valid redirect_uri is required.")

        client_name = request_data.get("client_name")
        if not isinstance(client_name, str) or not client_name.strip():
            client_name = "MCP Client"
        else:
            client_name = client_name.strip()[:200]

        raw_grants = request_data.get("grant_types")
        if isinstance(raw_grants, list) and raw_grants:
            grant_types = [
                g for g in dict.fromkeys(raw_grants)
                if g in ("authorization_code", "refresh_token")
            ]
        else:
            grant_types = ["authorization_code", "refresh_token"]
        if "authorization_code" not in grant_types:
            grant_types.insert(0, "authorization_code")

        response_types = ["code"]
        client_id = f"ptl_client_{uuid.uuid4().hex}"
        now = datetime.now(timezone.utc)

        self._store.save_client(
            {
                "clientId": client_id,
                "clientName": client_name,
                "redirectUris": valid_uris,
                "grantTypes": grant_types,
                "responseTypes": response_types,
                "tokenEndpointAuthMethod": "none",
                "createdAt": now,
            }
        )

        return {
            "client_id": client_id,
            "client_name": client_name,
            "redirect_uris": valid_uris,
            "grant_types": grant_types,
            "response_types": response_types,
            "token_endpoint_auth_method": "none",
            "client_id_issued_at": int(now.timestamp()),
        }

    def validate_authorize_request(self, params: dict, fallback_origin=None) -> dict:
        if not params:
            raise OAuthError("invalid_request", "Missing authorization parameters.")
        if params.get("response_type") != "code":
            raise OAuthError("unsupported_response_type", "Only response_type=code is supported.")

        client = self._client_resolver.resolve_client(params.get("client_id"))
        if client is None:
            raise OAuthError("invalid_client", "Unknown or unresolvable client_id.")

        redirect_uri = params.get("redirect_uri") or ""
        if not self._client_resolver.is_redirect_uri_allowed(client, redirect_uri):
            raise OAuthError(
                "invalid_redirect_uri",
                "redirect_uri is not registered or allowed for this client.",
            )

        code_challenge = (params.get("code_challenge") or "").strip()
        if not code_challenge:
            raise OAuthError("invalid_request", "PKCE code_challenge is required (OAuth 2.1).")

        code_challenge_method = (params.get("code_challenge_method") or "").strip()
        if code_challenge_method != "S256":
            raise OAuthError("invalid_request", "Only code_challenge_method=S256 is supported.")

        resolved_resource = self._validate_and_normalize_resource(
            params.get("resource"), fallback_origin
        )
        normalized_scope = normalize_requested_scopes(params.get("scope"))

        return {
            "client": client,
            "redirect_uri": redirect_uri,
            "scope": normalized_scope,
            "state": params.get("state") or "",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "resource": resolved_resource,
        }

    def approve_authorization(self, user_email: str, req_data: dict, fallback_origin=None) -> str:
        email = (user_email or "").strip().lower()
        if not email or email not in ALLOWED_EMAILS:
            raise OAuthError("access_denied", "Authenticated authorized user email is required.", 401)

        validated = self.validate_authorize_request(
            {
                "response_type": "code",
                "client_id": (req_data or {}).get("client_id"),
                "redirect_uri": (req_data or {}).get("redirect_uri"),
                "scope": (req_data or {}).get("scope"),
                "state": (req_data or {}).get("state"),
                "code_challenge": (req_data or {}).get("code_challenge"),
                "code_challenge_method": (req_data or {}).get("code_challenge_method"),
                "resource": (req_data or {}).get("resource"),
            },
            fallback_origin=fallback_origin,
        )

        raw_code = "ptl_code_" + _b64url(secrets.token_bytes(32))
        now = datetime.now(timezone.utc)
        self._store.save_authorization_code(
            {
                "codeHash": compute_sha256_hex(raw_code),
                "clientId": validated["client"]["client_id"],
                "userEmail": email,
                "redirectUri": validated["redirect_uri"],
                "scope": validated["scope"],
                "resource": validated["resource"],
                "codeChallenge": validated["code_challenge"],
                "codeChallengeMethod": "S256",
                "createdAt": now,
                "expiresAt": now + AUTHORIZATION_CODE_LIFETIME,
                "consumedAt": None,
            }
        )

        return _append_query_params(
            validated["redirect_uri"],
            {"code": raw_code, "state": validated["state"]},
        )

    def exchange_authorization_code(
        self, code, redirect_uri, client_id, code_verifier, resource=None, fallback_origin=None
    ) -> dict:
        if not code or not code_verifier:
            raise OAuthError("invalid_request", "code and code_verifier are required.")

        now = datetime.now(timezone.utc)
        stored = self._store.consume_authorization_code(compute_sha256_hex(code), now)
        if stored is None:
            raise OAuthError(
                "invalid_grant", "Authorization code is invalid, expired, or already used."
            )

        if client_id and stored.get("clientId") != client_id:
            raise OAuthError("invalid_grant", "client_id does not match authorization code.")

        if stored.get("redirectUri") != redirect_uri:
            raise OAuthError("invalid_grant", "redirect_uri does not match authorization code.")

        if not verify_pkce_s256(code_verifier, stored.get("codeChallenge", "")):
            raise OAuthError("invalid_grant", "Invalid PKCE code_verifier.")

        target_resource = (
            self._validate_and_normalize_resource(resource, fallback_origin)
            if resource and str(resource).strip()
            else (stored.get("resource") or self.get_resource(fallback_origin))
        )

        return self._issue_token_pair(
            stored["clientId"],
            stored["userEmail"],
            stored["scope"],
            target_resource,
            fallback_origin,
        )

    def refresh_access_token(
        self, refresh_token, client_id, requested_scope=None, resource=None, fallback_origin=None
    ) -> dict:
        if not refresh_token:
            raise OAuthError("invalid_request", "refresh_token is required.")

        token_hash = compute_sha256_hex(refresh_token)
        now = datetime.now(timezone.utc)
        stored = self._store.get_refresh_token(token_hash)
        if (
            stored is None
            or stored.get("revokedAt") is not None
            or stored.get("expiresAt") is None
            or stored["expiresAt"] <= now
        ):
            raise OAuthError("invalid_grant", "Refresh token is invalid, expired, or revoked.")

        if client_id and stored.get("clientId") != client_id:
            raise OAuthError("invalid_grant", "client_id does not match refresh token.")

        effective_scope = stored["scope"]
        if requested_scope and str(requested_scope).strip():
            granted = set(effective_scope.split())
            narrowed = [s for s in dict.fromkeys(str(requested_scope).split()) if s in granted]
            if not narrowed:
                raise OAuthError(
                    "invalid_scope", "Requested scope exceeds originally granted scopes."
                )
            effective_scope = " ".join(narrowed)

        target_resource = (
            self._validate_and_normalize_resource(resource, fallback_origin)
            if resource and str(resource).strip()
            else (stored.get("resource") or self.get_resource(fallback_origin))
        )

        # Rotate refresh token (OAuth 2.1 best practice)
        self._store.revoke_refresh_token(token_hash, now)

        return self._issue_token_pair(
            stored["clientId"],
            stored["userEmail"],
            effective_scope,
            target_resource,
            fallback_origin,
        )

    def revoke_token(self, token: str):
        if not token or not str(token).strip():
            return
        self._store.revoke_refresh_token(compute_sha256_hex(token), datetime.now(timezone.utc))

    def _issue_token_pair(self, client_id, user_email, scope, resource, fallback_origin) -> dict:
        now = datetime.now(timezone.utc)
        issuer = self.get_issuer(fallback_origin)
        audience = resource or self.get_resource(fallback_origin)
        kid, key_bytes = self._signing_key_provider.get_active_signing_key()

        payload = {
            "iss": issuer,
            "aud": audience,
            "sub": user_email,
            "email": user_email,
            "jti": uuid.uuid4().hex,
            "scope": scope,
            "client_id": client_id,
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()) - 5,
            "exp": int((now + ACCESS_TOKEN_LIFETIME).timestamp()),
        }
        access_token = jwt.encode(
            payload, key_bytes, algorithm="HS256", headers={"kid": kid}
        )
        if isinstance(access_token, bytes):
            access_token = access_token.decode("ascii")

        raw_refresh = "ptl_rt_" + _b64url(secrets.token_bytes(32))
        self._store.save_refresh_token(
            {
                "tokenHash": compute_sha256_hex(raw_refresh),
                "clientId": client_id,
                "userEmail": user_email,
                "scope": scope,
                "resource": audience,
                "createdAt": now,
                "expiresAt": now + REFRESH_TOKEN_LIFETIME,
                "revokedAt": None,
            }
        )

        return {
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_TOKEN_LIFETIME.total_seconds()),
            "refresh_token": raw_refresh,
            "scope": scope,
        }

    def verify_access_token(self, token: str, fallback_origin=None):
        """Verify an MCP OAuth JWT access token. Returns claims dict or None."""
        if not token:
            return None
        issuer = self.get_issuer(fallback_origin)
        resource = self.get_resource(fallback_origin)
        valid_audiences = list({resource, issuer, f"{issuer}/mcp"})
        valid_issuers = list({issuer, DEFAULT_ISSUER})

        for _kid, key_bytes in self._signing_key_provider.get_validation_keys():
            try:
                claims = jwt.decode(
                    token,
                    key_bytes,
                    algorithms=["HS256"],
                    audience=valid_audiences,
                    leeway=30,
                )
            except jwt.PyJWTError:
                continue

            if claims.get("iss") not in valid_issuers:
                continue

            email = (claims.get("email") or claims.get("sub") or "").strip().lower()
            if email not in ALLOWED_EMAILS:
                return None
            return claims
        return None

    def _validate_and_normalize_resource(self, resource, fallback_origin=None) -> str:
        canonical = self.get_resource(fallback_origin)
        if not resource or not str(resource).strip():
            return canonical

        trimmed = str(resource).strip().rstrip("/")
        issuer = self.get_issuer(fallback_origin)
        allowed = {canonical.lower(), issuer.lower()}
        if fallback_origin:
            origin_trimmed = fallback_origin.rstrip("/").lower()
            allowed.add(origin_trimmed)
            allowed.add(f"{origin_trimmed}/mcp")

        if trimmed.lower() in allowed:
            return canonical

        raise OAuthError("invalid_target", f"Unsupported resource indicator '{resource}'.")
