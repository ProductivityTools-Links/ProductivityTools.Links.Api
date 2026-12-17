import os
import threading

import firebase_admin
from firebase_admin import firestore

from OAuth.client_resolver import McpClientResolver
from OAuth.service import McpOAuthService
from OAuth.signing_key import OAuthSigningKeyProvider
from OAuth.store import FirestoreOAuthStore, InMemoryOAuthStore
from Repositories import get_repository

_lock = threading.Lock()
_service_instance = None


def _get_firestore_db():
    repo = get_repository()
    if hasattr(repo, "db"):
        return repo.db
    if not firebase_admin._apps:
        firebase_admin.initialize_app()
    database_id = os.getenv("FIRESTORE_DATABASE", "links")
    if database_id and database_id != "(default)":
        return firestore.client(database_id=database_id)
    return firestore.client()


def get_oauth_service() -> McpOAuthService:
    global _service_instance
    if _service_instance is not None:
        return _service_instance
    with _lock:
        if _service_instance is not None:
            return _service_instance
        use_memory = os.getenv("OAUTH_STORE", "").strip().lower() == "memory"
        store = InMemoryOAuthStore() if use_memory else FirestoreOAuthStore(_get_firestore_db())
        resolver = McpClientResolver(store)
        key_provider = OAuthSigningKeyProvider(store)
        _service_instance = McpOAuthService(store, resolver, key_provider)
        return _service_instance


def set_oauth_service(service):
    global _service_instance
    with _lock:
        _service_instance = service
