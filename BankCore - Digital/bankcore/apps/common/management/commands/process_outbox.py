from django.core.management.base import BaseCommand

from services.events import publish_outbox, unpublished_age_seconds
from services.mongo import ensure_indexes


class Command(BaseCommand):
    help = "Publish unpublished event_outbox rows to MongoDB (idempotent on event_id)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--skip-indexes", action="store_true")

    def handle(self, *args, **options):
        if not options["skip_indexes"]:
            try:
                ensure_indexes()
            except Exception as exc:  # noqa: BLE001
                self.stderr.write(f"index ensure skipped: {exc}")
        n = publish_outbox(limit=options["limit"])
        age = unpublished_age_seconds()
        self.stdout.write(f"published={n} unpublished_age_seconds={age}")
