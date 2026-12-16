#!/usr/bin/env python3
"""Verify 1:1 tree parity between Neo4j and Firestore ('links' database).

Usage:
  python3 scripts/verify_migration.py \
      --env-file /home/pawel/github/Home.Configuration/PT.Links.env \
      --credentials /home/pawel/github/Home.Configuration/PTProjectsWeb.Firebase.ServiceAccount.json \
      --database links
"""

import argparse
import difflib
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from Repositories.firestore_repository import FirestoreRepository
from Repositories.neo4j_repository import Neo4jRepository
from Repositories.normalizers import normalize_authors, normalize_bool, normalize_clicks, normalize_type
from scripts.migrate_neo4j_to_firestore import load_env_file


def canonicalize_tree(node):
    """Normalize a tree dict from either backend for deterministic 1:1 comparison."""
    if not isinstance(node, dict) or not node:
        return {}

    node_type = node.get("_type")
    out = {
        "_id": str(node.get("_id", "")),
        "_type": node_type,
    }

    if node_type == "account":
        out["login"] = node.get("login", "")
    elif node_type == "Node":
        out["name"] = node.get("name", "")
        out["archived"] = normalize_bool(node.get("archived"), False)
    elif node_type == "Link":
        url = node.get("url", "")
        out["name"] = node.get("name", "")
        out["url"] = url
        out["description"] = node.get("description", "")
        out["authors"] = normalize_authors(node.get("authors"))
        out["type"] = normalize_type(node.get("type"), url)
        out["clicks"] = normalize_clicks(node.get("clicks"))

    raw_children = node.get("child") or []
    children = [canonicalize_tree(c) for c in raw_children if isinstance(c, dict)]
    children.sort(key=lambda item: (str(item.get("_type", "")), str(item.get("_id", ""))))
    if node_type == "account" or children:
        out["child"] = children
    return out


def count_tree(node):
    if not isinstance(node, dict) or not node:
        return 0, 0
    nodes_count = 1 if node.get("_type") == "Node" else 0
    links_count = 1 if node.get("_type") == "Link" else 0
    for child in node.get("child") or []:
        cn, cl = count_tree(child)
        nodes_count += cn
        links_count += cl
    return nodes_count, links_count


def main():
    parser = argparse.ArgumentParser(description="Verify 1:1 parity between Neo4j and Firestore.")
    parser.add_argument("--env-file", help="Path to PT.Links.env file")
    parser.add_argument("--credentials", help="Path to Firebase ServiceAccount JSON")
    parser.add_argument("--database", default=None, help="Firestore database ID (default: FIRESTORE_DATABASE or 'links')")
    args = parser.parse_args()

    if args.env_file:
        load_env_file(args.env_file)
    if args.credentials:
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = args.credentials

    database_id = args.database or os.getenv("FIRESTORE_DATABASE", "links")

    neo4j_repo = Neo4jRepository()
    firestore_repo = FirestoreRepository(database_id=database_id)

    neo_accounts = sorted(a.login for a in neo4j_repo.get_account_list())
    fs_accounts = sorted(a.login for a in firestore_repo.get_account_list())

    if neo_accounts != fs_accounts:
        print(f"MISMATCH in accounts!\n  Neo4j:     {neo_accounts}\n  Firestore: {fs_accounts}")
        sys.exit(1)

    print(f"Accounts match ({len(neo_accounts)}): {neo_accounts}")
    mismatches = 0

    for login in neo_accounts:
        for include_archived in (False, True):
            neo_tree = canonicalize_tree(neo4j_repo.get_tree_links(login, include_archived=include_archived))
            fs_tree = canonicalize_tree(firestore_repo.get_tree_links(login, include_archived=include_archived))

            neo_n, neo_l = count_tree(neo_tree)
            fs_n, fs_l = count_tree(fs_tree)
            label = f"{login} (include_archived={include_archived})"

            if neo_tree == fs_tree:
                print(f"OK   {label}: {fs_n} nodes, {fs_l} links — 100% identical")
            else:
                mismatches += 1
                print(
                    f"DIFF {label}: Neo4j=({neo_n} nodes, {neo_l} links) vs "
                    f"Firestore=({fs_n} nodes, {fs_l} links)"
                )
                neo_json = json.dumps(neo_tree, indent=2, sort_keys=True, ensure_ascii=False).splitlines()
                fs_json = json.dumps(fs_tree, indent=2, sort_keys=True, ensure_ascii=False).splitlines()
                diff = list(difflib.unified_diff(neo_json, fs_json, fromfile="neo4j", tofile="firestore", lineterm=""))
                for line in diff[:80]:
                    print("  " + line)
                if len(diff) > 80:
                    print(f"  ... ({len(diff) - 80} more diff lines)")

    if mismatches:
        print(f"\nVerification FAILED with {mismatches} mismatch(es).")
        sys.exit(1)

    print("\nVerification PASSED: Neo4j and Firestore are 100% identical!")


if __name__ == "__main__":
    main()
