from __future__ import annotations

import logging
import time
import uuid

from django.utils.deprecation import MiddlewareMixin

from apps.common.request_context import set_correlation_id

CORRELATION_HEADER = "X-Correlation-ID"
logger = logging.getLogger("bankcore.api")


class CorrelationIdMiddleware(MiddlewareMixin):
    def process_request(self, request):
        incoming = request.headers.get(CORRELATION_HEADER)
        cid = incoming.strip() if incoming else str(uuid.uuid4())
        request.correlation_id = cid
        set_correlation_id(cid)
        return None

    def process_response(self, request, response):
        cid = getattr(request, "correlation_id", None) or str(uuid.uuid4())
        response[CORRELATION_HEADER] = cid
        return response


class ApiLogMiddleware(MiddlewareMixin):
    """Queue HTTP_REQUEST to MySQL outbox. Never writes Mongo on the request path."""

    def process_request(self, request):
        request._api_log_start = time.perf_counter()
        return None

    def process_response(self, request, response):
        try:
            from services.events import queue_api_log
            from services.rate_limit import client_ip

            started = getattr(request, "_api_log_start", None)
            duration_ms = int((time.perf_counter() - started) * 1000) if started else 0
            user = getattr(request, "user", None)
            user_id = None
            if user is not None and getattr(user, "is_authenticated", False):
                user_id = str(user.id)
            queue_api_log(
                method=request.method,
                path=request.path,
                status_code=getattr(response, "status_code", 0),
                duration_ms=duration_ms,
                ip=client_ip(request),
                user_id=user_id,
            )
        except Exception:
            logger.exception("api outbox log failed")
        return response
