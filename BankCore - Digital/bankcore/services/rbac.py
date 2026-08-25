"""Permission checks. Role name alone is never sufficient."""
from __future__ import annotations

from apps.identity.models import Permission, User, UserRole


def user_permission_codes(user: User) -> set[str]:
    return set(
        Permission.objects.filter(
            role_permissions__role__user_roles__user=user
        ).values_list("code", flat=True)
    )


def user_role_codes(user: User) -> list[str]:
    return list(
        UserRole.objects.filter(user=user).values_list("role__code", flat=True)
    )


def has_permission(user: User, code: str) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if user.is_deactivated():
        return False
    cached = getattr(user, "_perm_cache", None)
    if cached is None:
        cached = user_permission_codes(user)
        user._perm_cache = cached  # type: ignore[attr-defined]
    return code in cached


def assign_role(user: User, role_code: str) -> None:
    from apps.identity.models import Role, UserRole

    role = Role.objects.get(code=role_code)
    UserRole.objects.get_or_create(user=user, role=role)
