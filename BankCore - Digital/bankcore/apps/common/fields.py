"""UUID primary keys stored as CHAR(36) to match docs/schema.sql."""
from __future__ import annotations

import uuid

from django.db import models


def new_uuid() -> str:
    return str(uuid.uuid4())


class UUID36Field(models.CharField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 36)
        kwargs.setdefault("default", new_uuid)
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        kwargs.pop("max_length", None)
        if kwargs.get("default") is new_uuid:
            kwargs.pop("default")
        return name, path, args, kwargs
