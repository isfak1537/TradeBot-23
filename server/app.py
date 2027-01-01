"""The TradeBot-23 server (task P1): the only door between the app and the data.

Start it (see README.md):  python -m uvicorn server.app:create_app_from_env --factory
Paths follow docs/API.md. This file only wires things together; the logic lives in the other files.
"""
import logging
import os
from datetime import date as Date, datetime
from typing import Callable, Mapping, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request
from fastapi.staticfiles import StaticFiles

from . import auth, errors, store as store_module
from .config import ConfigError, Settings, load_settings
from .fake_store import FakeStore
from .models import (CapitalLimitRequest, CapitalLimitResponse, ConfirmRequest, DeviceRequest, DeviceResponse,
                     Health, Home, LoginRequest, LoginResponse, LogoutRequest, LogoutResponse, MarketName, NewsList, OrderDetail, OrderList,
                     OrderState, PositionList, ResumeRequest, ResumeResponse, Results, Safety, SkipRequest,
                     StopRequest, StopResponse)
from .store import Store

log = logging.getLogger("tradebot.server")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def create_app(settings: Settings, store: Store, now: Optional[Callable[[], datetime]] = None, revoked=None) -> FastAPI:
    clock = now or auth.dhaka_now
    # No /docs, /redoc or /openapi.json: nothing about the server's shape is shown to strangers.
    app = FastAPI(title="TradeBot-23 API", docs_url=None, redoc_url=None, openapi_url=None)
    limiter = auth.LoginLimiter()
    revoked = revoked if revoked is not None else auth.RevokedTokens()
    errors.install(app)

    @app.middleware("http")
    async def browser_headers(request: Request, call_next):
        response = await call_next(request)
        # No other site may put these pages in a frame: it could hide our Confirm button under its own.
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        path = request.url.path
        if settings.web_dir and path != "/health" and not path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-cache"  # website files: ask again, so an update is seen
        return response

    def require_login(authorization: Optional[str] = Header(default=None)) -> dict:
        parts = (authorization or "").split(" ")
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
            raise errors.unauthorized()
        claims = auth.token_claims(settings, parts[1], clock(), revoked)
        if claims is None:
            raise errors.unauthorized()
        return claims

    @app.get("/health", response_model=Health)
    def health():
        return {"ok": True, "time": auth.iso(clock())}

    def check_password(request: Request, username: str, password: str) -> None:
        """One place for every password check (login, resume, capital limit), so they share one lock.

        Failures are counted per client address (IPv6: per /64). Behind Caddy uvicorn puts the real address here.
        The place is taken BEFORE the slow check, so parallel requests cannot pass the limit.
        """
        t = clock()
        address = auth.limit_key(request.client.host) if request.client else "unknown"
        ticket = limiter.reserve(address, t)
        if ticket is None:
            log.warning("password check refused: too many failed attempts")
            raise errors.ApiError(429, "too_many_attempts", "Too many failed logins. Try again later")
        if not auth.credentials_ok(settings, username, password):
            log.warning("password check failed")  # the place stays used
            raise errors.unauthorized()
        limiter.release(address, ticket)  # success gives the place back

    def answer(result):
        """The store returns None for something that does not exist."""
        if result is None:
            raise errors.not_found("Order or market")
        return result

    def guarded(call, *args):
        try:
            return call(*args)
        except store_module.NotAllowed as e:
            raise errors.ApiError(409, "not_allowed", str(e)) from None
        except store_module.Invalid as e:
            raise errors.ApiError(422, "invalid", f"A field is missing or wrong: {e}") from None

    @app.post("/v1/login", response_model=LoginResponse)
    def login(body: LoginRequest, request: Request):
        check_password(request, body.username, body.password)
        token, expires = auth.issue_token(settings, clock())
        return {"token": token, "expires_at": auth.iso(expires)}

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_login)])

    @v1.post("/logout", response_model=LogoutResponse)
    def logout(body: Optional[LogoutRequest] = None, claims: dict = Depends(require_login)):
        # Only this token's id is cancelled; a token from another phone has its own id and keeps working.
        # With an installation_id that phone also stops getting notifications. An unknown id changes nothing and the
        # answer is the same. The id is never logged.
        revoked.revoke(str(claims["jti"]), datetime.fromtimestamp(claims["exp"], auth.DHAKA), clock(),
                       phone=body.installation_id if body else None, remove_phone=store.remove_device)
        return {"logged_out": True}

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

    @v1.post("/orders/{order_id}/confirm", response_model=OrderDetail)
    def confirm(order_id: str, body: ConfirmRequest):
        return answer(guarded(store.confirm, order_id, body.state, body.qty, body.price))

    @v1.post("/orders/{order_id}/skip", response_model=OrderDetail)
    def skip(order_id: str, body: Optional[SkipRequest] = None):
        return answer(guarded(store.skip, order_id, body.reason if body else None))

    @v1.post("/stop", response_model=StopResponse)
    def stop(body: StopRequest):
        log.info("stop: %s", body.market)  # the market name only
        return answer(guarded(store.stop, body.market))

    @v1.post("/resume", response_model=ResumeResponse)
    def resume(body: ResumeRequest, request: Request):
        try:
            result = guarded(store.resume, body.market, False)  # inside the undo window no password is needed
        except store_module.PasswordNeeded:
            if body.password is None:
                raise errors.ApiError(422, "invalid", "A field is missing or wrong: password") from None
            check_password(request, settings.username, body.password)
            result = guarded(store.resume, body.market, True)
        log.info("resume: %s", body.market)
        return answer(result)

    @v1.get("/safety", response_model=Safety)
    def safety(market: MarketName):
        return answer(store.safety(market))

    @v1.post("/capital-limit", response_model=CapitalLimitResponse)
    def capital_limit(body: CapitalLimitRequest, request: Request):
        if store.safety(body.market) is None:
            raise errors.not_found("Market")
        check_password(request, settings.username, body.password)
        log.info("capital limit changed: %s", body.market)  # never the amount or the password
        return answer(store.set_capital_limit(body.market, body.max_capital))

    @v1.get("/positions", response_model=PositionList)
    def positions(market: Optional[MarketName] = None):
        return {"positions": store.positions(market)}

    @v1.get("/news", response_model=NewsList)
    def news(market: Optional[MarketName] = None, symbol: Optional[str] = Query(default=None, max_length=32)):
        return {"news": store.news(market, symbol)}

    @v1.get("/results", response_model=Results)
    def results(market: MarketName):
        return answer(store.results(market))

    @v1.post("/devices", response_model=DeviceResponse)
    def devices(body: DeviceRequest):
        return {"registered": guarded(store.register_device, body.installation_id, body.platform)}  # the id is never logged

    app.include_router(v1)
    if settings.web_dir:  # last, so every API path above wins. The website itself needs no login; its data does.
        app.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="website")
    return app


def create_app_from_env(env: Optional[Mapping[str, str]] = None, now: Optional[Callable[[], datetime]] = None) -> FastAPI:
    """Used by uvicorn. Refuses to start, with a clear message, if a setting is missing or weak."""
    try:
        settings = load_settings(os.environ if env is None else env)
    except ConfigError as e:
        raise SystemExit(f"Server not started: {e}") from None
    clock = now or auth.dhaka_now
    if settings.data_mode == "real":
        from core.records import Records
        from .real_store import RealStore

        def open_records():
            return Records(settings.database_url)

        return create_app(settings, RealStore(open_records, clock), now=clock, revoked=auth.DbRevokedTokens(open_records))
    return create_app(settings, FakeStore(clock), now=clock)
