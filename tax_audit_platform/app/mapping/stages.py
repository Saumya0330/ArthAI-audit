"""Importing this module registers M5's stage, rules, stage requirement and suggestion appliers
(called from ``app.audit.registry_loader``)."""
from app.mapping import integration, stage_review  # noqa: F401
