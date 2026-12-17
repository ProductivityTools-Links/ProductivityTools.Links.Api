import json
import os
import unicodedata

from OAuth import SCOPE_READ, SCOPE_WRITE
from Repositories.normalizers import normalize_authors, normalize_bool, normalize_clicks, normalize_type

VALID_LINK_TYPES = [
    "Undefined",
    "Document",
    "Slides",
    "Sheets",
    "Drawing",
    "Page",
    "File",
    "Application",
]


def _fold_text(value: str) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(value))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.lower()


def _to_json(payload) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False)


class McpToolError(Exception):
    pass


class McpScopeError(McpToolError):
    pass


class McpUserContext:
    def __init__(self, email: str, scopes):
        self.email = email
        self.scopes = set(scopes or ())

    def ensure_scope(self, required_scope: str):
        if required_scope and required_scope not in self.scopes:
            raise McpScopeError(f"Missing required OAuth scope '{required_scope}'.")


class LinksMcpTools:
    """MCP tools for ProductivityTools.Links (mirrors PTJournal's ptjournal_* conventions)."""

    def __init__(self, repo):
        self._repo = repo

    def list_tool_definitions(self):
        return [
            {
                "name": "ptlinks_list_accounts",
                "description": "Lists available PTLinks accounts (IDs and login emails).",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_get_tree",
                "description": "Returns the PTLinks folder tree hierarchy (with folder IDs, names, paths, archived flags, and link counts; without dumping individual links). Call this first to discover nodeId/parentId values.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "login": {"type": "string", "description": "Optional account login email. Defaults to MCP_DEFAULT_ACCOUNT, the authenticated user, or the first account."},
                        "includeArchived": {"type": "boolean", "description": "Whether to include archived folders (default: false).", "default": False},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_search_links",
                "description": "Full-text search across PTLinks bookmarks (diacritic- and case-insensitive). Matches link name, URL, description, authors, type, and folder path. Space-separated keywords in query must all match.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search keywords (all must match). Optional when filtering only by author or type."},
                        "nodeId": {"type": "string", "description": "Optional folder/account ID to restrict search to a subtree."},
                        "author": {"type": "string", "description": "Optional author name filter (case-insensitive substring or exact match)."},
                        "type": {"type": "string", "enum": VALID_LINK_TYPES, "description": "Optional link type filter."},
                        "login": {"type": "string", "description": "Optional account login email."},
                        "includeArchived": {"type": "boolean", "description": "Whether to search inside archived folders (default: false).", "default": False},
                        "skip": {"type": "integer", "minimum": 0, "default": 0, "description": "Pagination offset (default: 0)."},
                        "take": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25, "description": "Max results to return, 1-100 (default: 25)."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_list_links",
                "description": "Lists links inside a specific PTLinks folder (or account root if nodeId is omitted), sorted by click count descending.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "nodeId": {"type": "string", "description": "Folder nodeId from ptlinks_get_tree (omit to start from the account root)."},
                        "drillDown": {"type": "boolean", "description": "Whether to include links from nested subfolders (default: false).", "default": False},
                        "author": {"type": "string", "description": "Optional exact author filter (case-insensitive)."},
                        "type": {"type": "string", "enum": VALID_LINK_TYPES, "description": "Optional link type filter."},
                        "login": {"type": "string", "description": "Optional account login email."},
                        "includeArchived": {"type": "boolean", "description": "Whether to include archived folders (default: false).", "default": False},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50, "description": "Maximum number of links to return, 1-200 (default: 50)."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_list_authors",
                "description": "Lists unique authors and their link counts across the account or within a specific folder subtree.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "nodeId": {"type": "string", "description": "Optional folder nodeId to restrict counting to a subtree."},
                        "login": {"type": "string", "description": "Optional account login email."},
                        "includeArchived": {"type": "boolean", "default": False, "description": "Whether to include links in archived folders (default: false)."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_create_link",
                "description": "Creates a new bookmark link inside the specified PTLinks folder (or account root).",
                "inputSchema": {
                    "type": "object",
                    "required": ["parentId", "name", "url"],
                    "properties": {
                        "parentId": {"type": "string", "description": "Target folder nodeId (or account root ID) from ptlinks_get_tree."},
                        "name": {"type": "string", "description": "Display title of the link."},
                        "url": {"type": "string", "description": "Target URL."},
                        "description": {"type": "string", "default": "", "description": "Optional short description."},
                        "authors": {"type": "array", "items": {"type": "string"}, "description": "Optional list of author names/handles (e.g. [\"pwujczyk\"])."},
                        "type": {"type": "string", "enum": VALID_LINK_TYPES, "description": "Optional link type. If omitted or Undefined, Google Docs/Slides/Sheets/Drawings/Drive file URLs are auto-detected."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
            {
                "name": "ptlinks_update_link",
                "description": "Updates an existing PTLinks link by linkId. Only supplied fields are changed; omitted fields keep their existing values.",
                "inputSchema": {
                    "type": "object",
                    "required": ["linkId"],
                    "properties": {
                        "linkId": {"type": "string", "description": "ID of the link to update."},
                        "name": {"type": "string", "description": "Updated title."},
                        "url": {"type": "string", "description": "Updated URL."},
                        "description": {"type": "string", "description": "Updated description."},
                        "authors": {"type": "array", "items": {"type": "string"}, "description": "Updated list of authors (replaces existing list)."},
                        "type": {"type": "string", "enum": VALID_LINK_TYPES, "description": "Updated link type."},
                        "parentId": {"type": "string", "description": "Optional new folder nodeId to move the link to."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True},
            },
            {
                "name": "ptlinks_delete_link",
                "description": "Soft-deletes a PTLinks link by linkId.",
                "inputSchema": {
                    "type": "object",
                    "required": ["linkId"],
                    "properties": {
                        "linkId": {"type": "string", "description": "ID of the link to delete."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True},
            },
            {
                "name": "ptlinks_create_folder",
                "description": "Creates a new child folder under an existing PTLinks folder or account root.",
                "inputSchema": {
                    "type": "object",
                    "required": ["parentId", "name"],
                    "properties": {
                        "parentId": {"type": "string", "description": "Parent folder nodeId (or account root ID) from ptlinks_get_tree."},
                        "name": {"type": "string", "description": "Name of the new folder."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
            {
                "name": "ptlinks_rename_folder",
                "description": "Renames an existing PTLinks folder.",
                "inputSchema": {
                    "type": "object",
                    "required": ["nodeId", "name"],
                    "properties": {
                        "nodeId": {"type": "string", "description": "Folder nodeId to rename."},
                        "name": {"type": "string", "description": "New folder name."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_move_item",
                "description": "Moves a link or folder into another folder (or account root). Rejects invalid targets and cycles.",
                "inputSchema": {
                    "type": "object",
                    "required": ["itemId", "targetParentId"],
                    "properties": {
                        "itemId": {"type": "string", "description": "ID of the link or folder to move."},
                        "targetParentId": {"type": "string", "description": "Destination folder nodeId or account root ID."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_set_folder_archived",
                "description": "Archives or unarchives a PTLinks folder.",
                "inputSchema": {
                    "type": "object",
                    "required": ["nodeId", "archived"],
                    "properties": {
                        "nodeId": {"type": "string", "description": "Folder nodeId."},
                        "archived": {"type": "boolean", "description": "true to archive, false to unarchive."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "ptlinks_delete_folder",
                "description": "Soft-deletes a PTLinks folder by nodeId (hides the folder and its subtree).",
                "inputSchema": {
                    "type": "object",
                    "required": ["nodeId"],
                    "properties": {
                        "nodeId": {"type": "string", "description": "Folder nodeId to delete."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True},
            },
        ]

    def call_tool(self, name: str, arguments: dict, user_ctx: McpUserContext) -> str:
        args = arguments if isinstance(arguments, dict) else {}
        handlers = {
            "ptlinks_list_accounts": self._list_accounts,
            "ptlinks_get_tree": self._get_tree,
            "ptlinks_search_links": self._search_links,
            "ptlinks_list_links": self._list_links,
            "ptlinks_list_authors": self._list_authors,
            "ptlinks_create_link": self._create_link,
            "ptlinks_update_link": self._update_link,
            "ptlinks_delete_link": self._delete_link,
            "ptlinks_create_folder": self._create_folder,
            "ptlinks_rename_folder": self._rename_folder,
            "ptlinks_move_item": self._move_item,
            "ptlinks_set_folder_archived": self._set_folder_archived,
            "ptlinks_delete_folder": self._delete_folder,
        }
        handler = handlers.get(name)
        if handler is None:
            raise McpToolError(f"Unknown tool '{name}'.")
        return handler(args, user_ctx)

    # --- Helpers ---
    def _resolve_login(self, requested_login, user_ctx: McpUserContext) -> str:
        if requested_login and str(requested_login).strip():
            return str(requested_login).strip()

        env_default = os.getenv("MCP_DEFAULT_ACCOUNT", "").strip()
        accounts = self._repo.get_account_list()
        logins = [a.login for a in accounts if getattr(a, "login", None)]

        if env_default and env_default in logins:
            return env_default
        if user_ctx.email:
            for lg in logins:
                if lg.lower() == user_ctx.email.lower():
                    return lg
        if logins:
            return logins[0]
        if env_default:
            return env_default
        if user_ctx.email:
            return user_ctx.email
        raise McpToolError("No PTLinks account found. Pass 'login' explicitly or create an account first.")

    def _get_account_tree(self, requested_login, include_archived: bool, user_ctx: McpUserContext):
        login = self._resolve_login(requested_login, user_ctx)
        tree = self._repo.get_tree_links(login, include_archived=bool(include_archived))
        if not isinstance(tree, dict) or not tree or "_id" not in tree:
            raise McpToolError(f"Account '{login}' was not found.")
        return login, tree

    @staticmethod
    def _find_subtree(tree, node_id):
        target = str(node_id)
        if str(tree.get("_id")) == target:
            label = tree.get("name") or tree.get("login") or ""
            return tree, label
        stack = [(tree, tree.get("name") or tree.get("login") or "")]
        while stack:
            curr, curr_path = stack.pop()
            for child in curr.get("child") or []:
                if child.get("_type") != "Node":
                    continue
                child_name = child.get("name") or ""
                child_path = f"{curr_path}/{child_name}" if curr_path else child_name
                if str(child.get("_id")) == target:
                    return child, child_path
                stack.append((child, child_path))
        return None, None

    @staticmethod
    def _flatten_links(root, root_path: str, drill_down: bool = True):
        items = []

        def walk(curr, curr_path: str, is_root: bool):
            curr_id = str(curr.get("_id", ""))
            for child in curr.get("child") or []:
                ctype = child.get("_type")
                if ctype == "Link":
                    items.append(
                        {
                            "id": str(child.get("_id", "")),
                            "parentId": curr_id,
                            "path": curr_path,
                            "name": child.get("name", ""),
                            "url": child.get("url", ""),
                            "description": child.get("description", ""),
                            "authors": normalize_authors(child.get("authors")),
                            "type": normalize_type(child.get("type"), child.get("url")),
                            "clicks": normalize_clicks(child.get("clicks")),
                        }
                    )
                elif ctype == "Node" and (drill_down or not is_root):
                    if not drill_down:
                        continue
                    cname = child.get("name") or ""
                    cpath = f"{curr_path}/{cname}" if curr_path else cname
                    walk(child, cpath, False)

        walk(root, root_path, True)
        return items

    @staticmethod
    def _project_folder_tree(node, parent_path: str = ""):
        is_account = node.get("_type") == "account"
        name = node.get("login") if is_account else node.get("name", "")
        path = name if not parent_path else f"{parent_path}/{name}"

        direct_links = 0
        total_links = 0
        child_folders = []
        for child in node.get("child") or []:
            ctype = child.get("_type")
            if ctype == "Link":
                direct_links += 1
                total_links += 1
            elif ctype == "Node":
                projected = LinksMcpTools._project_folder_tree(child, path)
                child_folders.append(projected)
                total_links += projected["totalLinks"]

        child_folders.sort(key=lambda f: (f.get("name") or "").lower())
        result = {
            "id": str(node.get("_id", "")),
            "type": "account" if is_account else "Node",
            "name": name,
            "path": path,
            "directLinks": direct_links,
            "totalLinks": total_links,
        }
        if not is_account and normalize_bool(node.get("archived"), False):
            result["archived"] = True
        if child_folders:
            result["children"] = child_folders
        return result

    # --- Tool Implementations ---
    def _list_accounts(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_READ)
        accounts = self._repo.get_account_list()
        return _to_json(
            {
                "count": len(accounts),
                "accounts": [
                    {"id": str(a.id), "login": a.login}
                    for a in accounts
                    if getattr(a, "login", None)
                ],
            }
        )

    def _get_tree(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_READ)
        include_archived = bool(args.get("includeArchived", False))
        login, tree = self._get_account_tree(args.get("login"), include_archived, user_ctx)
        projected = self._project_folder_tree(tree)
        return _to_json({"login": login, "includeArchived": include_archived, "tree": projected})

    def _search_links(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_READ)
        query = (args.get("query") or "").strip()
        author_filter = (args.get("author") or "").strip()
        type_filter = (args.get("type") or "").strip()
        node_id = args.get("nodeId")
        include_archived = bool(args.get("includeArchived", False))
        skip = max(0, int(args.get("skip", 0) or 0))
        take_raw = int(args.get("take", 25) or 25)
        take = max(1, min(100, take_raw))

        login, tree = self._get_account_tree(args.get("login"), include_archived, user_ctx)
        if node_id:
            start_node, start_path = self._find_subtree(tree, node_id)
            if start_node is None:
                raise McpToolError(f"Folder '{node_id}' was not found in account '{login}'.")
        else:
            start_node = tree
            start_path = tree.get("login") or login

        all_links = self._flatten_links(start_node, start_path, drill_down=True)

        keywords = [_fold_text(k) for k in query.split() if k.strip()] if query else []
        folded_author = _fold_text(author_filter) if author_filter else ""
        folded_type = type_filter.lower() if type_filter else ""

        matched = []
        for link in all_links:
            if folded_type and (link["type"] or "").lower() != folded_type:
                continue
            if folded_author:
                if not any(folded_author in _fold_text(a) for a in link["authors"]):
                    continue
            if keywords:
                haystack = _fold_text(
                    " ".join(
                        [
                            link["name"],
                            link["url"],
                            link["description"],
                            link["path"],
                            link["type"],
                            " ".join(link["authors"]),
                        ]
                    )
                )
                if not all(kw in haystack for kw in keywords):
                    continue
            matched.append(link)

        matched.sort(key=lambda item: (-item["clicks"], (item["name"] or "").lower()))
        total = len(matched)
        page = matched[skip : skip + take]
        return _to_json(
            {
                "login": login,
                "query": query or None,
                "totalCount": total,
                "skip": skip,
                "take": take,
                "hasMore": skip + len(page) < total,
                "links": page,
            }
        )

    def _list_links(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_READ)
        node_id = args.get("nodeId")
        drill_down = bool(args.get("drillDown", False))
        author_filter = (args.get("author") or "").strip().lower()
        type_filter = (args.get("type") or "").strip().lower()
        include_archived = bool(args.get("includeArchived", False))
        limit_raw = int(args.get("limit", 50) or 50)
        limit = max(1, min(200, limit_raw))

        login, tree = self._get_account_tree(args.get("login"), include_archived, user_ctx)
        if node_id:
            start_node, start_path = self._find_subtree(tree, node_id)
            if start_node is None:
                raise McpToolError(f"Folder '{node_id}' was not found in account '{login}'.")
        else:
            start_node = tree
            start_path = tree.get("login") or login

        links = self._flatten_links(start_node, start_path, drill_down=drill_down)
        if author_filter:
            links = [l for l in links if any(a.lower() == author_filter for a in l["authors"])]
        if type_filter:
            links = [l for l in links if (l["type"] or "").lower() == type_filter]

        links.sort(key=lambda item: (-item["clicks"], (item["name"] or "").lower()))
        total = len(links)
        sliced = links[:limit]
        return _to_json(
            {
                "login": login,
                "nodeId": str(start_node.get("_id", "")),
                "path": start_path,
                "drillDown": drill_down,
                "totalCount": total,
                "count": len(sliced),
                "links": sliced,
            }
        )

    def _list_authors(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_READ)
        node_id = args.get("nodeId")
        include_archived = bool(args.get("includeArchived", False))
        login, tree = self._get_account_tree(args.get("login"), include_archived, user_ctx)
        if node_id:
            start_node, start_path = self._find_subtree(tree, node_id)
            if start_node is None:
                raise McpToolError(f"Folder '{node_id}' was not found in account '{login}'.")
        else:
            start_node = tree
            start_path = tree.get("login") or login

        links = self._flatten_links(start_node, start_path, drill_down=True)
        counts = {}
        display_names = {}
        for link in links:
            for author in link["authors"]:
                key = author.lower()
                display_names.setdefault(key, author)
                counts[key] = counts.get(key, 0) + 1

        authors = [
            {"author": display_names[k], "count": counts[k]}
            for k in sorted(counts.keys(), key=lambda x: (-counts[x], display_names[x].lower()))
        ]
        return _to_json(
            {"login": login, "path": start_path, "count": len(authors), "authors": authors}
        )

    def _create_link(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        parent_id = str(args.get("parentId") or "").strip()
        name = str(args.get("name") or "").strip()
        url = str(args.get("url") or "").strip()
        description = str(args.get("description") or "")
        authors = normalize_authors(args.get("authors"))
        link_type = normalize_type(args.get("type"), url)

        if not parent_id:
            raise McpToolError("parentId is required.")
        if not name:
            raise McpToolError("name is required.")
        if not url:
            raise McpToolError("url is required.")

        try:
            created_id = self._repo.create_link(
                parent_id, name, url, description, authors, link_type
            )
        except ValueError as exc:
            raise McpToolError(str(exc)) from exc

        return _to_json(
            {
                "id": str(created_id),
                "parentId": parent_id,
                "name": name,
                "url": url,
                "description": description,
                "authors": authors,
                "type": link_type,
                "clicks": 0,
            }
        )

    def _update_link(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        link_id = str(args.get("linkId") or "").strip()
        if not link_id:
            raise McpToolError("linkId is required.")

        existing = self._repo.get_link_by_id(link_id)
        if existing is None:
            raise McpToolError(f"Link '{link_id}' was not found.")

        name = str(args["name"]).strip() if "name" in args and args["name"] is not None else existing["name"]
        url = str(args["url"]).strip() if "url" in args and args["url"] is not None else existing["url"]
        description = str(args["description"]) if "description" in args and args["description"] is not None else existing["description"]
        authors = normalize_authors(args["authors"]) if "authors" in args and args["authors"] is not None else existing["authors"]
        link_type = normalize_type(args["type"], url) if "type" in args and args["type"] is not None else normalize_type(existing["type"], url)

        self._repo.update_link(link_id, name, url, description, authors, link_type)

        parent_id = existing["parentId"]
        if "parentId" in args and args["parentId"] is not None:
            new_parent = str(args["parentId"]).strip()
            if new_parent and new_parent != parent_id:
                moved = self._repo.move_relation(new_parent, link_id)
                if not moved:
                    raise McpToolError(f"Failed to move link '{link_id}' to parent '{new_parent}'.")
                parent_id = new_parent

        return _to_json(
            {
                "id": link_id,
                "parentId": parent_id,
                "name": name,
                "url": url,
                "description": description,
                "authors": authors,
                "type": link_type,
                "updated": True,
            }
        )

    def _delete_link(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        link_id = str(args.get("linkId") or "").strip()
        if not link_id:
            raise McpToolError("linkId is required.")
        res = self._repo.delete_link(link_id)
        if res is None:
            raise McpToolError(f"Link '{link_id}' was not found.")
        return _to_json({"id": link_id, "deleted": True})

    def _create_folder(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        parent_id = str(args.get("parentId") or "").strip()
        name = str(args.get("name") or "").strip()
        if not parent_id:
            raise McpToolError("parentId is required.")
        if not name:
            raise McpToolError("name is required.")
        try:
            created_id = self._repo.create_node(parent_id, name)
        except ValueError as exc:
            raise McpToolError(str(exc)) from exc
        return _to_json({"id": str(created_id), "parentId": parent_id, "name": name})

    def _rename_folder(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        node_id = str(args.get("nodeId") or "").strip()
        name = str(args.get("name") or "").strip()
        if not node_id:
            raise McpToolError("nodeId is required.")
        if not name:
            raise McpToolError("name is required.")
        res = self._repo.update_node(node_id, name)
        if res is None:
            raise McpToolError(f"Folder '{node_id}' was not found.")
        return _to_json({"id": node_id, "name": name, "renamed": True})

    def _move_item(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        item_id = str(args.get("itemId") or "").strip()
        target_parent_id = str(args.get("targetParentId") or "").strip()
        if not item_id or not target_parent_id:
            raise McpToolError("itemId and targetParentId are required.")
        if item_id == target_parent_id:
            raise McpToolError("Cannot move an item into itself.")
        moved = self._repo.move_relation(target_parent_id, item_id)
        if not moved:
            raise McpToolError(
                "Invalid move target (target missing, deleted, or descendant of source)."
            )
        return _to_json({"itemId": item_id, "targetParentId": target_parent_id, "moved": True})

    def _set_folder_archived(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        node_id = str(args.get("nodeId") or "").strip()
        archived = bool(args.get("archived", False))
        if not node_id:
            raise McpToolError("nodeId is required.")
        res = self._repo.archive_node(node_id) if archived else self._repo.unarchive_node(node_id)
        if res is None:
            raise McpToolError(f"Folder '{node_id}' was not found.")
        return _to_json({"id": node_id, "archived": archived})

    def _delete_folder(self, args, user_ctx: McpUserContext):
        user_ctx.ensure_scope(SCOPE_WRITE)
        node_id = str(args.get("nodeId") or "").strip()
        if not node_id:
            raise McpToolError("nodeId is required.")
        res = self._repo.delete_node(node_id)
        if res is None:
            raise McpToolError(f"Folder '{node_id}' was not found.")
        return _to_json({"id": node_id, "deleted": True})
