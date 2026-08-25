from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from domain.errors import DomainError, ErrorCode, error_envelope


def _cid(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError):
        return JSONResponse(
            status_code=exc.http_status(),
            content=error_envelope(
                code=exc.code,
                message=exc.message,
                details=exc.details,
                correlation_id=_cid(request),
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=400,
            content=error_envelope(
                code=ErrorCode.VALIDATION_ERROR,
                message="Validation failed.",
                details={"errors": exc.errors()},
                correlation_id=_cid(request),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException):
        code = ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.INTERNAL_ERROR
        if exc.status_code == 403:
            code = ErrorCode.FORBIDDEN
        if exc.status_code == 401:
            code = ErrorCode.UNAUTHENTICATED
        return JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(
                code=code,
                message=str(exc.detail),
                correlation_id=_cid(request),
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        import logging

        logging.getLogger("bankcore.gateway").exception("unhandled gateway error")
        return JSONResponse(
            status_code=500,
            content=error_envelope(
                code=ErrorCode.INTERNAL_ERROR,
                message="Internal server error.",
                correlation_id=_cid(request),
            ),
        )
