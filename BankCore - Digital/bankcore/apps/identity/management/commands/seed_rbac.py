from django.core.management.base import BaseCommand

from apps.identity.seed import seed_rbac


class Command(BaseCommand):
    help = "Idempotent seed of roles and permissions."

    def handle(self, *args, **options):
        seed_rbac()
        self.stdout.write(self.style.SUCCESS("RBAC catalog seeded."))
