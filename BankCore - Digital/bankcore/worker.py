"""Background worker.

Collect expiry (CAS INITIATED → EXPIRED) and outbox drain to Mongo.
Money HTTP never waits on this process.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")

import django  # noqa: E402

django.setup()

from django.db import close_old_connections  # noqa: E402

logger = logging.getLogger("bankcore.worker")


def main() -> None:
    interval = int(os.environ.get("WORKER_HEARTBEAT_SECONDS", "30"))
    logger.info("worker started", extra={"simulation": True, "interval": interval})
    try:
        from services.mongo import ensure_indexes

        ensure_indexes()
        logger.info("mongo event indexes ensured")
    except Exception:
        logger.exception("mongo index ensure failed (will retry on publish)")

    while True:
        close_old_connections()
        try:
            from services.payments import expire_initiated_payments

            n = expire_initiated_payments(limit=100)
            if n:
                logger.info("expired collect payments", extra={"count": n, "simulation": True})
        except Exception:
            logger.exception("collect expiry failed")
        try:
            from services.events import publish_outbox, unpublished_age_seconds

            published = publish_outbox(limit=200)
            age = unpublished_age_seconds()
            if published:
                logger.info("outbox published", extra={"count": published, "simulation": True})
            if age is not None and age >= 60:
                logger.warning(
                    "unpublished outbox age",
                    extra={"age_seconds": int(age), "simulation": True},
                )
        except Exception:
            logger.exception("outbox drain failed")
        try:
            from services.risk import scan_recent

            n = scan_recent()
            if n:
                logger.info("risk reviews opened", extra={"count": n, "simulation": True})
        except Exception:
            logger.exception("risk scan failed")
        logger.info("worker heartbeat")
        time.sleep(interval)


if __name__ == "__main__":
    main()
