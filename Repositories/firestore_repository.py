import copy
import os
import threading
import uuid
import firebase_admin
from firebase_admin import firestore

from DTO.Account import Account as DTOAccount
from DTO.Link import Link as DTOLink
from Repositories.normalizers import (
    assemble_tree,
    normalize_authors,
    normalize_bool,
    normalize_clicks,
    normalize_type,
)


ACCOUNTS_COLLECTION = "accounts"
NODES_COLLECTION = "nodes"
LINKS_COLLECTION = "links"


def _apply_where(query, field, op, value):
    field_filter_cls = getattr(firestore, "FieldFilter", None)
    if field_filter_cls is not None:
        return query.where(filter=field_filter_cls(field, op, value))
    return query.where(field, op, value)


class FirestoreRepository:
    def __init__(self, database_id=None, client=None):
        self.database_id = database_id or os.getenv("FIRESTORE_DATABASE", "links")
        if client is not None:
            self._db = client
        else:
            if not firebase_admin._apps:
                firebase_admin.initialize_app()
            if self.database_id and self.database_id != "(default)":
                self._db = firestore.client(database_id=self.database_id)
            else:
                self._db = firestore.client()

        self._lock = threading.Lock()
        # login -> account_id
        self._login_to_account_id = {}
        # (account_id, include_archived) -> {"version": int, "tree": dict}
        self._tree_cache = {}

    @property
    def db(self):
        return self._db

    @staticmethod
    def _new_id(prefix):
        return f"{prefix}_{uuid.uuid4().hex[:16]}"

    def _bump_tree_version(self, account_id):
        if not account_id:
            return
        acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(str(account_id))
        acc_ref.update({"treeVersion": firestore.Increment(1)})

    def _get_account_doc_by_login(self, login):
        with self._lock:
            cached_id = self._login_to_account_id.get(login)

        if cached_id:
            snap = self._db.collection(ACCOUNTS_COLLECTION).document(cached_id).get()
            if snap.exists:
                data = snap.to_dict() or {}
                if data.get("login") == login:
                    return snap.id, data

        query = _apply_where(
            self._db.collection(ACCOUNTS_COLLECTION), "login", "==", login
        ).limit(1)
        for snap in query.stream():
            data = snap.to_dict() or {}
            with self._lock:
                self._login_to_account_id[login] = snap.id
            return snap.id, data
        return None, None

    def _resolve_parent_account_id(self, parent_id):
        """Return accountId for a valid parent (account or non-deleted node), or None."""
        pid = str(parent_id)
        if pid.startswith("acc_"):
            acc_snap = self._db.collection(ACCOUNTS_COLLECTION).document(pid).get()
            return acc_snap.id if acc_snap.exists else None

        if pid.startswith("nod_"):
            node_snap = self._db.collection(NODES_COLLECTION).document(pid).get()
            if node_snap.exists:
                data = node_snap.to_dict() or {}
                if not normalize_bool(data.get("deleted"), False):
                    return str(data.get("accountId", "")) or None
            return None

        # Migrated numeric ID or custom ID: check nodes first, then accounts
        node_snap = self._db.collection(NODES_COLLECTION).document(pid).get()
        if node_snap.exists:
            data = node_snap.to_dict() or {}
            if not normalize_bool(data.get("deleted"), False):
                return str(data.get("accountId", "")) or None
            return None

        acc_snap = self._db.collection(ACCOUNTS_COLLECTION).document(pid).get()
        if acc_snap.exists:
            return acc_snap.id
        return None

    def _find_movable_child(self, child_id):
        """Return (collection_name, doc_ref, data) for a non-deleted node or link."""
        cid = str(child_id)
        order = (
            (NODES_COLLECTION, LINKS_COLLECTION)
            if not cid.startswith("lnk_")
            else (LINKS_COLLECTION, NODES_COLLECTION)
        )
        for col in order:
            ref = self._db.collection(col).document(cid)
            snap = ref.get()
            if snap.exists:
                data = snap.to_dict() or {}
                if normalize_bool(data.get("deleted"), False):
                    return None, None, None
                return col, ref, data
        return None, None, None

    # --- Accounts ---
    def get_account_list(self):
        accounts = []
        for snap in self._db.collection(ACCOUNTS_COLLECTION).stream():
            data = snap.to_dict() or {}
            login = data.get("login")
            if login is not None:
                accounts.append(DTOAccount(snap.id, login))
        return accounts

    def check_account_exists(self, login):
        acc_id, _ = self._get_account_doc_by_login(login)
        return acc_id is not None

    def create_account(self, login):
        existing_id, _ = self._get_account_doc_by_login(login)
        if existing_id is not None:
            return existing_id
        acc_id = self._new_id("acc")
        self._db.collection(ACCOUNTS_COLLECTION).document(acc_id).set(
            {
                "login": login,
                "treeVersion": 1,
                "createdAt": firestore.SERVER_TIMESTAMP,
            }
        )
        with self._lock:
            self._login_to_account_id[login] = acc_id
        return acc_id

    # --- TreeLinks & LinkList ---
    def _load_account_docs(self, account_id):
        nodes_query = _apply_where(
            _apply_where(
                self._db.collection(NODES_COLLECTION), "accountId", "==", account_id
            ),
            "deleted",
            "==",
            False,
        )
        links_query = _apply_where(
            _apply_where(
                self._db.collection(LINKS_COLLECTION), "accountId", "==", account_id
            ),
            "deleted",
            "==",
            False,
        )

        node_docs = []
        for snap in nodes_query.stream():
            d = snap.to_dict() or {}
            d["id"] = snap.id
            node_docs.append(d)

        link_docs = []
        for snap in links_query.stream():
            d = snap.to_dict() or {}
            d["id"] = snap.id
            link_docs.append(d)

        return node_docs, link_docs

    def get_tree_links(self, login, include_archived=False):
        include_archived = bool(include_archived)
        account_id, account_data = self._get_account_doc_by_login(login)
        if account_id is None:
            return {}

        tree_version = account_data.get("treeVersion", 0)
        cache_key = (account_id, include_archived)
        with self._lock:
            cached = self._tree_cache.get(cache_key)
            if cached and cached["version"] == tree_version:
                return copy.deepcopy(cached["tree"])

        node_docs, link_docs = self._load_account_docs(account_id)
        account_doc = {"id": account_id, "login": account_data.get("login", login)}
        tree = assemble_tree(
            account_doc, node_docs, link_docs, include_archived=include_archived
        )

        with self._lock:
            self._tree_cache[cache_key] = {
                "version": tree_version,
                "tree": copy.deepcopy(tree),
            }
        return tree

    def get_links(self, node_id, include_archived=False):
        target_id = str(node_id)
        account_id = self._resolve_parent_account_id(target_id)
        if not account_id:
            return []

        node_docs, link_docs = self._load_account_docs(account_id)
        include_archived = bool(include_archived)

        # Build adjacency for non-deleted (and optionally non-archived) nodes
        node_map = {}
        children_by_parent = {}
        for nd in node_docs:
            if normalize_bool(nd.get("deleted"), False):
                continue
            if not include_archived and normalize_bool(nd.get("archived"), False):
                continue
            nid = str(nd["id"])
            node_map[nid] = nd
            pid = str(nd.get("parentId", ""))
            children_by_parent.setdefault(pid, []).append(nid)

        if target_id != account_id and target_id not in node_map:
            return []

        # BFS/DFS to collect target_id and all valid descendant node IDs
        valid_parent_ids = {target_id}
        stack = [target_id]
        while stack:
            curr = stack.pop()
            for child_nid in children_by_parent.get(curr, []):
                if child_nid not in valid_parent_ids:
                    valid_parent_ids.add(child_nid)
                    stack.append(child_nid)

        results = []
        for ld in link_docs:
            if normalize_bool(ld.get("deleted"), False):
                continue
            if str(ld.get("parentId", "")) in valid_parent_ids:
                url = ld.get("url", "")
                results.append(
                    DTOLink(
                        str(ld["id"]),
                        str(ld.get("parentId", "")),
                        ld.get("name", ""),
                        ld.get("description", ""),
                        url,
                        normalize_authors(ld.get("authors")),
                        normalize_type(ld.get("type"), url),
                        normalize_clicks(ld.get("clicks")),
                    )
                )
        return results

    # --- Links CRUD ---
    def get_link_by_id(self, link_id):
        lid = str(link_id)
        snap = self._db.collection(LINKS_COLLECTION).document(lid).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        if normalize_bool(data.get("deleted"), False):
            return None
        url = data.get("url", "")
        return {
            "id": snap.id,
            "accountId": str(data.get("accountId", "")),
            "parentId": str(data.get("parentId", "")),
            "name": data.get("name", ""),
            "url": url,
            "description": data.get("description", ""),
            "authors": normalize_authors(data.get("authors")),
            "type": normalize_type(data.get("type"), url),
            "clicks": normalize_clicks(data.get("clicks")),
        }

    def create_link(self, parent_id, name, url, description, authors, link_type="Undefined"):
        parent_str = str(parent_id)
        account_id = self._resolve_parent_account_id(parent_str)
        if not account_id:
            raise ValueError(f"Invalid parentId: {parent_id}")

        link_id = self._new_id("lnk")
        normalized_authors = normalize_authors(authors)
        normalized_type = normalize_type(link_type, url)

        batch = self._db.batch()
        link_ref = self._db.collection(LINKS_COLLECTION).document(link_id)
        batch.set(
            link_ref,
            {
                "accountId": account_id,
                "parentId": parent_str,
                "name": name,
                "url": url,
                "description": description,
                "authors": normalized_authors,
                "type": normalized_type,
                "clicks": 0,
                "deleted": False,
                "createdAt": firestore.SERVER_TIMESTAMP,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(account_id)
        batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return link_id

    def update_link(self, link_id, name, url, description, authors, link_type="Undefined"):
        lid = str(link_id)
        link_ref = self._db.collection(LINKS_COLLECTION).document(lid)
        snap = link_ref.get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        account_id = data.get("accountId")

        normalized_authors = normalize_authors(authors)
        normalized_type = normalize_type(link_type, url)

        batch = self._db.batch()
        batch.update(
            link_ref,
            {
                "name": name,
                "url": url,
                "description": description,
                "authors": normalized_authors,
                "type": normalized_type,
                "clicks": normalize_clicks(data.get("clicks")),
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        if account_id:
            acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(str(account_id))
            batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return lid

    def delete_link(self, link_id):
        lid = str(link_id)
        link_ref = self._db.collection(LINKS_COLLECTION).document(lid)
        snap = link_ref.get()
        if not snap.exists:
            return None
        account_id = (snap.to_dict() or {}).get("accountId")

        batch = self._db.batch()
        batch.update(
            link_ref,
            {
                "deleted": True,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        if account_id:
            acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(str(account_id))
            batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return lid

    def increment_link_clicks(self, link_id):
        lid = str(link_id)
        link_ref = self._db.collection(LINKS_COLLECTION).document(lid)

        @firestore.transactional
        def _txn_increment(transaction):
            snap = link_ref.get(transaction=transaction)
            if not snap.exists:
                return 0
            data = snap.to_dict() or {}
            new_clicks = normalize_clicks(data.get("clicks")) + 1
            transaction.update(link_ref, {"clicks": new_clicks})
            account_id = data.get("accountId")
            if account_id:
                acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(str(account_id))
                transaction.update(acc_ref, {"treeVersion": firestore.Increment(1)})
            return new_clicks

        transaction = self._db.transaction()
        return _txn_increment(transaction)

    # --- Nodes CRUD ---
    def create_node(self, parent_id, name):
        parent_str = str(parent_id)
        account_id = self._resolve_parent_account_id(parent_str)
        if not account_id:
            raise ValueError(f"Invalid parentId: {parent_id}")

        node_id = self._new_id("nod")
        batch = self._db.batch()
        node_ref = self._db.collection(NODES_COLLECTION).document(node_id)
        batch.set(
            node_ref,
            {
                "accountId": account_id,
                "parentId": parent_str,
                "name": name,
                "archived": False,
                "deleted": False,
                "createdAt": firestore.SERVER_TIMESTAMP,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(account_id)
        batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return node_id

    def update_node(self, node_id, name):
        nid = str(node_id)
        node_ref = self._db.collection(NODES_COLLECTION).document(nid)
        snap = node_ref.get()
        if not snap.exists:
            return None
        account_id = (snap.to_dict() or {}).get("accountId")

        batch = self._db.batch()
        batch.update(
            node_ref,
            {
                "name": name,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        if account_id:
            acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(str(account_id))
            batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return nid

    def delete_node(self, node_id):
        nid = str(node_id)
        node_ref = self._db.collection(NODES_COLLECTION).document(nid)
        snap = node_ref.get()
        if not snap.exists:
            return None
        account_id = (snap.to_dict() or {}).get("accountId")

        batch = self._db.batch()
        batch.update(
            node_ref,
            {
                "deleted": True,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        if account_id:
            acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(str(account_id))
            batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return nid

    def _set_node_archived(self, node_id, archived):
        nid = str(node_id)
        node_ref = self._db.collection(NODES_COLLECTION).document(nid)
        snap = node_ref.get()
        if not snap.exists:
            return None
        account_id = (snap.to_dict() or {}).get("accountId")

        batch = self._db.batch()
        batch.update(
            node_ref,
            {
                "archived": bool(archived),
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        if account_id:
            acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(str(account_id))
            batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return nid

    def archive_node(self, node_id):
        return self._set_node_archived(node_id, True)

    def unarchive_node(self, node_id):
        return self._set_node_archived(node_id, False)

    # --- Relations ---
    def _is_descendant(self, potential_ancestor_id, node_id):
        """Return True if node_id is equal to or a descendant of potential_ancestor_id."""
        curr = str(node_id)
        target = str(potential_ancestor_id)
        visited = set()
        while curr and curr not in visited:
            if curr == target:
                return True
            visited.add(curr)
            if curr.startswith("acc_"):
                return False
            snap = self._db.collection(NODES_COLLECTION).document(curr).get()
            if not snap.exists:
                return False
            data = snap.to_dict() or {}
            curr = str(data.get("parentId", ""))
        return False

    def move_relation(self, target_parent_id, child_id):
        target_str = str(target_parent_id)
        child_str = str(child_id)
        if not target_str or not child_str or target_str == child_str:
            return False

        target_account_id = self._resolve_parent_account_id(target_str)
        if not target_account_id:
            return False

        child_col, child_ref, child_data = self._find_movable_child(child_str)
        if child_ref is None:
            return False

        if str(child_data.get("accountId", "")) != str(target_account_id):
            return False

        # Prevent cycles when moving a Node into itself or one of its descendants
        if child_col == NODES_COLLECTION:
            if self._is_descendant(child_str, target_str):
                return False

        batch = self._db.batch()
        batch.update(
            child_ref,
            {
                "parentId": target_str,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        acc_ref = self._db.collection(ACCOUNTS_COLLECTION).document(target_account_id)
        batch.update(acc_ref, {"treeVersion": firestore.Increment(1)})
        batch.commit()
        return True
