import json
import os

from flask import Response, request
from flask.views import MethodView

from Mcp.server import StatelessMcpServer
from Mcp.tools import McpUserContext
from OAuth import DEFAULT_SCOPE
from OAuth.runtime import get_oauth_service
from Repositories import get_repository


def _get_request_origin() -> str:
    return request.host_url.rstrip("/")


def _is_anonymous_allowed() -> bool:
    return os.getenv("MCP_ALLOW_ANONYMOUS", "false").strip().lower() in ("true", "1", "yes")


def _extract_bearer_token() -> str:
    auth_header = (
        request.headers.get("Authorization")
        or request.headers.environ.get("HTTP_AUTHORIZATION")
        or ""
    ).strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return ""


class McpResource(MethodView):
    """Stateless MCP Streamable HTTP endpoint (/mcp)."""

    def post(self):
        svc = get_oauth_service()
        origin = _get_request_origin()
        user_ctx = self._authenticate(svc, origin)
        if user_ctx is None:
            issuer = svc.get_issuer(origin)
            metadata_url = f"{issuer}/.well-known/oauth-protected-resource"
            resp = Response("", status=401)
            resp.headers["WWW-Authenticate"] = (
                f'Bearer resource_metadata="{metadata_url}", scope="{DEFAULT_SCOPE}"'
            )
            return resp

        try:
            payload = request.get_json(force=True, silent=False)
        except Exception:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            return Response(json.dumps(err), status=400, mimetype="application/json")

        server = StatelessMcpServer(get_repository())
        response_payload, status = server.handle_payload(payload, user_ctx)
        if response_payload is None:
            return Response("", status=status)

        return Response(
            json.dumps(response_payload, ensure_ascii=False),
            status=status,
            mimetype="application/json",
        )

    def get(self):
        resp = Response("Method Not Allowed (stateless MCP transport)", status=405)
        resp.headers["Allow"] = "POST, DELETE, OPTIONS"
        return resp

    def delete(self):
        return Response("", status=204)

    @staticmethod
    def _authenticate(svc, origin):
        token = _extract_bearer_token()
        if token and token.lower() not in ("null", "undefined"):
            claims = svc.verify_access_token(token, fallback_origin=origin)
            if claims is not None:
                email = (claims.get("email") or claims.get("sub") or "").strip().lower()
                raw_scope = claims.get("scope") or claims.get("scp") or ""
                scopes = set(str(raw_scope).split())
                return McpUserContext(email=email, scopes=scopes)
            return None

        if _is_anonymous_allowed():
            default_email = os.getenv("MCP_DEFAULT_USER_EMAIL", "").strip()
            return McpUserContext(email=default_email, scopes=set(DEFAULT_SCOPE.split()))

        return None
