"""Importing this module registers M10 input defaults, requirement, rules and stage (called from ``app.audit.registry_loader``)."""
from app.m10 import credits, defaults, rules, stage  # noqa: F401
