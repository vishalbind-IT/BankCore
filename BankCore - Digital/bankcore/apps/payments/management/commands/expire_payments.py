from django.core.management.base import BaseCommand

from services.payments import expire_initiated_payments


class Command(BaseCommand):
    help = "CAS INITIATED collect payments past expires_at to EXPIRED (no ledger)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        n = expire_initiated_payments(limit=options["limit"])
        self.stdout.write(f"expired={n}")
