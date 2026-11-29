"""Importing this module registers every M4 stage and rule (called from ``app.audit.registry_loader``)."""
from app.m4 import (  # noqa: F401
    appliers,
    prior_year, rules_inv, rules_ob, rules_party, rules_tb, stage_inv, stage_ob, stage_party, stage_tb,
)
