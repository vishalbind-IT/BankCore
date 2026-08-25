from django.core.management.base import BaseCommand

from services.risk import scan_recent


class Command(BaseCommand):
    help = "Scan recent posts/lockouts for explainable risk reviews. Never blocks money."

    def handle(self, *args, **options):
        n = scan_recent()
        self.stdout.write(f"reviews_opened={n}")
