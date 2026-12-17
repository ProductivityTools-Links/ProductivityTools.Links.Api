# PTLinks MCP Server (OAuth 2.1 + PKCE)

`ProductivityTools.Links.Api` exposes a **stateless MCP Streamable HTTP** server at `/mcp`, mirroring `PTJournal`:

- **MCP endpoint:** `https://links-api.productivitytools.top/mcp`
- **Protected Resource Metadata (RFC 9728):** `/.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/mcp`
- **Authorization Server Metadata (RFC 8414):** `/.well-known/oauth-authorization-server` and `/.well-known/openid-configuration`
- **OAuth 2.1 endpoints:** `/oauth/register` (DCR), `/oauth/authorize`, `/oauth/approve` (Firebase ID token, allowlisted emails only), `/oauth/token` (PKCE `S256` + rotating refresh tokens), `/oauth/revoke`
- **Consent UI:** `https://links.productivitytools.top/oauth/consent`
- **CIMD:** Supported (e.g. `https://antigravity.google/oauth/client-metadata.json`), with SSRF checks and 15-minute cache.

## Storage (Firestore `links` database)
OAuth state is stored alongside your links data in the configured Firestore database (`FIRESTORE_DATABASE`, default `links`):
- `oauth_signing_keys` — persistent HMAC-SHA256 signing key (auto-generated on first use if `OAUTH_SIGNING_KEY` is not set; zero secrets in git).
- `oauth_clients` — dynamically registered clients (RFC 7591).
- `oauth_codes` — SHA-256 hashed, single-use authorization codes (5 min TTL).
- `oauth_refresh_tokens` — SHA-256 hashed, rotating refresh tokens (90 day TTL).

## Optional Environment Variables
| Variable | Default | Description |
|---|---|---|
| `OAUTH_ISSUER` | `https://links-api.productivitytools.top` | Canonical OAuth issuer URL (uses `http://localhost:...` when accessed on loopback). |
| `OAUTH_RESOURCE` | `${OAUTH_ISSUER}/mcp` | Canonical MCP protected resource URI. |
| `OAUTH_CONSENT_BASE_URL` | `https://links.productivitytools.top` | Base URL hosting `/oauth/consent`. |
| `OAUTH_SIGNING_KEY` | *(auto-generated in Firestore)* | Optional base64 or passphrase secret for HS256 JWT signing. |
| `MCP_DEFAULT_ACCOUNT` | *(user email / first account)* | Default PTLinks account login used when a tool call omits `login`. |
| `MCP_ALLOW_ANONYMOUS` | `false` | Local debugging only — disables Bearer auth on `/mcp`. |
| `MCP_DEFAULT_USER_EMAIL` | `""` | Email used when `MCP_ALLOW_ANONYMOUS=true`. |

## Available Tools
### Read (`mcp:read`)
- `ptlinks_list_accounts`
- `ptlinks_get_tree`
- `ptlinks_search_links` (diacritic- and case-insensitive, filterable by `nodeId`, `author`, `type`, `includeArchived`, paginated)
- `ptlinks_list_links`
- `ptlinks_list_authors`

### Write (`mcp:write`)
- `ptlinks_create_link`
- `ptlinks_update_link` (partial updates + optional `parentId` move)
- `ptlinks_delete_link` (soft delete)
- `ptlinks_create_folder`
- `ptlinks_rename_folder`
- `ptlinks_move_item` (with cycle detection)
- `ptlinks_set_folder_archived`
- `ptlinks_delete_folder` (soft delete)

## Example MCP Client Configuration (Jetski / Antigravity / Claude)
```json
{
  "mcpServers": {
    "ptlinks": {
      "url": "https://links-api.productivitytools.top/mcp"
    }
  }
}
```
