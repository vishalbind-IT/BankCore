from __future__ import annotations

from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    ValidationError,
)
from rest_framework.views import exception_handler

from apps.common.request_context import get_correlation_id
from domain.errors import DomainError, ErrorCode, error_envelope


def django_404(request, exception=None):
    from django.http import JsonResponse

    body = error_envelope(
        code=ErrorCode.NOT_FOUND,
        message="Not found.",
        correlation_id=getattr(request, "correlation_id", None),
    )
    return JsonResponse(body, status=404)


def django_500(request):
    from django.http import JsonResponse

    body = error_envelope(
        code=ErrorCode.INTERNAL_ERROR,
        message="Internal server error.",
        correlation_id=getattr(request, "correlation_id", None),
    )
    return JsonResponse(body, status=500)


def _cid(context: dict | None) -> str | None:
    request = (context or {}).get("request")
    if request is not None:
        return getattr(request, "correlation_id", None) or get_correlation_id()
    return get_correlation_id()


def api_exception_handler(exc, context):
    cid = _cid(context)
    if isinstance(exc, DomainError):
        return _drf_error(
            status=exc.http_status(),
            code=exc.code,
            message=exc.message,
            details=exc.details,
            correlation_id=cid,
        )

    if isinstance(exc, NotAuthenticated):
        return _drf_error(
            status=401,
            code=ErrorCode.UNAUTHENTICATED,
            message="Authentication required.",
            correlation_id=cid,
        )

    if isinstance(exc, AuthenticationFailed):
        code = getattr(exc, "auth_code", None) or ErrorCode.TOKEN_INVALID
        return _drf_error(
            status=401,
            code=code,
            message=str(exc.detail),
            correlation_id=cid,
        )

    if isinstance(exc, PermissionDenied):
        return _drf_error(
            status=403,
            code=ErrorCode.FORBIDDEN,
            message="Permission denied.",
            correlation_id=cid,
        )

    if isinstance(exc, NotFound):
        return _drf_error(
            status=404,
            code=ErrorCode.NOT_FOUND,
            message="Not found.",
            correlation_id=cid,
        )

    if isinstance(exc, ValidationError):
        return _drf_error(
            status=400,
            code=ErrorCode.VALIDATION_ERROR,
            message="Validation failed.",
            details={"fields": exc.detail},
            correlation_id=cid,
        )

    if isinstance(exc, APIException):
        return _drf_error(
            status=exc.status_code,
            code=ErrorCode.VALIDATION_ERROR if exc.status_code < 500 else ErrorCode.INTERNAL_ERROR,
            message=str(exc.detail),
            correlation_id=cid,
        )

    response = exception_handler(exc, context)
    if response is not None:
        return _drf_error(
            status=response.status_code,
            code=ErrorCode.INTERNAL_ERROR if response.status_code >= 500 else ErrorCode.VALIDATION_ERROR,
            message="Request failed.",
            details={"raw": response.data},
            correlation_id=cid,
        )

    return _drf_error(
        status=500,
        code=ErrorCode.INTERNAL_ERROR,
        message="Internal server error.",
        correlation_id=cid,
    )


def _drf_error(*, status: int, code: str, message: str, details=None, correlation_id=None):
    from rest_framework.response import Response

    body = error_envelope(
        code=code,
        message=message,
        details=details or {},
        correlation_id=correlation_id,
    )
    return Response(body, status=status)
