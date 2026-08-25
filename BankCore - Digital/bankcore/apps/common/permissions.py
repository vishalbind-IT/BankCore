from __future__ import annotations

from rest_framework.permissions import BasePermission

from services.rbac import has_permission


class IsAuthenticatedJWT(BasePermission):
    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)


class HasPermission(BasePermission):
    """Checks view.required_permission against RBAC (not Django is_superuser)."""

    def has_permission(self, request, view) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False
        code = getattr(view, "required_permission", None)
        if not code:
            return True
        return has_permission(request.user, code)
