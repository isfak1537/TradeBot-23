"""Login: password check, signed tokens that last 8 hours, and the lock after repeated failures."""
import hmac
import threading
from collections import deque
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .config import Settings

DHAKA = timezone(timedelta(hours=6))  # Dhaka has no daylight saving, so a fixed offset is exact
TOKEN_LIFETIME = timedelta(hours=8)
MAX_FAILURES = 5
FAILURE_WINDOW = timedelta(minutes=15)

_hasher = PasswordHasher()


def dhaka_now() -> datetime:
    return datetime.now(DHAKA)


def iso(t: datetime) -> str:
    return t.astimezone(DHAKA).isoformat(timespec="seconds")


def credentials_ok(settings: Settings, username: str, password: str) -> bool:
    """Always checks the password, even for a wrong username, so timing does not reveal which one was wrong."""
    user_ok = hmac.compare_digest(username.encode("utf-8"), settings.username.encode("utf-8"))
    try:
        _hasher.verify(settings.password_hash, password)
        password_ok = True
    except (VerificationError, InvalidHashError):  # VerifyMismatchError is a VerificationError
        password_ok = False
    return user_ok and password_ok


def issue_token(settings: Settings, now: datetime) -> tuple[str, datetime]:
    expires = now + TOKEN_LIFETIME
    payload = {"sub": settings.username, "iat": int(now.timestamp()), "exp": int(expires.timestamp())}
    return jwt.encode(payload, settings.login_secret, algorithm="HS256"), expires


def token_ok(settings: Settings, token: str, now: datetime) -> bool:
    try:
        claims = jwt.decode(
            token,
            settings.login_secret,
            algorithms=["HS256"],  # a token that says "alg: none" is refused
            options={"require": ["exp", "iat", "sub"], "verify_exp": False, "verify_iat": False},
        )
    except jwt.PyJWTError:
        return False
    if not hmac.compare_digest(str(claims.get("sub", "")).encode("utf-8"), settings.username.encode("utf-8")):
        return False
    # Expiry is checked against our own clock so tests can move time.
    return now.timestamp() < claims["exp"]


class LoginLimiter:
    """5 failed logins in 15 minutes lock login. Only failures count, and old ones fall away."""

    def __init__(self, max_failures: int = MAX_FAILURES, window: timedelta = FAILURE_WINDOW):
        self.max_failures = max_failures
        self.window = window
        self._failures: deque[datetime] = deque()
        self._lock = threading.Lock()

    def _prune(self, now: datetime) -> None:
        while self._failures and now - self._failures[0] > self.window:
            self._failures.popleft()

    def blocked(self, now: datetime) -> bool:
        with self._lock:
            self._prune(now)
            return len(self._failures) >= self.max_failures

    def record_failure(self, now: datetime) -> None:
        with self._lock:
            self._prune(now)
            self._failures.append(now)
