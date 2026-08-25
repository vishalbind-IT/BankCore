"""MongoDB client for derived events. Not a money authority (contract 3.9 / 9.2)."""
from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from pymongo.errors import DuplicateKeyError, PyMongoError

logger = logging.getLogger("bankcore.mongo")

COLLECTIONS = (
    "activity_logs",
    "security_events",
    "api_logs",
    "fraud_events",
    "notification_events",
)

_client = None


class DuplicateEvent(Exception):
    """event_id already present — publisher treats this as success (at-least-once)."""


def _ttl_seconds(collection: str) -> int:
    if collection == "api_logs":
        return int(getattr(settings, "MONGO_TTL_API_LOGS_SECONDS", 7 * 24 * 3600))
    return int(getattr(settings, "MONGO_TTL_EVENTS_SECONDS", 30 * 24 * 3600))


def get_client():
    global _client
    if _client is None:
        from pymongo import MongoClient

        _client = MongoClient(
            getattr(settings, "MONGO_URI", "mongodb://127.0.0.1:27017"),
            serverSelectionTimeoutMS=int(getattr(settings, "MONGO_TIMEOUT_MS", 1500)),
        )
    return _client


def get_db():
    return get_client()[getattr(settings, "MONGO_DB", "bankcore_events")]


def ping() -> tuple[bool, str]:
    try:
        get_client().admin.command("ping")
        return True, "ok"
    except Exception as exc:  # noqa: BLE001
        logger.warning("mongo ping failed: %s", exc)
        return False, "degraded"


def close_client() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None


def ensure_indexes() -> None:
    db = get_db()
    for name in COLLECTIONS:
        col = db[name]
        col.create_index("event_id", unique=True, name="uq_event_id")
        try:
            col.create_index(
                "timestamp",
                name="ttl_timestamp",
                expireAfterSeconds=_ttl_seconds(name),
            )
        except PyMongoError as exc:
            logger.info("ttl index exists or differs on %s: %s", name, exc)
        col.create_index([("user_id", 1), ("timestamp", -1)], name="idx_user_timestamp")
        col.create_index("correlation_id", name="idx_correlation")
        col.create_index([("event_type", 1), ("timestamp", -1)], name="idx_type_timestamp")


class MongoSink:
    """Production sink. HTTP request handlers MUST NOT call this (contract 9.3)."""

    def insert_event(self, collection: str, document: dict[str, Any]) -> None:
        if collection not in COLLECTIONS:
            raise ValueError(f"Unknown event collection: {collection}")
        try:
            get_db()[collection].insert_one(document)
        except DuplicateKeyError as exc:
            raise DuplicateEvent() from exc
