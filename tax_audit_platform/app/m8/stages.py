"""Importing this module registers M8 input defaults, digest provider, requirement, rules and stage (called from ``app.audit.registry_loader``)."""
from app.m8 import appliers, defaults, rules, stage  # noqa: F401
