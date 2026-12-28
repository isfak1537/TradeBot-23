"""Every error leaves the server in one shape: {"error": {"code": ..., "message": ...}}.

Messages never repeat what the caller sent, so a password can never come back in an error.
"""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("tradebot.server")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def unauthorized() -> ApiError:
    return ApiError(401, "unauthorized", "Login required or token no longer valid")


def not_found(what: str = "Item") -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def _body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError):
        return JSONResponse(_body(e.code, e.message), status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, e: RequestValidationError):
        names = []
        for err in e.errors():
            loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
            if loc and loc[-1] not in names:
                names.append(loc[-1])
        detail = ": " + ", ".join(names) if names else ""
        return JSONResponse(_body("invalid", "A field is missing or wrong" + detail), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, e: StarletteHTTPException):
        if e.status_code == 404:
            return JSONResponse(_body("not_found", "Not found"), status_code=404)
        return JSONResponse(_body("not_allowed", "Not allowed"), status_code=e.status_code)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, e: Exception):
        log.error("Unexpected error: %s", type(e).__name__)  # the type only, never details
        return JSONResponse(_body("server_error", "Something went wrong on the server"), status_code=500)
