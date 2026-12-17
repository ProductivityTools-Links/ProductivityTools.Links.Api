import base64
import hashlib
import os
import secrets
import threading
from datetime import datetime, timezone


class OAuthSigningKeyProvider:
    """Provides a persistent HMAC-SHA256 signing key for MCP OAuth access tokens.

    Uses OAUTH_SIGNING_KEY env var if configured; otherwise loads or
    auto-generates a 256-bit key in Firestore (oauth_signing_keys/primary)
    so zero secrets are stored in git and all workers/servers share one key.
    """

    PRIMARY_KEY_ID = "ptl-primary-v1"

    def __init__(self, store, configured_secret=None):
        self._store = store
        self._configured_secret = configured_secret
        self._lock = threading.Lock()
        self._active_key = None  # (key_id, bytes)
        self._validation_keys = None  # list[(key_id, bytes)]

    def get_active_signing_key(self):
        self._ensure_loaded()
        return self._active_key

    def get_validation_keys(self):
        self._ensure_loaded()
        return self._validation_keys

    def _ensure_loaded(self):
        if self._active_key is not None:
            return

        with self._lock:
            if self._active_key is not None:
                return

            secret = (
                self._configured_secret
                if self._configured_secret is not None
                else os.getenv("OAUTH_SIGNING_KEY")
            )
            if secret and secret.strip():
                key_bytes = self._derive_key_bytes(secret.strip())
                self._active_key = ("cfg-v1", key_bytes)
                self._validation_keys = [self._active_key]
                return

            existing = self._store.get_active_signing_keys()
            if not existing:
                new_doc = {
                    "keyId": self.PRIMARY_KEY_ID,
                    "secretBase64": base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
                    "isActive": True,
                    "createdAt": datetime.now(timezone.utc),
                }
                try:
                    self._store.create_signing_key_if_absent(new_doc)
                    existing = [new_doc]
                except Exception:
                    # Concurrent startup race across workers — re-read winning key
                    existing = self._store.get_active_signing_keys()

            if not existing:
                raise RuntimeError("Failed to load or create OAuth signing key.")

            loaded = [
                (k["keyId"], base64.b64decode(k["secretBase64"]))
                for k in existing
                if k.get("secretBase64")
            ]
            self._active_key = loaded[0]
            self._validation_keys = loaded

    @staticmethod
    def _derive_key_bytes(secret: str) -> bytes:
        try:
            decoded = base64.b64decode(secret, validate=True)
            if len(decoded) >= 32:
                return decoded
        except Exception:
            pass
        return hashlib.sha256(secret.encode("utf-8")).digest()
