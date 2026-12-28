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
MAX_ADDRESSES = 10_000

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
    """At most 5 failed logins in 15 minutes for each client address. A locked address never locks another one.

    The attempt is RESERVED (under a lock) before the slow password check, so parallel requests cannot all
    slip past the limit. A login that succeeds gives its place back; a failed one keeps it.
    Memory is capped: addresses with no recent attempts are dropped, and past the cap the oldest address goes.
    """

    def __init__(self, max_failures: int = MAX_FAILURES, window: timedelta = FAILURE_WINDOW,
                 max_addresses: int = MAX_ADDRESSES):
        self.max_failures = max_failures
        self.window = window
        self.max_addresses = max_addresses
        self._tries: dict[str, deque[datetime]] = {}  # insertion order = least recently used first
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._tries)

    def _fresh(self, queue: "deque[datetime]", now: datetime) -> "deque[datetime]":
        while queue and now - queue[0] > self.window:
            queue.popleft()
        return queue

    def reserve(self, key: str, now: datetime):
        """Takes one of the address's places. Returns a ticket, or None when the address is locked."""
        with self._lock:
            queue = self._tries.pop(key, None)
            if queue is None:
                if len(self._tries) >= self.max_addresses:
                    self._make_room(now)
                queue = deque()
            self._fresh(queue, now)
            if len(queue) >= self.max_failures:
                self._tries[key] = queue  # locked: keep it, most recently used
                return None
            queue.append(now)
            self._tries[key] = queue
            return now

    def release(self, key: str, ticket: datetime) -> None:
        """A login succeeded: give its place back."""
        with self._lock:
            queue = self._tries.get(key)
            if queue is None:
                return
            try:
                queue.remove(ticket)
            except ValueError:
                pass
            if not queue:
                del self._tries[key]

    def _make_room(self, now: datetime) -> None:
        for k in [k for k, q in self._tries.items() if not self._fresh(q, now)]:
            del self._tries[k]
        while len(self._tries) >= self.max_addresses:
            del self._tries[next(iter(self._tries))]
