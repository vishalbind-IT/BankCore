from __future__ import annotations

from django.utils.translation import gettext_lazy as _
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from apps.identity.models import User
from domain.errors import DomainError
from services.tokens import decode_access


class JWTAuthentication(BaseAuthentication):
    keyword = "Bearer"

    def authenticate(self, request):
        header = get_authorization_header(request).decode("utf-8")
        if not header:
            return None
        parts = header.split()
        if parts[0] != self.keyword:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed(_("Invalid authorization header."))
        try:
            payload = decode_access(parts[1])
        except DomainError as exc:
            err = AuthenticationFailed(exc.message)
            err.auth_code = exc.code  # type: ignore[attr-defined]
            raise err from exc
        try:
            user = User.objects.get(pk=payload["sub"])
        except User.DoesNotExist as exc:
            raise AuthenticationFailed(_("Invalid token subject.")) from exc
        if user.is_deactivated():
            raise AuthenticationFailed(_("User is inactive."))
        request.jwt_payload = payload
        return (user, payload)

    def authenticate_header(self, request):
        return self.keyword
