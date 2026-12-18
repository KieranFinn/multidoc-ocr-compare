"""Generated from the ordered upstream list. Rebuild this file when updating the base."""

from importlib import import_module

VERSION = "dual_recovery_v1"
NAMES = (
    "complete_names",
    "complete_text",
    "complete_notes",
    "complete_hierarchies",
    "complete_roster_rows",
    "complete_orgs",
    "complete_plates",
    "complete_institution_rows",
    "complete_credit_boundaries",
    "complete_appointment_rows",
    "complete_terms",
    "complete_term_bands",
    "complete_folios",
    "complete_sheet_numbers",
    "complete_runs",
    "complete_signatures",
    "complete_honorifics",
    "complete_addresses",
    "complete_strips",
    "complete_rolelines",
    "complete_endings",
    "complete_panels",
    "complete_credits",
    "complete_foreign",
    "complete_glyphs",
    "complete_pair_marks",
    "complete_registers",
    "complete_title_seams",
    "complete_typelines",
    "complete_summary_rows",
)

PROVIDERS = tuple(import_module(name) for name in NAMES)
