"""Idempotent RBAC seed used by migrations and tests."""
from __future__ import annotations

from apps.identity.constants import (
    CUSTOMER_PERMS,
    EMPLOYEE_PERMS,
    PERMISSIONS,
    ROLE_ADMIN,
    ROLE_CUSTOMER,
    ROLE_EMPLOYEE,
    ROLE_IDS,
)
from apps.identity.models import Permission, Role, RolePermission


def seed_rbac() -> None:
    roles = {
        ROLE_CUSTOMER: Role.objects.update_or_create(
            id=ROLE_IDS[ROLE_CUSTOMER], defaults={"code": ROLE_CUSTOMER, "name": "Customer"}
        )[0],
        ROLE_EMPLOYEE: Role.objects.update_or_create(
            id=ROLE_IDS[ROLE_EMPLOYEE], defaults={"code": ROLE_EMPLOYEE, "name": "Employee"}
        )[0],
        ROLE_ADMIN: Role.objects.update_or_create(
            id=ROLE_IDS[ROLE_ADMIN], defaults={"code": ROLE_ADMIN, "name": "Admin"}
        )[0],
    }
    perms_by_code: dict[str, Permission] = {}
    for pid, code, desc in PERMISSIONS:
        perms_by_code[code] = Permission.objects.update_or_create(
            id=pid, defaults={"code": code, "description": desc}
        )[0]

    def grant(role_code: str, codes: set[str] | None) -> None:
        role = roles[role_code]
        wanted = set(perms_by_code) if codes is None else codes
        for code in wanted:
            RolePermission.objects.get_or_create(role=role, permission=perms_by_code[code])

    grant(ROLE_CUSTOMER, CUSTOMER_PERMS)
    grant(ROLE_EMPLOYEE, EMPLOYEE_PERMS)
    grant(ROLE_ADMIN, None)
