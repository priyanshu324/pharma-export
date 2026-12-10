"""Consistent API error shape: {"error": {"code", "message", "fields"?}}."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        fields: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        reasons: list[str] | None = None,
    ) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields
        self.headers = headers
        self.reasons = reasons


def _body(code: str, message: str, fields: dict[str, Any] | None = None, reasons: list[str] | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    if reasons:  # every reason an action is blocked, in plain language
        error["reasons"] = reasons
    return {"error": error}


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(_body(exc.code, exc.message, exc.fields, exc.reasons), status_code=exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields: dict[str, str] = {}
        for err in exc.errors():
            loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path", "form")]
            key = ".".join(loc) or "request"
            msg = str(err.get("msg", "Invalid value."))
            fields.setdefault(key, msg.removeprefix("Value error, "))
        return JSONResponse(_body("validation_error", "Some fields need attention.", fields), status_code=422)
