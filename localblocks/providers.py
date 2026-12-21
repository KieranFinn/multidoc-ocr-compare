"""Generated from the ordered upstream list. Rebuild this file when updating the base."""

from importlib import import_module

VERSION = "dual_recovery_v1"
NAMES = (
    "printed.complete_names",
    "printed.complete_text",
    "printed.complete_notes",
    "printed.complete_hierarchies",
    "printed.complete_roster_rows",
    "printed.complete_orgs",
    "printed.complete_plates",
    "printed.complete_institution_rows",
    "printed.complete_credit_boundaries",
    "printed.complete_appointment_rows",
    "printed.complete_terms",
    "printed.complete_term_bands",
    "printed.complete_folios",
    "printed.complete_sheet_numbers",
    "printed.complete_runs",
    "printed.complete_signatures",
    "printed.complete_honorifics",
    "printed.complete_addresses",
    "printed.complete_strips",
    "printed.complete_rolelines",
    "printed.complete_endings",
    "printed.complete_panels",
    "printed.complete_credits",
    "printed.complete_foreign",
    "printed.complete_glyphs",
    "printed.complete_pair_marks",
    "printed.complete_registers",
    "printed.complete_title_seams",
    "printed.complete_typelines",
    "printed.complete_summary_rows",
)

PROVIDERS = tuple(import_module(name) for name in NAMES)
