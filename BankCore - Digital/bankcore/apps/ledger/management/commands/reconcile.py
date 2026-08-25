from __future__ import annotations

import json
import sys

from django.core.management.base import BaseCommand

from services.reconciliation import public_run, reconcile


class Command(BaseCommand):
    help = (
        "Read-only ledger reconciliation. Detects I1/I2/I4 mismatches. "
        "Never rewrites accounts.balance or ledger_entries."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit 2 when status is MISMATCH, 1 when ERROR.",
        )

    def handle(self, *args, **options):
        run = reconcile()
        body = public_run(run, include_mismatches=True)
        self.stdout.write(json.dumps(body, default=str))
        if options["strict"]:
            if run.status == "ERROR":
                sys.exit(1)
            if run.status == "MISMATCH":
                sys.exit(2)
