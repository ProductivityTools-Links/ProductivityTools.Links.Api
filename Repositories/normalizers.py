import re


def normalize_authors(authors):
    if not authors:
        return []
    raw_items = authors if isinstance(authors, (list, tuple)) else [authors]
    normalized = []
    seen = set()
    for item in raw_items:
        if item is None:
            continue
        for part in re.split(r'[,;\n]+', str(item)):
            cleaned = part.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
    return normalized


def infer_type_from_url(url):
    if not url or not isinstance(url, str):
        return None
    lower = url.lower()
    if "docs.google.com/document" in lower:
        return "Document"
    if "docs.google.com/presentation" in lower:
        return "Slides"
    if "docs.google.com/spreadsheets" in lower:
        return "Sheets"
    if "docs.google.com/drawings" in lower:
        return "Drawing"
    if "drive.google.com/file" in lower:
        return "File"
    return None


def normalize_type(link_type, url=None):
    if link_type:
        cleaned = str(link_type).strip().lower()
        type_map = {
            "document": "Document",
            "slides": "Slides",
            "sheets": "Sheets",
            "drawing": "Drawing",
            "page": "Page",
            "file": "File",
            "plik": "File",
            "application": "Application",
            "app": "Application",
        }
        if cleaned in type_map:
            return type_map[cleaned]
    inferred = infer_type_from_url(url)
    if inferred:
        return inferred
    return "Undefined"


def normalize_clicks(clicks):
    if clicks is None:
        return 0
    try:
        return max(0, int(clicks))
    except (ValueError, TypeError):
        return 0


def normalize_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "", "none", "no")
    return bool(value)


def assemble_tree(account_doc, node_docs, link_docs, include_archived=False):
    """Assemble the Neo4j apoc.convert.toTree-compatible JSON tree from flat docs.

    account_doc: dict with {'id', 'login'}
    node_docs: iterable of dicts with {'id', 'parentId', 'name', 'archived', 'deleted'}
    link_docs: iterable of dicts with {'id', 'parentId', 'name', 'url', 'description', 'authors', 'type', 'clicks', 'deleted'}
    """
    account_id = str(account_doc["id"])
    nodes_by_parent = {}
    links_by_parent = {}

    for node in node_docs:
        if normalize_bool(node.get("deleted"), False):
            continue
        archived = normalize_bool(node.get("archived"), False)
        if not include_archived and archived:
            continue
        parent_id = str(node.get("parentId", ""))
        if not parent_id:
            continue
        nodes_by_parent.setdefault(parent_id, []).append(node)

    for link in link_docs:
        if normalize_bool(link.get("deleted"), False):
            continue
        parent_id = str(link.get("parentId", ""))
        if not parent_id:
            continue
        links_by_parent.setdefault(parent_id, []).append(link)

    def build_children(parent_id, visited):
        children = []
        for child_node in nodes_by_parent.get(parent_id, []):
            cid = str(child_node["id"])
            if cid in visited:
                continue
            visited.add(cid)
            sub_children = build_children(cid, visited)
            node_payload = {
                "_id": cid,
                "_type": "Node",
                "name": child_node.get("name", ""),
                "archived": normalize_bool(child_node.get("archived"), False),
            }
            if sub_children:
                node_payload["child"] = sub_children
            children.append(node_payload)

        for child_link in links_by_parent.get(parent_id, []):
            lid = str(child_link["id"])
            url = child_link.get("url", "")
            link_payload = {
                "_id": lid,
                "_type": "Link",
                "name": child_link.get("name", ""),
                "url": url,
                "description": child_link.get("description", ""),
                "authors": normalize_authors(child_link.get("authors")),
                "type": normalize_type(child_link.get("type"), url),
                "clicks": normalize_clicks(child_link.get("clicks")),
            }
            children.append(link_payload)

        return children

    visited = {account_id}
    root_children = build_children(account_id, visited)
    return {
        "_id": account_id,
        "_type": "account",
        "login": account_doc.get("login", ""),
        "child": root_children,
    }
