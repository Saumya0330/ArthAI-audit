"""Importing this module registers M9 input defaults, digest providers, rules and stage (called from ``app.audit.registry_loader``)."""
from app.m9 import defaults, rules, stage  # noqa: F401
