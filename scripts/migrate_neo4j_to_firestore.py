#!/usr/bin/env python3
"""Idempotent migration script from Neo4j to Cloud Firestore (named database 'links').

Usage examples:
  # Dry run + backup JSON from Neo4j:
  python3 scripts/migrate_neo4j_to_firestore.py \
      --env-file /home/pawel/github/Home.Configuration/PT.Links.env \
      --credentials /home/pawel/github/Home.Configuration/PTProjectsWeb.Firebase.ServiceAccount.json \
      --database links \
      --backup /tmp/links-neo4j-backup.json \
      --dry-run

  # Real migration:
  python3 scripts/migrate_neo4j_to_firestore.py \
      --env-file /home/pawel/github/Home.Configuration/PT.Links.env \
      --credentials /home/pawel/github/Home.Configuration/PTProjectsWeb.Firebase.ServiceAccount.json \
      --database links \
      --backup /tmp/links-neo4j-backup.json
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from Repositories.normalizers import (
    normalize_authors,
    normalize_bool,
    normalize_clicks,
    normalize_type,
)


def load_env_file(path):
    if not path or not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


def export_from_neo4j(uri, user, password):
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session(database="neo4j") as session:
            accounts = {}
            for rec in session.run("MATCH (a:account) RETURN id(a) AS id, properties(a) AS props"):
                aid = str(rec["id"])
                props = rec["props"] or {}
                accounts[aid] = {
                    "id": aid,
                    "login": props.get("login", ""),
                }

            all_nodes = {}
            for rec in session.run("MATCH (n:Node) RETURN id(n) AS id, properties(n) AS props"):
                nid = str(rec["id"])
                props = rec["props"] or {}
                all_nodes[nid] = {
                    "id": nid,
                    "name": props.get("name", ""),
                    "archived": normalize_bool(props.get("archived"), False),
                    "deleted": normalize_bool(props.get("deleted"), False),
                }

            all_links = {}
            for rec in session.run("MATCH (l:Link) RETURN id(l) AS id, properties(l) AS props"):
                lid = str(rec["id"])
                props = rec["props"] or {}
                url = props.get("url", "")
                all_links[lid] = {
                    "id": lid,
                    "name": props.get("name", ""),
                    "url": url,
                    "description": props.get("description", ""),
                    "authors": normalize_authors(props.get("authors")),
                    "type": normalize_type(props.get("type"), url),
                    "clicks": normalize_clicks(props.get("clicks")),
                    "deleted": normalize_bool(props.get("deleted"), False),
                }

            edges = []
            for rec in session.run(
                "MATCH (p)-[:CHILD]->(c) "
                "WHERE (p:account OR p:Node) AND (c:Node OR c:Link) "
                "RETURN id(p) AS parent_id, id(c) AS child_id, labels(c) AS child_labels"
            ):
                edges.append((str(rec["parent_id"]), str(rec["child_id"]), list(rec["child_labels"])))
    finally:
        driver.close()

    return build_firestore_records(accounts, all_nodes, all_links, edges)


def build_firestore_records(accounts, all_nodes, all_links, edges):
    """Map exported Neo4j nodes/links/edges into Firestore document records."""
    parent_by_child = {}
    multi_parent_warnings = []
    children_by_parent = {}

    for parent_id, child_id, _labels in edges:
        children_by_parent.setdefault(parent_id, []).append(child_id)
        if child_id in parent_by_child and parent_by_child[child_id] != parent_id:
            multi_parent_warnings.append((child_id, parent_by_child[child_id], parent_id))
        else:
            parent_by_child[child_id] = parent_id

    # BFS from each account to assign accountId and parentId
    account_for_entity = {}
    bfs_parent_for_entity = {}
    for acc_id in accounts:
        stack = [acc_id]
        visited = {acc_id}
        while stack:
            curr = stack.pop()
            for child_id in children_by_parent.get(curr, []):
                if child_id in visited:
                    continue
                visited.add(child_id)
                account_for_entity.setdefault(child_id, acc_id)
                bfs_parent_for_entity.setdefault(child_id, curr)
                if child_id in all_nodes:
                    stack.append(child_id)

    account_records = []
    for aid, acc in accounts.items():
        account_records.append(
            {
                "id": aid,
                "login": acc["login"],
                "treeVersion": 1,
            }
        )

    node_records = []
    orphan_nodes = []
    for nid, node in all_nodes.items():
        acc_id = account_for_entity.get(nid)
        parent_id = bfs_parent_for_entity.get(nid) or parent_by_child.get(nid)
        if not acc_id or not parent_id:
            orphan_nodes.append(nid)
            continue
        node_records.append(
            {
                "id": nid,
                "accountId": acc_id,
                "parentId": parent_id,
                "name": node["name"],
                "archived": bool(node["archived"]),
                "deleted": bool(node["deleted"]),
            }
        )

    link_records = []
    orphan_links = []
    for lid, link in all_links.items():
        acc_id = account_for_entity.get(lid)
        parent_id = bfs_parent_for_entity.get(lid) or parent_by_child.get(lid)
        if not acc_id or not parent_id:
            orphan_links.append(lid)
            continue
        link_records.append(
            {
                "id": lid,
                "accountId": acc_id,
                "parentId": parent_id,
                "name": link["name"],
                "url": link["url"],
                "description": link["description"],
                "authors": link["authors"],
                "type": link["type"],
                "clicks": link["clicks"],
                "deleted": bool(link["deleted"]),
            }
        )

    return {
        "accounts": account_records,
        "nodes": node_records,
        "links": link_records,
        "orphan_nodes": orphan_nodes,
        "orphan_links": orphan_links,
        "multi_parent_warnings": multi_parent_warnings,
    }


def write_to_firestore(payload, database_id, batch_size=450):
    import firebase_admin
    from firebase_admin import firestore

    if not firebase_admin._apps:
        firebase_admin.initialize_app()

    db = (
        firestore.client(database_id=database_id)
        if database_id and database_id != "(default)"
        else firestore.client()
    )
    now = firestore.SERVER_TIMESTAMP

    ops = []
    for acc in payload["accounts"]:
        ops.append(
            (
                db.collection("accounts").document(acc["id"]),
                {
                    "login": acc["login"],
                    "treeVersion": acc.get("treeVersion", 1),
                    "createdAt": now,
                },
            )
        )
    for node in payload["nodes"]:
        ops.append(
            (
                db.collection("nodes").document(node["id"]),
                {
                    "accountId": node["accountId"],
                    "parentId": node["parentId"],
                    "name": node["name"],
                    "archived": node["archived"],
                    "deleted": node["deleted"],
                    "createdAt": now,
                    "updatedAt": now,
                },
            )
        )
    for link in payload["links"]:
        ops.append(
            (
                db.collection("links").document(link["id"]),
                {
                    "accountId": link["accountId"],
                    "parentId": link["parentId"],
                    "name": link["name"],
                    "url": link["url"],
                    "description": link["description"],
                    "authors": link["authors"],
                    "type": link["type"],
                    "clicks": link["clicks"],
                    "deleted": link["deleted"],
                    "createdAt": now,
                    "updatedAt": now,
                },
            )
        )

    total = len(ops)
    for start in range(0, total, batch_size):
        chunk = ops[start : start + batch_size]
        batch = db.batch()
        for ref, doc in chunk:
            batch.set(ref, doc)
        batch.commit()
        print(f"Committed {min(start + batch_size, total)}/{total} documents to Firestore ({database_id})")


def main():
    parser = argparse.ArgumentParser(description="Migrate Neo4j Links data to Cloud Firestore.")
    parser.add_argument("--env-file", help="Path to PT.Links.env file with NEO4J_* variables")
    parser.add_argument("--credentials", help="Path to Firebase ServiceAccount JSON (sets GOOGLE_APPLICATION_CREDENTIALS)")
    parser.add_argument("--database", default=None, help="Firestore database ID (default: FIRESTORE_DATABASE or 'links')")
    parser.add_argument("--backup", help="Optional path to save full JSON export before writing to Firestore")
    parser.add_argument("--dry-run", action="store_true", help="Export and validate only; do not write to Firestore")
    args = parser.parse_args()

    if args.env_file:
        load_env_file(args.env_file)
    if args.credentials:
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = args.credentials

    database_id = args.database or os.getenv("FIRESTORE_DATABASE", "links")
    uri = os.getenv("NEO4J_URI", "neo4j://192.168.0.41")
    user = os.getenv("NEO4J_USERNAME", "neo4j")
    password = os.getenv("NEO4J_PASSWORD")
    if not password:
        print("ERROR: NEO4J_PASSWORD is not set.", file=sys.stderr)
        sys.exit(1)

    print(f"Exporting from Neo4j ({uri})...")
    payload = export_from_neo4j(uri, user, password)

    print(
        f"Exported: {len(payload['accounts'])} accounts, "
        f"{len(payload['nodes'])} nodes, "
        f"{len(payload['links'])} links."
    )
    if payload["orphan_nodes"] or payload["orphan_links"]:
        print(
            f"WARNING: Skipped orphans not attached to any account: "
            f"{len(payload['orphan_nodes'])} nodes, {len(payload['orphan_links'])} links."
        )
    if payload["multi_parent_warnings"]:
        print(
            f"WARNING: {len(payload['multi_parent_warnings'])} entities had multiple parents in Neo4j "
            f"(first reachable parent was used)."
        )

    if args.backup:
        backup_doc = {
            "exportedAt": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        with open(args.backup, "w", encoding="utf-8") as f:
            json.dump(backup_doc, f, indent=2, ensure_ascii=False)
        print(f"Backup written to {args.backup}")

    if args.dry_run:
        print("Dry-run enabled; skipping Firestore writes.")
        return

    print(f"Writing to Firestore database '{database_id}'...")
    write_to_firestore(payload, database_id)
    print("Migration completed successfully.")


if __name__ == "__main__":
    main()
