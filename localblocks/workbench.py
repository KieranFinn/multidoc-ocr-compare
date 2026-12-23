"""Input-only front end for one source article.

The only reusable objects are immutable layout definitions in this distribution.
No process-global list of papers or earlier fields is needed.
"""
import datetime
from copy import deepcopy
import json
import shutil
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from layoutx import abstracts, citations, extended, extract, fingerprint, masthead, references, source_boundaries
from metapy import abstract_doc, issue_doc
from metapy.common import load_audit,save_audit

@lru_cache(maxsize=1)
def structural_keys():
    source=Path(extract.__file__).parent/"clusters.json"
    pairs=json.loads(source.read_bytes())["cluster_list"]
    return MappingProxyType({tuple(item["key"]):item["cluster_id"] for item in pairs})

def printed_issue(key,scratch):
    return issue_doc(key,scratch,source_only=True)


def initial(key,article,pdf,scratch,*,page,disabled=()):
    import fitz
    from .bibliography import Reader
    with fitz.open(pdf) as source:
        reader=Reader(source, page, disabled)
        return _initial(key,article,pdf,scratch,reader,page=page,source=source)


def _initial(key,article,pdf,scratch,reader,*,page=None,source=None):
    """Run the cold front, reference, summary and citation stages in one private workspace."""
    article=Path(article)
    # Legacy PDF crop readers resolve uploads/ next to out/. Keep both in
    # the same private tree so a third file can never win an OCR tie.
    upload=Path(scratch)/"uploads"
    upload.mkdir()
    local=upload/(key+".pdf")
    try:
        local.hardlink_to(pdf)
    except OSError:
        shutil.copyfile(pdf,local)
    scratch=str(Path(scratch)/"out")
    Path(scratch).mkdir()
    temporary=Path(scratch)/key
    temporary.mkdir(exist_ok=False)
    work=str(temporary)
    # A populated workbench may contain edits, histories and review files.
    # The source for the first pass is a fresh directory of OCR layers only.
    extended._link_inputs(str(article),work,pages_only=True)
    extract.configure(scratch,scratch)
    # Even the empty private folder is never queried for a historical field.
    extract._PRIOR_CACHE[extract.ROOT,key]={}
    fingerprint.configure(scratch)
    geometry=fingerprint.fingerprint(key)
    layout=extract.extract(geometry,structural_keys())
    extended._write(work,extended._base_metadata(key,layout))
    layout=extended._recover_front_fields(key,scratch,work,layout,{})
    extended._write(work,extended._base_metadata(key,layout))
    references.extract_footnotes(key,scratch)
    references.extract_references(key,scratch,reader=reader)
    extended._recover_references(key,scratch,work,{})
    abstracts.extract_abstracts(key,scratch,source_pdf=str(pdf))
    extended._recover_scalar_fields(key,scratch,work,{},("abstract","abstract_en"),abstract_doc)
    paragraph=extended._read(work)
    for field in ("keywords","keywords_en"):
        if not layout.get(field) and paragraph.get(field):layout[field]=paragraph[field]
    journal=masthead.extract_masthead(key,scratch,source_only=True)
    if journal:
        audit=load_audit(work);audit["issue"]=journal[1];save_audit(work,audit)
    extended._recover_scalar_fields(key,scratch,work,{},("journal","journal_en","year","volume","issue","pages"),printed_issue)
    merged=extended._read(work)
    for f in extended.LAYOUT_FIELDS:merged[f]=layout.get(f)
    for f in ("layout","abstain","abstain_reason"):merged[f]=layout.get(f)
    audit=load_audit(work)
    raw_summaries={f:deepcopy(merged.get(f)) for f in ("abstract","abstract_en")}
    audit["source_boundaries"]=source_boundaries.reconcile(merged,work,str(pdf),disabled=())
    # Finalize the reference sequence before resolving a single body citation.
    reader.complete(merged,audit)
    if page is not None and source is not None:
        from . import reference_sections
        reference_sections.reconcile(merged, audit, page, source)
    extended._write(work,merged)
    save_audit(work,audit)
    from . import links
    citations.extract_citations(key,scratch,
                                index_factory=links.Index if links.FEATURE not in reader.disabled else None,
                                numeric_groups=links.GROUPS not in reader.disabled)
    merged=extended._read(work)
    audit=load_audit(work)
    merged["generated"]=datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    audit["source_fingerprint"]=geometry
    return merged,audit,raw_summaries
