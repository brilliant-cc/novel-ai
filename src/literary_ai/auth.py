from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from http import cookies


COOKIE_NAME = "literary_ai_session"
CSRF_HEADER = "X-CSRF-Token"


@dataclass(frozen=True)
class AuthConfig:
    password: str | None
    secret: str
    cookie_secure: bool = False


class AuthManager:
    def __init__(self, config: AuthConfig) -> None:
        self.config = config

    def is_password_configured(self) -> bool:
        return bool(self.config.password)

    def verify_password(self, candidate: str) -> bool:
        if not self.config.password:
            return False
        return secrets.compare_digest(candidate, self.config.password)

    def issue_cookie_header(self) -> str:
        token = self._sign("authenticated")
        jar = cookies.SimpleCookie()
        jar[COOKIE_NAME] = token
        jar[COOKIE_NAME]["httponly"] = True
        jar[COOKIE_NAME]["path"] = "/"
        jar[COOKIE_NAME]["samesite"] = "Lax"
        if self.config.cookie_secure:
            jar[COOKIE_NAME]["secure"] = True
        return jar.output(header="").strip()

    def clear_cookie_header(self) -> str:
        jar = cookies.SimpleCookie()
        jar[COOKIE_NAME] = ""
        jar[COOKIE_NAME]["httponly"] = True
        jar[COOKIE_NAME]["path"] = "/"
        jar[COOKIE_NAME]["max-age"] = 0
        jar[COOKIE_NAME]["samesite"] = "Lax"
        if self.config.cookie_secure:
            jar[COOKIE_NAME]["secure"] = True
        return jar.output(header="").strip()

    def is_authenticated(self, cookie_header: str | None) -> bool:
        if not self.is_password_configured() or not cookie_header:
            return False
        jar = cookies.SimpleCookie()
        jar.load(cookie_header)
        morsel = jar.get(COOKIE_NAME)
        if morsel is None:
            return False
        return secrets.compare_digest(morsel.value, self._sign("authenticated"))

    def issue_csrf_token(self) -> str:
        """Return a signed double-submit token readable by the same-origin frontend."""
        return self._sign("csrf")

    def validate_csrf_token(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        return secrets.compare_digest(candidate, self.issue_csrf_token())

    def _sign(self, message: str) -> str:
        digest = hmac.new(self.config.secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{message}.{digest}"
