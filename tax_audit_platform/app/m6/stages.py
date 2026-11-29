"""Importing this module registers M6's input defaults, rules and stage (called from ``app.audit.registry_loader``)."""
from app.m6 import defaults, rules_cash, rules_dup, rules_int, rules_pat, rules_sub, stage  # noqa: F401
