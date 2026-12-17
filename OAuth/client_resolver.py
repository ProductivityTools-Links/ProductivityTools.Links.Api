import ipaddress
import json
import socket
import threading
import time
import urllib.request
from urllib.parse import urlparse

from OAuth import OAuthError

CIMD_CACHE_TTL_SECONDS = 15 * 60
CIMD_MAX_BYTES = 64 * 1024
CIMD_TIMEOUT_SECONDS = 5


def is_loopback_host(host: str) -> bool:
    if not host:
        return False
    trimmed = host.strip().strip("[]").lower()
    return trimmed in ("localhost", "127.0.0.1", "::1")


def _is_private_or_local_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _resolves_to_private_ip(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
        if not infos:
            return True
        for info in infos:
            addr = info[4][0]
            if _is_private_or_local_ip(addr):
                return True
        return False
    except Exception:
        return True


def is_safe_redirect_uri_format(redirect_uri: str) -> bool:
    if not redirect_uri or not isinstance(redirect_uri, str):
        return False
    try:
        parsed = urlparse(redirect_uri)
    except Exception:
        return False
    if parsed.fragment:
        return False
    scheme = (parsed.scheme or "").lower()
    host = parsed.hostname or ""
    if scheme == "https":
        return bool(host)
    # RFC 8252 §7.3 allows http:// ONLY for loopback interfaces
    if scheme == "http":
        return is_loopback_host(host)
    return False


class McpClientResolver:
    """Resolves MCP OAuth 2.1 clients via either:
    1) Dynamic Client Registration (RFC 7591) stored in OAuth store, or
    2) Client ID Metadata Document (CIMD, e.g. https://antigravity.google/oauth/client-metadata.json).
    """

    def __init__(self, store, http_getter=None, dns_checker=None):
        self._store = store
        self._http_getter = http_getter
        self._dns_checker = dns_checker or _resolves_to_private_ip
        self._cache_lock = threading.Lock()
        self._cimd_cache = {}  # url -> (client_dict, expires_monotonic)

    def resolve_client(self, client_id: str):
        if not client_id or not isinstance(client_id, str) or not client_id.strip():
            return None
        client_id = client_id.strip()

        # 1. Check dynamically registered clients in store first
        registered = self._store.get_client(client_id)
        if registered is not None:
            uris = registered.get("redirectUris") or []
            if isinstance(uris, str):
                try:
                    uris = json.loads(uris)
                except Exception:
                    uris = []
            return {
                "client_id": registered["clientId"],
                "client_name": (registered.get("clientName") or registered["clientId"]).strip(),
                "redirect_uris": list(uris),
                "is_cimd": False,
            }

        # 2. Client ID Metadata Document (CIMD): HTTPS URL with non-empty path
        try:
            parsed = urlparse(client_id)
        except Exception:
            return None

        if (
            (parsed.scheme or "").lower() == "https"
            and parsed.hostname
            and parsed.path
            and parsed.path != "/"
        ):
            return self._fetch_cimd_client(client_id, parsed)

        return None

    @staticmethod
    def is_redirect_uri_allowed(client, redirect_uri: str) -> bool:
        if not client or not is_safe_redirect_uri_format(redirect_uri):
            return False
        registered_uris = client.get("redirect_uris") or []

        # Exact match first
        if redirect_uri in registered_uris:
            return True

        # RFC 8252 §7.3: loopback redirect URIs may use an ephemeral port
        candidate = urlparse(redirect_uri)
        if (candidate.scheme or "").lower() == "http" and is_loopback_host(candidate.hostname or ""):
            for reg in registered_uris:
                reg_uri = urlparse(reg)
                if (
                    (reg_uri.scheme or "").lower() == "http"
                    and is_loopback_host(reg_uri.hostname or "")
                    and (reg_uri.hostname or "").lower() == (candidate.hostname or "").lower()
                    and (reg_uri.path or "") == (candidate.path or "")
                ):
                    return True
        return False

    def _fetch_cimd_client(self, url: str, parsed):
        now = time.monotonic()
        with self._cache_lock:
            cached = self._cimd_cache.get(url)
            if cached and cached[1] > now:
                return cached[0]

        host = parsed.hostname or ""
        if is_loopback_host(host) or self._dns_checker(host):
            raise OAuthError(
                "invalid_client",
                "Client metadata URL must target a public HTTPS host.",
            )

        body = None
        try:
            if self._http_getter is not None:
                body = self._http_getter(url)
            else:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "PTLinks-McpOAuth/1.0"}
                )
                with urllib.request.urlopen(req, timeout=CIMD_TIMEOUT_SECONDS) as resp:
                    if resp.status < 200 or resp.status >= 300:
                        return None
                    raw = resp.read(CIMD_MAX_BYTES + 1)
                    if len(raw) > CIMD_MAX_BYTES:
                        return None
                    body = raw.decode("utf-8")
        except OAuthError:
            raise
        except Exception:
            return None

        if not body or len(body) > CIMD_MAX_BYTES:
            return None

        try:
            doc = json.loads(body)
        except Exception:
            return None

        if not isinstance(doc, dict):
            return None

        # Per CIMD spec, client_id in document MUST exactly match the document URL
        if doc.get("client_id") != url:
            return None

        raw_uris = doc.get("redirect_uris")
        if not isinstance(raw_uris, list):
            return None
        redirect_uris = [
            u for u in raw_uris if isinstance(u, str) and is_safe_redirect_uri_format(u)
        ]
        if not redirect_uris:
            return None

        client_name = doc.get("client_name")
        if not isinstance(client_name, str) or not client_name.strip():
            client_name = host

        resolved = {
            "client_id": url,
            "client_name": client_name.strip(),
            "redirect_uris": redirect_uris,
            "is_cimd": True,
        }
        with self._cache_lock:
            self._cimd_cache[url] = (resolved, now + CIMD_CACHE_TTL_SECONDS)
        return resolved
