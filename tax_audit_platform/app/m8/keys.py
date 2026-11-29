"""Stage key of M8 (kept tiny so rule modules and the stage module never import each other)."""
STAGE = "m8.statements"
MODULE = "M8"
PROVIDER = "fs_adjustments"  # M3 digest provider name: accepted adjustments are frozen into the run
CLOSING_STOCK_INPUT = "inventory.closing_stock_value"
