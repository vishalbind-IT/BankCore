from __future__ import annotations

import os

from django.core.management.base import BaseCommand, CommandError

from apps.identity.constants import ROLE_ADMIN
from apps.identity.models import User
from apps.identity.seed import seed_rbac
from services.rbac import assign_role


class Command(BaseCommand):
    help = "Create an admin user from BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD."

    def handle(self, *args, **options):
        email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        if not email or not password:
            raise CommandError("Set BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD.")
        seed_rbac()
        user, created = User.objects.get_or_create(
            email=email,
            defaults={"is_staff": True, "is_superuser": True},
        )
        if created:
            user.set_password(password)
            user.is_staff = True
            user.is_superuser = True
            user.save()
        assign_role(user, ROLE_ADMIN)
        self.stdout.write(self.style.SUCCESS(f"Admin ready: {email} (created={created})"))
