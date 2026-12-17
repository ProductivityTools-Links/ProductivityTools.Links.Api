import copy
import threading
from datetime import datetime, timezone

from firebase_admin import firestore

CLIENTS_COLLECTION = "oauth_clients"
CODES_COLLECTION = "oauth_codes"
REFRESH_TOKENS_COLLECTION = "oauth_refresh_tokens"
SIGNING_KEYS_COLLECTION = "oauth_signing_keys"


def _is_valid_document_id(doc_id):
    if not isinstance(doc_id, str) or not doc_id:
        return False
    if "/" in doc_id or doc_id in (".", ".."):
        return False
    if doc_id.startswith("__") and doc_id.endswith("__"):
        return False
    if len(doc_id.encode("utf-8")) > 1500:
        return False
    return True


def _apply_where(query, field, op, value):
    field_filter_cls = getattr(firestore, "FieldFilter", None)
    if field_filter_cls is not None:
        return query.where(filter=field_filter_cls(field, op, value))
    return query.where(field, op, value)


def _as_utc_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


class FirestoreOAuthStore:
    """Stores MCP OAuth 2.1 state in the configured Cloud Firestore database."""

    def __init__(self, db):
        self._db = db

    def get_client(self, client_id):
        if not _is_valid_document_id(client_id):
            return None
        snap = self._db.collection(CLIENTS_COLLECTION).document(client_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        data.setdefault("clientId", snap.id)
        return data

    def save_client(self, client_doc):
        self._db.collection(CLIENTS_COLLECTION).document(client_doc["clientId"]).set(
            dict(client_doc)
        )

    def save_authorization_code(self, code_doc):
        self._db.collection(CODES_COLLECTION).document(code_doc["codeHash"]).set(
            dict(code_doc)
        )

    def consume_authorization_code(self, code_hash, now):
        code_ref = self._db.collection(CODES_COLLECTION).document(code_hash)
        now_utc = _as_utc_datetime(now)

        @firestore.transactional
        def _txn_consume(transaction):
            snap = code_ref.get(transaction=transaction)
            if not snap.exists:
                return None
            data = snap.to_dict() or {}
            if data.get("consumedAt") is not None:
                return None
            expires_at = _as_utc_datetime(data.get("expiresAt"))
            if expires_at is None or expires_at <= now_utc:
                return None
            transaction.update(code_ref, {"consumedAt": now_utc})
            return data

        return _txn_consume(self._db.transaction())

    def save_refresh_token(self, token_doc):
        self._db.collection(REFRESH_TOKENS_COLLECTION).document(
            token_doc["tokenHash"]
        ).set(dict(token_doc))

    def get_refresh_token(self, token_hash):
        snap = (
            self._db.collection(REFRESH_TOKENS_COLLECTION).document(token_hash).get()
        )
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        data["expiresAt"] = _as_utc_datetime(data.get("expiresAt"))
        data["revokedAt"] = _as_utc_datetime(data.get("revokedAt"))
        return data

    def revoke_refresh_token(self, token_hash, now):
        ref = self._db.collection(REFRESH_TOKENS_COLLECTION).document(token_hash)
        snap = ref.get()
        if snap.exists:
            ref.update({"revokedAt": _as_utc_datetime(now)})

    def get_active_signing_keys(self):
        query = _apply_where(
            self._db.collection(SIGNING_KEYS_COLLECTION), "isActive", "==", True
        )
        keys = []
        for snap in query.stream():
            data = snap.to_dict() or {}
            data.setdefault("keyId", snap.id)
            keys.append(data)
        keys.sort(key=lambda k: str(k.get("createdAt", "")))
        return keys

    def create_signing_key_if_absent(self, key_doc):
        """Atomically create a signing key document (raises if already exists)."""
        self._db.collection(SIGNING_KEYS_COLLECTION).document(key_doc["keyId"]).create(
            dict(key_doc)
        )


class InMemoryOAuthStore:
    """Thread-safe in-memory store for unit tests and local fallback."""

    def __init__(self):
        self._lock = threading.Lock()
        self.clients = {}
        self.codes = {}
        self.refresh_tokens = {}
        self.signing_keys = {}

    def get_client(self, client_id):
        with self._lock:
            doc = self.clients.get(client_id)
            return copy.deepcopy(doc) if doc is not None else None

    def save_client(self, client_doc):
        with self._lock:
            self.clients[client_doc["clientId"]] = copy.deepcopy(client_doc)

    def save_authorization_code(self, code_doc):
        with self._lock:
            self.codes[code_doc["codeHash"]] = copy.deepcopy(code_doc)

    def consume_authorization_code(self, code_hash, now):
        now_utc = _as_utc_datetime(now)
        with self._lock:
            data = self.codes.get(code_hash)
            if not data or data.get("consumedAt") is not None:
                return None
            expires_at = _as_utc_datetime(data.get("expiresAt"))
            if expires_at is None or expires_at <= now_utc:
                return None
            data["consumedAt"] = now_utc
            return copy.deepcopy(data)

    def save_refresh_token(self, token_doc):
        with self._lock:
            self.refresh_tokens[token_doc["tokenHash"]] = copy.deepcopy(token_doc)

    def get_refresh_token(self, token_hash):
        with self._lock:
            doc = self.refresh_tokens.get(token_hash)
            if doc is None:
                return None
            copied = copy.deepcopy(doc)
            copied["expiresAt"] = _as_utc_datetime(copied.get("expiresAt"))
            copied["revokedAt"] = _as_utc_datetime(copied.get("revokedAt"))
            return copied

    def revoke_refresh_token(self, token_hash, now):
        with self._lock:
            if token_hash in self.refresh_tokens:
                self.refresh_tokens[token_hash]["revokedAt"] = _as_utc_datetime(now)

    def get_active_signing_keys(self):
        with self._lock:
            keys = [
                copy.deepcopy(k)
                for k in self.signing_keys.values()
                if k.get("isActive")
            ]
        keys.sort(key=lambda k: str(k.get("createdAt", "")))
        return keys

    def create_signing_key_if_absent(self, key_doc):
        with self._lock:
            if key_doc["keyId"] in self.signing_keys:
                raise FileExistsError(f"Signing key {key_doc['keyId']} already exists")
            self.signing_keys[key_doc["keyId"]] = copy.deepcopy(key_doc)
