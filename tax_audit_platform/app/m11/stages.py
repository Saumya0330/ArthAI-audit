"""Importing this module registers the M11 stage and rules (called from ``app.audit.registry_loader``)."""
from app.m11 import computed, providers, rules, stage  # noqa: F401
