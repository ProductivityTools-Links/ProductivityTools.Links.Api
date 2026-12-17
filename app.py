from Resources.Date import DateResource
from Resources.Tree import TreeResource, TreeArchiveResource, TreeUnarchiveResource
from Resources.Account import AccountResource
from Resources.LinkList import LinkListResource
from Resources.Link import LinkResource, LinkClickResource
from Resources.Relation import RelationResoure
from Resources.Password import PasswordResource
from Resources.AccountList import AccountListResource
from Resources.TreeLinkList import TreeLinkListResource
from Resources.OAuth import (
    ProtectedResourceMetadataResource,
    AuthorizationServerMetadataResource,
    OAuthRegisterResource,
    OAuthAuthorizeResource,
    OAuthApproveResource,
    OAuthTokenResource,
    OAuthRevokeResource,
)
from Resources.Mcp import McpResource
from flask import Flask
import os
from flask_cors import CORS
from werkzeug.middleware.proxy_fix import ProxyFix
import firebase_admin
from firebase_admin import initialize_app
from Repositories import get_repository

def create_app():
    app=Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
    # Explicitly allow Authorization and MCP headers, expose WWW-Authenticate for OAuth 2.1 discovery
    CORS(
        app,
        resources={
            r"/*": {
                "origins": "*",
                "allow_headers": ["Authorization", "Content-Type", "Mcp-Session-Id", "MCP-Protocol-Version"],
                "expose_headers": ["WWW-Authenticate", "Mcp-Session-Id"],
            }
        },
    )
    register_resources(app)
    if not firebase_admin._apps:
        initialize_app()
    # Eagerly initialize configured repository (singleton Firestore client or Neo4j repo)
    get_repository()
    return app

def _add_resource(app, resource_cls, *urls):
    view_func = resource_cls.as_view(resource_cls.__name__.lower())
    for url in urls:
        app.add_url_rule(url, view_func=view_func)

def register_resources(app):
    _add_resource(app, AccountResource, '/account', '/Account')
    _add_resource(app, AccountListResource, '/accountlist', '/AccountList')
    _add_resource(app, DateResource, '/date', '/Date')
    _add_resource(app, TreeResource, '/tree', '/Tree')
    _add_resource(app, TreeArchiveResource, '/tree/archive', '/Tree/Archive', '/Tree/archive')
    _add_resource(app, TreeUnarchiveResource, '/tree/unarchive', '/Tree/Unarchive', '/Tree/unarchive')
    _add_resource(app, LinkResource, '/link', '/Link')
    _add_resource(app, LinkClickResource, '/Link/Click')
    _add_resource(app, LinkListResource, '/link/<string:id>', '/Link/<string:id>')
    _add_resource(app, TreeLinkListResource, '/treelinks/<string:login>', '/TreeLinks/<string:login>')
    _add_resource(app, RelationResoure, '/relation', '/Relation')
    _add_resource(app, PasswordResource, '/password', '/Password')

    # MCP OAuth 2.1 metadata & endpoints
    _add_resource(
        app,
        ProtectedResourceMetadataResource,
        '/.well-known/oauth-protected-resource',
        '/.well-known/oauth-protected-resource/mcp',
    )
    _add_resource(
        app,
        AuthorizationServerMetadataResource,
        '/.well-known/oauth-authorization-server',
        '/.well-known/openid-configuration',
    )
    _add_resource(app, OAuthRegisterResource, '/oauth/register')
    _add_resource(app, OAuthAuthorizeResource, '/oauth/authorize')
    _add_resource(app, OAuthApproveResource, '/oauth/approve')
    _add_resource(app, OAuthTokenResource, '/oauth/token')
    _add_resource(app, OAuthRevokeResource, '/oauth/revoke')

    # MCP Streamable HTTP endpoint (stateless)
    _add_resource(app, McpResource, '/mcp')


if __name__=="__main__":
    app=create_app()
    app.run(port=int(os.environ.get("PORT", 8080)),host='0.0.0.0',debug=True)