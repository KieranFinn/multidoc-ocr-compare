"""Offline, single-document extraction and evidence-based A/B selection.

Callers supply the two independent outputs, a live PDF, and the stored OCR reader.
The bridge to an existing snapshot is explicit. No persistence or comparison code
is invoked by this module. Never pass patches between different reference lists.
"""
from copy import deepcopy
import re

from printed import complete_names
from printed import complete_text
from printed import complete_notes
from printed import complete_hierarchies
from printed import complete_roster_rows
from printed import complete_orgs
from printed import complete_plates
from printed import complete_institution_rows
from printed import complete_credit_boundaries
from printed import complete_appointment_rows
from printed import complete_terms
from printed import complete_term_bands
from printed import complete_folios
from printed import complete_sheet_numbers
from printed import complete_runs
from printed import complete_signatures
from printed import complete_honorifics
from printed import complete_addresses
from printed import complete_strips
from printed import complete_rolelines
from printed import complete_endings
from printed import complete_panels
from printed import complete_credits
from printed import complete_foreign
from printed import complete_glyphs
from printed import complete_pair_marks
from printed import complete_registers
from printed import complete_title_seams
from printed import complete_typelines
from printed import complete_summary_rows
from printed import complete_references
from printed import print_choice
from printed import reference_pages
from printed import physical_alternatives
from printed import dual_selection

VERSION = "dual_recovery_v1"
PROVIDERS = (
    complete_names, complete_text, complete_notes, complete_hierarchies, complete_roster_rows, complete_orgs,
    complete_plates, complete_institution_rows, complete_credit_boundaries, complete_appointment_rows, complete_terms, complete_term_bands, complete_folios, complete_sheet_numbers, complete_runs,
    complete_signatures, complete_honorifics, complete_addresses, complete_strips, complete_rolelines, complete_endings, complete_panels, complete_credits, complete_foreign, complete_glyphs,
    complete_pair_marks, complete_registers, complete_title_seams, complete_typelines, complete_summary_rows,
)
RULES = tuple(rule for provider in PROVIDERS for rule in provider.RULES) + complete_references.RULES


def start(stable, rebuilt, rebuilt_audit, pdf, units, pages, page_size, *, locked=(), disabled=()):
    regions = physical_alternatives.extract(pdf, pages, units)
    challenger, chosen, evidence = dual_selection.compete(
        stable, rebuilt, rebuilt_audit, pdf, units, regions, locked=locked, disabled=disabled)
    article = print_choice.Article(pdf, units, regions, page_size)
    return article, challenger, chosen, evidence


def recover(prior, article, *, locked=(), hard=(), disabled=(), flow=None):
    """Return B, the selection and an audit. Keep related names and affiliations together."""
    alt, result, log = print_choice.decide(
        prior, article, PROVIDERS, locked=locked, hard=hard, disabled=disabled)
    ref_log = []
    if prior.get("references"):
        a, b, ref_log = complete_references.choose(
            prior["references"], flow or reference_pages.build(article),
            locked="references" in set(locked) | set(hard), disabled=disabled)
        alt["references"] = complete_references.apply(prior["references"], a)
        result["references"] = complete_references.apply(prior["references"], b)
    return alt, result, dict(version=VERSION, fields=log, references=ref_log)


def _verify_snapshot(snapshot, stable, choice, name, changes, article):
    """Two pre-existing extractors can disagree only in tightly bounded ways here."""
    if article is None or not changes or name not in changes or name not in ("abstract","abstract_en"):
        return
    proof = changes[name]
    actual = dual_selection.value(snapshot, name)
    initial = dual_selection.value(stable, name)
    proposed = dual_selection.value(choice, name)
    if not actual or not initial or not proposed or initial != proof.get("before"):
        return
    if actual == initial:
        reason = "different_provenance"
    elif (proof["rule"] == "abstract_missing_end" and initial.startswith(actual)
          and re.fullmatch(r"\s*#{1,4}\s*<abstract>\s*",initial[len(actual):],re.I)
          and proposed.startswith(actual)):
        reason = "unattached_abstract_label"
    elif (name == "abstract" and proof["rule"] == "abstract_opening_area"
          and actual.endswith(initial) and initial == dual_selection.value(snapshot,"abstract_en")
          and re.fullmatch(r"[*†‡ ]*[A-Za-z &.-]+(?:College|University)\s+ABSTRACT\s+",
                           actual[:-len(initial)],re.I)
          and not re.search("[가-힣]",initial) and len(re.findall("[가-힣]",proposed))>=60):
        reason = "duplicated_foreign_abstract"
    else:
        return
    ok, checks = dual_selection.attest(name,actual,proposed,proof,article.pdf,article.units)
    if ok:
        return dict(reason=reason, rule=proof["rule"], previous=actual, stable=initial,
                    physical=checks, page=proof["page"])


def project(snapshot, stable, choice, evidence, *, changes=None, article=None, checks=None):
    """Replay only approved groups after comparing the old value. Reject ambiguous rows."""
    if not stable.get("doc") or stable["doc"] != choice.get("doc") or stable["doc"] != snapshot.get("doc"):
        raise ValueError("different documents")
    merged = deepcopy(snapshot)
    for group in evidence["groups"]:
        if group["selected"] == "B":
            for name in group["fields"]:
                if merged.get(name) != stable.get(name) and merged.get(name) != choice.get(name):
                    result = _verify_snapshot(snapshot,stable,choice,name,changes,article)
                    if not result:
                        raise ValueError("different initial value for "+name)
                    if checks is not None:
                        checks[name] = result
                merged[name] = deepcopy(choice[name])
    for review in evidence["references"]:
        if review["selected"] == "B":
            matches = [j for j, row in enumerate(merged["references"])
                       if row["uid"] == review["uid"] and row["raw"] == review["raw"]]
            i = review["index"]
            if len(matches) != 1 or merged["references"][matches[0]] not in (
                    stable["references"][i], choice["references"][i]):
                raise ValueError("reference not uniquely attributable")
            merged["references"][matches[0]] = deepcopy(choice["references"][i])
    return merged



def snapshot_terms(snapshot, prior, article, *, locked=(), hard=(), disabled=()):
    """Check divergent keyword lists locally. A successful correction must also agree with the rerun."""
    divergent={field for field in ("keywords","keywords_en") if snapshot.get(field)!=prior.get(field)}
    if not divergent:
        return {},{},[]
    alt,selected,log=print_choice.decide(snapshot,article,(complete_term_bands,),
                                        locked=locked,hard=hard,disabled=disabled)
    changed={f for f in divergent if selected.get(f)!=snapshot.get(f)}
    match={f for f in changed if selected.get(f)==prior.get(f)}
    audit=[]
    for value in log["decisions"]:
        fields=set(value["fields"])
        if not fields & divergent:continue
        if value["choice"]=="B" and not fields<=match:
            match-=fields
            value=dict(value,choice="A",check=dict(value["check"],reason="different_reconstruction"))
        audit.append(value)
    return ({f:deepcopy(alt[f]) for f in divergent if alt.get(f)!=snapshot.get(f)},
            {f:deepcopy(selected[f]) for f in match},audit)

