"""Uniform JSON errors: {"error": {"code", "message"}}. Messages are fixed strings: no input echo, no paths."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from review_server.security import HasherBusy

log = logging.getLogger("review_server")

STATUS_CODES = {400: "bad_request", 401: "unauthenticated", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
                409: "conflict", 413: "payload_too_large", 415: "unsupported_media_type", 422: "invalid_input",
                429: "too_many_requests", 500: "server_error", 503: "unavailable"}
STATUS_MESSAGES = {400: "Bad request.", 401: "Authentication required.", 403: "Forbidden.", 404: "Not found.",
                   405: "Method not allowed.", 409: "Conflict.", 413: "Request too large.", 415: "Unsupported media type.",
                   422: "Invalid input.", 429: "Too many attempts. Try again later.", 500: "Internal server error.",
                   503: "Server busy. Try again shortly."}


class ApiError(Exception):
    def __init__(self, status, code=None, message=None, headers=None, fields=None):
        self.status = status
        self.code = code or STATUS_CODES.get(status, "error")
        self.message = message or STATUS_MESSAGES.get(status, "Error.")
        self.headers = headers or {}
        self.fields = fields


class BodyTooLarge(ApiError):
    def __init__(self):
        super().__init__(413)


def error_response(status, code, message, headers=None, fields=None):
    body = {"error": {"code": code, "message": message}}
    if fields:
        body["error"]["fields"] = fields
    return JSONResponse(body, status_code=status, headers=headers or {})


def install(app: FastAPI):
    @app.exception_handler(ApiError)
    async def _api(request: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message, exc.headers, exc.fields)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        st = exc.status_code
        return error_response(st, STATUS_CODES.get(st, "error"), STATUS_MESSAGES.get(st, "Error."), getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _val(request: Request, exc: RequestValidationError):
        fields = [{"loc": [str(x) for x in e.get("loc", ())][-3:], "type": str(e.get("type", ""))} for e in exc.errors()][:10]
        return error_response(422, "invalid_input", "Invalid input.", fields=fields)

    @app.exception_handler(RecursionError)
    async def _deep(request: Request, exc: RecursionError):
        # deeply nested JSON from a client: a 422, not a server error, and no traceback in the log
        return error_response(422, "invalid_input", "Malformed JSON.")

    @app.exception_handler(HasherBusy)
    async def _busy(request: Request, exc: HasherBusy):
        return error_response(exc.status, STATUS_CODES.get(exc.status, "error"), "Server busy. Try again shortly." if exc.status == 503 else STATUS_MESSAGES[429],
                              {"Retry-After": str(exc.retry_after)})

    @app.exception_handler(Exception)
    async def _any(request: Request, exc: Exception):
        log.error("unhandled error on %s %s: %s", request.method, request.url.path, type(exc).__name__, exc_info=exc)
        return error_response(500, "server_error", "Internal server error.")
