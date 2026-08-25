"""Load Django once so FastAPI can share ORM/settings. Call from lifespan."""
from __future__ import annotations

import os
import sys
from pathlib import Path

_READY = False


def ensure_django() -> None:
    global _READY
    if _READY:
        return
    root = Path(__file__).resolve().parent.parent
    bankcore = root / "bankcore"
    for path in (str(root), str(bankcore)):
        if path not in sys.path:
            sys.path.insert(0, path)
    os.environ.setdefault(
        "DJANGO_SETTINGS_MODULE",
        os.environ.get("DJANGO_SETTINGS_MODULE", "config.settings.development"),
    )
    import django

    django.setup()
    _READY = True
