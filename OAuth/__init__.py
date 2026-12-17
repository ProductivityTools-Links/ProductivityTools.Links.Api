from datetime import timedelta

SCOPE_READ = "mcp:read"
SCOPE_WRITE = "mcp:write"
DEFAULT_SCOPE = f"{SCOPE_READ} {SCOPE_WRITE}"
SUPPORTED_SCOPES = [SCOPE_READ, SCOPE_WRITE]

AUTHORIZATION_CODE_LIFETIME = timedelta(minutes=5)
ACCESS_TOKEN_LIFETIME = timedelta(hours=1)
REFRESH_TOKEN_LIFETIME = timedelta(days=90)

ALLOWED_EMAILS = frozenset({"pwujczyk@google.com", "pwujczyk@gmail.com"})

DEFAULT_ISSUER = "https://links-api.productivitytools.top"
DEFAULT_CONSENT_BASE_URL = "https://links.productivitytools.top"


class OAuthError(Exception):
    def __init__(self, error: str, error_description: str, status_code: int = 400):
        super().__init__(error_description)
        self.error = error
        self.error_description = error_description
        self.status_code = status_code
