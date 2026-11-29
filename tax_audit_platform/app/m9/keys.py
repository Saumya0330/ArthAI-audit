"""Keys of M9 (kept tiny so rule modules and the stage module never import each other)."""
STAGE = "m9.gst"
MODULE = "M9"
PORTAL_PROVIDER = "m9_portal_files"  # M3 digest providers: the current parsed portal files and the auditor's match decisions
DECISION_PROVIDER = "m9_match_decisions"
SOURCE_KIND = "gst_portal"  # source_file.kind of an uploaded portal file
FALLBACK_AFTER_FY_MONTHS = 8  # April to the 30 November cut-off of a 31 March year end
