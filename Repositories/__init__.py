import os
import threading

_repo_lock = threading.Lock()
_repo_instance = None
_repo_backend = None


def get_db_backend():
    return os.getenv("DB_BACKEND", "neo4j").strip().lower()


def get_repository():
    global _repo_instance, _repo_backend
    backend = get_db_backend()
    with _repo_lock:
        if _repo_instance is not None and _repo_backend == backend:
            return _repo_instance
        if backend == "firestore":
            from Repositories.firestore_repository import FirestoreRepository

            _repo_instance = FirestoreRepository(
                database_id=os.getenv("FIRESTORE_DATABASE", "links")
            )
        else:
            from Repositories.neo4j_repository import Neo4jRepository

            _repo_instance = Neo4jRepository()
        _repo_backend = backend
        return _repo_instance


def reset_repository():
    global _repo_instance, _repo_backend
    with _repo_lock:
        _repo_instance = None
        _repo_backend = None
