import base64
import json
from urllib.parse import quote, unquote

from flask import Response, redirect, request
from flask.views import MethodView

from OAuth import OAuthError, SUPPORTED_SCOPES
from OAuth.runtime import get_oauth_service
from Resources.ApiResource import ApiResource


def _get_request_origin() -> str:
    return request.host_url.rstrip("/")


def _json_response(payload, status=200, extra_headers=None):
    resp = Response(
        json.dumps(payload, ensure_ascii=False),
        status=status,
        mimetype="application/json",
    )
    if extra_headers:
        for k, v in extra_headers.items():
            resp.headers[k] = v
    return resp


def _oauth_error_response(exc: OAuthError):
    return _json_response(
        {"error": exc.error, "error_description": exc.error_description},
        status=exc.status_code,
    )


def _extract_basic_auth_client_id(auth_header: str):
    if not auth_header or not auth_header.lower().startswith("basic "):
        return None
    try:
        raw = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
        raw_client_id = raw.split(":", 1)[0]
        return unquote(raw_client_id)
    except Exception:
        return None


class ProtectedResourceMetadataResource(MethodView):
    def get(self):
        svc = get_oauth_service()
        origin = _get_request_origin()
        issuer = svc.get_issuer(origin)
        resource = svc.get_resource(origin)
        return _json_response(
            {
                "resource": resource,
                "authorization_servers": [issuer],
                "scopes_supported": SUPPORTED_SCOPES,
                "bearer_methods_supported": ["header"],
            }
        )


class AuthorizationServerMetadataResource(MethodView):
    def get(self):
        svc = get_oauth_service()
        issuer = svc.get_issuer(_get_request_origin())
        return _json_response(
            {
                "issuer": issuer,
                "authorization_endpoint": f"{issuer}/oauth/authorize",
                "token_endpoint": f"{issuer}/oauth/token",
                "registration_endpoint": f"{issuer}/oauth/register",
                "revocation_endpoint": f"{issuer}/oauth/revoke",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
                "code_challenge_methods_supported": ["S256"],
                "scopes_supported": SUPPORTED_SCOPES,
                "client_id_metadata_document_supported": True,
            }
        )


class OAuthRegisterResource(MethodView):
    def post(self):
        try:
            data = request.get_json(silent=True)
            result = get_oauth_service().register_client(data)
            return _json_response(result, status=201)
        except OAuthError as exc:
            return _oauth_error_response(exc)


class OAuthAuthorizeResource(MethodView):
    def get(self):
        svc = get_oauth_service()
        try:
            validated = svc.validate_authorize_request(
                {
                    "response_type": request.args.get("response_type"),
                    "client_id": request.args.get("client_id"),
                    "redirect_uri": request.args.get("redirect_uri"),
                    "scope": request.args.get("scope"),
                    "state": request.args.get("state"),
                    "code_challenge": request.args.get("code_challenge"),
                    "code_challenge_method": request.args.get("code_challenge_method"),
                    "resource": request.args.get("resource"),
                },
                fallback_origin=_get_request_origin(),
            )
            query = {
                "client_id": validated["client"]["client_id"],
                "client_name": validated["client"]["client_name"],
                "redirect_uri": validated["redirect_uri"],
                "scope": validated["scope"],
                "state": validated["state"],
                "code_challenge": validated["code_challenge"],
                "code_challenge_method": validated["code_challenge_method"],
                "resource": validated["resource"],
            }
            qs = "&".join(
                f"{quote(k, safe='')}={quote(v, safe='')}"
                for k, v in query.items()
                if v
            )
            consent_url = f"{svc.get_consent_base_url()}/oauth/consent?{qs}"
            return redirect(consent_url, code=302)
        except OAuthError as exc:
            # Per OAuth 2.1 §4.1.2.1: do not redirect on invalid client_id or redirect_uri
            return _oauth_error_response(exc)


class OAuthApproveResource(ApiResource):
    def post(self):
        message = self.check_authorization()
        if message is not None:
            return message, 401
        try:
            data = request.get_json(silent=True) or {}
            redirect_url = get_oauth_service().approve_authorization(
                self.email, data, fallback_origin=_get_request_origin()
            )
            return _json_response({"redirectUrl": redirect_url}, status=200)
        except OAuthError as exc:
            return _oauth_error_response(exc)


class OAuthTokenResource(MethodView):
    def post(self):
        no_store = {"Cache-Control": "no-store", "Pragma": "no-cache"}
        try:
            if request.form:
                src = request.form
            else:
                src = request.get_json(silent=True) or {}

            grant_type = src.get("grant_type")
            code = src.get("code")
            redirect_uri = src.get("redirect_uri")
            client_id = src.get("client_id") or _extract_basic_auth_client_id(
                request.headers.get("Authorization", "")
            )
            code_verifier = src.get("code_verifier")
            refresh_token = src.get("refresh_token")
            scope = src.get("scope")
            resource = src.get("resource")

            svc = get_oauth_service()
            origin = _get_request_origin()

            if grant_type == "authorization_code":
                result = svc.exchange_authorization_code(
                    code, redirect_uri, client_id, code_verifier, resource, origin
                )
            elif grant_type == "refresh_token":
                result = svc.refresh_access_token(
                    refresh_token, client_id, scope, resource, origin
                )
            else:
                raise OAuthError(
                    "unsupported_grant_type",
                    f"Grant type '{grant_type or ''}' is not supported.",
                )
            return _json_response(result, status=200, extra_headers=no_store)
        except OAuthError as exc:
            resp = _oauth_error_response(exc)
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["Pragma"] = "no-cache"
            return resp


class OAuthRevokeResource(MethodView):
    def post(self):
        src = request.form if request.form else (request.get_json(silent=True) or {})
        token = src.get("token")
        get_oauth_service().revoke_token(token)
        return Response("", status=200)
