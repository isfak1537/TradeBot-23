"""The TradeBot-23 server (task P1): the only door between the app and the data.

Start it (see README.md):  python -m uvicorn server.app:create_app_from_env --factory
Paths follow docs/API.md. This file only wires things together; the logic lives in the other files.
"""
import logging
import os
from datetime import date as Date, datetime
from typing import Callable, Mapping, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request

from . import auth, errors
from .config import ConfigError, Settings, load_settings
from .fake_store import FakeStore
from .models import (Health, Home, LoginRequest, LoginResponse, MarketName, OrderDetail, OrderList,
                     OrderState)
from .store import Store

log = logging.getLogger("tradebot.server")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def create_app(settings: Settings, store: Store, now: Optional[Callable[[], datetime]] = None) -> FastAPI:
    clock = now or auth.dhaka_now
    # No /docs, /redoc or /openapi.json: nothing about the server's shape is shown to strangers.
    app = FastAPI(title="TradeBot-23 API", docs_url=None, redoc_url=None, openapi_url=None)
    limiter = auth.LoginLimiter()
    errors.install(app)

    def require_login(authorization: Optional[str] = Header(default=None)) -> None:
        parts = (authorization or "").split(" ")
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
            raise errors.unauthorized()
        if not auth.token_ok(settings, parts[1], clock()):
            raise errors.unauthorized()

    @app.get("/health", response_model=Health)
    def health():
        return {"ok": True, "time": auth.iso(clock())}

    @app.post("/v1/login", response_model=LoginResponse)
    def login(body: LoginRequest, request: Request):
        t = clock()
        # Failures are counted per client address. Behind the proxy (task P7) uvicorn puts the real address here.
        address = request.client.host if request.client else "unknown"
        ticket = limiter.reserve(address, t)  # take the place BEFORE the slow check, so parallel requests cannot pass
        if ticket is None:
            log.warning("login refused: too many failed attempts")
            raise errors.ApiError(429, "too_many_attempts", "Too many failed logins. Try again later")
        if not auth.credentials_ok(settings, body.username, body.password):
            log.warning("login failed")  # the place stays used
            raise errors.unauthorized()
        limiter.release(address, ticket)  # success gives the place back
        token, expires = auth.issue_token(settings, t)
        return {"token": token, "expires_at": auth.iso(expires)}

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_login)])

    @v1.get("/home", response_model=Home)
    def home():
        return {"markets": store.home()}

    @v1.get("/orders", response_model=OrderList)
    def orders(
        market: Optional[MarketName] = None,
        date: Optional[str] = Query(default=None, pattern=DATE_PATTERN),
        state: Optional[OrderState] = None,
    ):
        if date is not None:
            try:
                Date.fromisoformat(date)  # the pattern checks the shape; this checks that the day exists
            except ValueError:
                raise errors.ApiError(422, "invalid", "A field is missing or wrong: date") from None
        return {"orders": store.list_orders(market=market, date=date, state=state)}

    @v1.get("/orders/{order_id}", response_model=OrderDetail)
    def order(order_id: str):
        found = store.get_order(order_id)
        if found is None:
            raise errors.not_found("Order")
        return found

    app.include_router(v1)
    return app


def create_app_from_env(env: Optional[Mapping[str, str]] = None) -> FastAPI:
    """Used by uvicorn. Refuses to start, with a clear message, if a setting is missing or weak."""
    try:
        settings = load_settings(os.environ if env is None else env)
    except ConfigError as e:
        raise SystemExit(f"Server not started: {e}") from None
    return create_app(settings, FakeStore(auth.dhaka_now))
