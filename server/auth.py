"""Login: password check, signed tokens that last 8 hours, and the lock after repeated failures."""
import hmac
import ipaddress
import secrets
import threading
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Optional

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
    # "jti" is a random id for this one token. Two logins in the same second would otherwise give the same token,
    # and logging out one phone would log out the other.
    payload = {"sub": settings.username, "iat": int(now.timestamp()), "exp": int(expires.timestamp()),
               "jti": secrets.token_urlsafe(16)}
    return jwt.encode(payload, settings.login_secret, algorithm="HS256"), expires


def token_claims(settings: Settings, token: str, now: datetime, revoked: "Optional[RevokedTokens]" = None):
    """The token's claims when it is good, else None. Good = signed by us, not expired, not logged out."""
    try:
        claims = jwt.decode(
            token,
            settings.login_secret,
            algorithms=["HS256"],  # a token that says "alg: none" is refused
            options={"require": ["exp", "iat", "sub", "jti"], "verify_exp": False, "verify_iat": False},
        )
    except jwt.PyJWTError:
        return None
    if not hmac.compare_digest(str(claims.get("sub", "")).encode("utf-8"), settings.username.encode("utf-8")):
        return None
    # Expiry is checked against our own clock so tests can move time.
    if not now.timestamp() < claims["exp"]:
        return None
    if revoked is not None and revoked.contains(str(claims["jti"])):
        return None
    return claims


def token_ok(settings: Settings, token: str, now: datetime, revoked: "Optional[RevokedTokens]" = None) -> bool:
    return token_claims(settings, token, now, revoked) is not None


class RevokedTokens:
    """Ids of tokens that were logged out. Kept in memory only: a server restart forgets them (DbRevokedTokens, below, keeps
    them in the database and is what TRADEBOT_DATA=real uses). An id is kept only until its own token would have expired anyway, so the list stays small."""

    def __init__(self):
        self._until: dict[str, datetime] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._until)

    def revoke(self, jti: str, expires: datetime, now: datetime, phone: Optional[str] = None, remove_phone=None) -> None:
        if phone is not None and remove_phone is not None:
            remove_phone(phone)  # first: if it fails, the token stays good and the logout can be tried again
        with self._lock:
            for k in [k for k, t in self._until.items() if t <= now]:
                del self._until[k]
            self._until[jti] = expires

    def contains(self, jti: str) -> bool:
        with self._lock:
            return jti in self._until


def limit_key(address: str) -> str:
    """What failed logins are counted against. One home or phone usually gets a whole IPv6 /64 and can change its
    address inside it at will, so the /64 counts as one. An IPv4 address counts alone, also when written as IPv6."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    return f"{ipaddress.IPv6Address(int(ip) >> 64 << 64)}/64"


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


class DbRevokedTokens:
    """The same job as RevokedTokens, but kept in the database (table revoked_tokens), so a server restart or a second
    server process still refuses a token that was logged out. Only a SHA-256 hash of the token id is stored.

    `open_records` returns a new Records connection; each call opens one and closes it again."""

    def __init__(self, open_records):
        self._open = open_records

    def _connect(self):
        try:
            return self._open()
        except SystemExit:  # Records exits when it cannot connect; here that must be an error of this request only
            raise RuntimeError("the database is not reachable") from None

    def revoke(self, jti: str, expires: datetime, now: datetime, phone: Optional[str] = None, remove_phone=None) -> None:
        """The phone is removed here, not by `remove_phone`: both changes are saved in one transaction, or neither."""
        rec = self._connect()
        try:
            with rec.transaction():
                if phone is not None and "\x00" not in phone:  # PostgreSQL cannot hold that; it matches no phone
                    rec.remove_phone(phone)
                rec.revoke_token(jti, expires)
        finally:
            rec.close()

    def contains(self, jti: str) -> bool:
        rec = self._connect()
        try:
            return rec.token_revoked(jti)
        finally:
            rec.close()
