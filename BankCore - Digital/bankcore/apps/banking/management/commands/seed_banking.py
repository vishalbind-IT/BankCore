from django.core.management.base import BaseCommand

from apps.banking.seed import seed_banking


class Command(BaseCommand):
    help = "Seed account types and EXTERNAL_FUNDING system account."

    def handle(self, *args, **options):
        seed_banking()
        self.stdout.write(self.style.SUCCESS("Banking catalog seeded."))
