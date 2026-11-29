"""One place that imports every module's stage/rule registrations (M3 §6.1), so the registry is
complete at API and worker start. Each later module adds ONE import line below."""
from __future__ import annotations

from app.audit import registry
from app.config import settings


def ensure_loaded() -> None:
    """Idempotent. Safe to call from API startup, worker startup and tests."""
    if settings.enable_selftest:
        from app.audit.selftest import register_selftest

        register_selftest()
    # One import per module; registration happens at import time.
    import app.m4.stages  # noqa: F401  (M4)
    import app.mapping.stages  # noqa: F401  (M5)
    import app.m6.stages  # noqa: F401  (M6)
    import app.m7.stages  # noqa: F401  (M7)
    import app.m8.stages  # noqa: F401  (M8)
    import app.m9.stages  # noqa: F401  (M9)
    import app.m10.stages  # noqa: F401  (M10)
    import app.m11.stages  # noqa: F401  (M11)
    registry.validate_registry()
