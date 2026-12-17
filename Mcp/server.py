from Mcp.tools import LinksMcpTools, McpToolError

SERVER_INFO = {"name": "PTLinks", "version": "1.0.0"}
SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-06-18"


def _jsonrpc_result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id, code, message, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


class StatelessMcpServer:
    """Stateless MCP Streamable HTTP JSON-RPC 2.0 dispatcher."""

    def __init__(self, repo):
        self._tools = LinksMcpTools(repo)

    def handle_payload(self, payload, user_ctx):
        """Process a decoded JSON-RPC payload (dict or batch list).

        Returns (response_payload_or_None, http_status).
        Notifications yield (None, 202).
        """
        if isinstance(payload, list):
            if not payload:
                return _jsonrpc_error(None, -32600, "Invalid Request: empty batch"), 400
            responses = []
            for item in payload:
                resp = self._handle_single(item, user_ctx)
                if resp is not None:
                    responses.append(resp)
            if not responses:
                return None, 202
            return responses, 200

        if not isinstance(payload, dict):
            return _jsonrpc_error(None, -32600, "Invalid Request"), 400

        resp = self._handle_single(payload, user_ctx)
        if resp is None:
            return None, 202
        return resp, 200

    def _handle_single(self, message, user_ctx):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid Request")

        method = message.get("method")
        if not isinstance(method, str) or not method:
            return _jsonrpc_error(message.get("id"), -32600, "Invalid Request: missing method")

        is_notification = "id" not in message
        req_id = message.get("id")
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        if method == "notifications/initialized" or method.startswith("notifications/"):
            return None

        if method == "initialize":
            requested_version = params.get("protocolVersion")
            negotiated = (
                requested_version
                if requested_version in SUPPORTED_PROTOCOL_VERSIONS
                else DEFAULT_PROTOCOL_VERSION
            )
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": self._tools.list_tool_definitions()})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(tool_name, str) or not tool_name:
                return _jsonrpc_error(req_id, -32602, "Invalid params: 'name' is required")
            try:
                text = self._tools.call_tool(tool_name, arguments, user_ctx)
                return _jsonrpc_result(
                    req_id,
                    {"content": [{"type": "text", "text": text}], "isError": False},
                )
            except McpToolError as exc:
                return _jsonrpc_result(
                    req_id,
                    {"content": [{"type": "text", "text": str(exc)}], "isError": True},
                )
            except Exception as exc:
                return _jsonrpc_result(
                    req_id,
                    {"content": [{"type": "text", "text": f"Tool execution error: {exc}"}], "isError": True},
                )

        if method == "resources/list":
            return _jsonrpc_result(req_id, {"resources": []})

        if method == "prompts/list":
            return _jsonrpc_result(req_id, {"prompts": []})

        if is_notification:
            return None
        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")
