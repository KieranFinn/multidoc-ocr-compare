"""Stateless, single-document candidate generation. Python 3.10+, stdlib only."""

from __future__ import annotations

import re
from time import perf_counter_ns

from .agreement import support
from .core import (
    FIELDS,
    LISTS,
    Bundle,
    Group,
    _article_cache,
    confidence,
    elapsed,
    flat,
    norm,
    project,
)
from .credits import affiliations, english, korean, relations
from .index import Index, window_pages
from .references import materialize, references
from .roles import role_features
from .serial import scan, serial
from .summary import summaries, terms
from .titles import titles

__all__ = ["generate", "materialize", "window_pages", "FIELDS"]


PAGE_FEATURES = frozenset(
    [
        "another_size",
        "avg",
        "both_overlap",
        "byline_best",
        "byline_full",
        "byline_native",
        "consecutive",
        "contains_job",
        "contrast",
        "edge_only",
        "head_native",
        "joined_gap",
        "label_full",
        "label_native",
        "margin_count",
        "miss",
        "native",
        "native_pages",
        "native_window",
        "ocr_full",
        "one",
        "ordered",
        "other_count_gap",
        "pair",
        "parts_with_digits",
        "ratio",
        "ref_adjacent",
        "ref_all",
        "ref_gaps",
        "ref_low",
        "ref_native",
        "ref_onlyone",
        "repeat_margin",
        "same",
        "sources",
        "tail_native",
        "terminal_mark",
        "unit_mentions",
        "windows_complete",
    ]
)


def _prior(base, initial, decision, audit):
    """Unranked, typed, recoverable 86 options for an offline comparison.
    A history of internal experiments is never an input."""
    pools = {f: ([base[f], initial[f]] if base[f] != initial[f] else [base[f]]) for f in FIELDS}
    for o in decision.get("offers") or ():
        if isinstance(o, dict) and o.get("value") and o.get("lang") in ("ko", "en", "lat"):
            pools["TITLE_EN" if o["lang"] in ("en", "lat") else "TITLE"].append(o["value"])
    for f in FIELDS[:6]:
        issue = audit.get("issue") or {}
        for v in sorted(issue.get(f.lower() + "_candidates") or ()):
            if f == "VOLUME" and not v.startswith(("vol:", "kwan:")):
                continue
            pools[f].append(v.removeprefix("vol:").removeprefix("kwan:"))
    changed = (audit.get("source_boundaries") or {}).get("changes") or {}
    if isinstance(changed, dict):
        for f in FIELDS:
            if f in LISTS:
                continue
            q = changed.get(f.lower())
            if isinstance(q, dict) and (s := flat(q.get("before"))):
                pools[f].append(s)
    for f in FIELDS:
        if f not in LISTS:
            pools[f] = list(dict.fromkeys(pools[f]))
    return pools


class Worker:
    def __init__(self, meta, decision, initial, audit, document, pages, n):
        self.initial_meta = initial
        self.meta = meta
        self.decision = decision
        self.audit = audit
        self.pairs = []
        self.english_units = []
        self.base = project(meta)
        self.initial = project(initial)
        self.ix = Index(meta, audit, document, pages, n)
        self.groups = {f: Group(f) for f in FIELDS}
        self.result = Bundle(self.base, _prior(self.base, self.initial, decision, audit), self.groups)
        self.result.info.update(
            page_count=n,
            observed=sorted(self.ix.rows),
            missing=self.ix.missing,
            extra=self.ix.extra,
            invalid_frames=self.ix.bad_boxes,
            upstream_abstain=bool(meta.get("abstain")),
            blocks=len(self.ix.by_uid),
            rows=len(self.ix.by_row),
        )

    def seed(self, f):
        g = self.groups[f]
        v = self.base[f]
        spans = []
        ix = self.ix
        if v:
            q = self.meta.get(f.lower())
            cf = confidence(q)
            if f.startswith("AUTHOR"):
                en = f.endswith("_EN")
                for a in self.meta.get("authors") or ():
                    name = flat(a.get("roman" if en else "name"))
                    if not name:
                        continue
                    cf = confidence(a)
                    spans += ix.byline(a, name, en)
            elif f == "AFFILIATION":
                for v0 in v:
                    k = norm(v0)
                    if not k:
                        continue
                    b = next((b for b in ix.by_page.get(1, ()) if len(b.text) < 650 and k in b.key), None)
                    if b:
                        spans += ix.locate(b, v0)[:1]
            elif f.startswith("KEYWORD"):
                key = norm(v[0])
                b = next((b for b in ix.keywords if key and key in b.key), None)
                if b:
                    spans = [b.find(v[0])]
            else:
                b = ix.anchor(q, v, 1)
                if b:
                    spans = ix.locate(b, v if len(v) < 350 else v[:48])
                    if (
                        f.startswith("ABSTRACT")
                        and isinstance(q, dict)
                        and isinstance(q.get("confidence"), dict)
                    ):
                        ids = q["confidence"].get("body_uids") or ()
                        if len(ids) > 1 and ids[-1] in ix.by_uid:
                            spans.append(ix.by_uid[ids[-1]].span())
            g.offer(v, "keep", 10000, spans, features={"confidence": cf})
        other = self.initial[f]
        if other and other != v:
            # Recovery before the local reader can expose a full body paragraph,
            # an editorial heading as a byline, or a sentence as a unit.
            if (
                v
                and f in ("TITLE", "TITLE_EN")
                and len(other) > max(150, 3 * len(v))
                and len(re.findall(r"다[.]|[.]\s+[A-Z]", other)) >= 2
            ):
                return
            if v and f in ("AUTHOR", "AUTHOR_EN") and len(other) == 1:
                title = self.base["TITLE" if f == "AUTHOR" else "TITLE_EN"]
                if title and norm(other[0]) == norm(title):
                    return
            if (
                v
                and f == "AFFILIATION"
                and any(
                    re.search(r"(?:임을|함을|였으며|때문에|할\s+수\s+있|[가-힣]니다[.])", s) for s in other
                )
            ):
                return
            q = self.initial_meta.get(f.lower())
            b = ix.anchor(q, other, 1) if isinstance(other, str) else None
            evidence = [b.span()] if b else []
            if not evidence and f.startswith("AUTHOR"):
                for a in self.initial_meta.get("authors") or ():
                    name = flat(a.get("roman" if f.endswith("_EN") else "name"))
                    if name:
                        evidence += ix.byline(a, name, f.endswith("_EN"))[:1]
            if not evidence and f.startswith("KEYWORD"):
                piece = norm(other[0])
                evidence = [s.span() for s in ix.keywords if piece and piece in s.key][:2]
            if not evidence and f == "AFFILIATION":
                parts = [norm(t) for t in other]
                evidence = [
                    s.span()
                    for s in ix.by_page.get(1, ())
                    if len(s.text) < 450 and any(p and p in s.key for p in parts)
                ][:4]
            g.offer(other, "initial", 77, evidence, features={"confidence": confidence(q)})


def generate(
    meta,
    decision=None,
    initial_meta=None,
    audit=None,
    *,
    document=None,
    pages=None,
    page_count=None,
    context="hybrid",
):
    """Use the actual extract_one() return tuple, plus resident source-window/8
    and/or a 1-based unified page mapping. Missing pages are explicit. No I/O.
    An optional callable must only expose data already resident in the worker.
    """
    token = _article_cache.set({})
    try:
        return _generate(meta, decision, initial_meta, audit, document, pages, page_count, context)
    finally:
        _article_cache.reset(token)


def generate_indexed(
    meta,
    decision=None,
    initial_meta=None,
    audit=None,
    *,
    document=None,
    pages=None,
    page_count=None,
    context="hybrid",
):
    """Private gate-only path. Reuse the transient index through evidence selection."""
    if _article_cache.get() is not None:
        return _generate(
            meta, decision, initial_meta, audit, document, pages, page_count, context, indexed=True
        )
    token = _article_cache.set({})
    try:
        return _generate(
            meta, decision, initial_meta, audit, document, pages, page_count, context, indexed=True
        )
    finally:
        _article_cache.reset(token)


def _generate(meta, decision, initial_meta, audit, document, pages, page_count, context, indexed=False):
    start = perf_counter_ns()
    decision = decision or {}
    audit = audit or {}
    document = document or {}
    if document.get("source") and decision.get("source") and document["source"] != decision["source"]:
        raise ValueError("source window and decision refer to different inputs")
    n = page_count or document.get("count") or (audit.get("printed_serial") or {}).get("file_pages")
    if not n and isinstance(pages, (list, tuple)):
        n = len(pages)
    if not n or not isinstance(n, int) or n < 1:
        raise ValueError("page_count or a page-count-bearing worker object required")
    if document.get("count", n) != n:
        raise ValueError("inconsistent page count")
    if context not in ("hybrid", "blocks", "fixed"):
        raise ValueError(context)
    z = Worker(meta, decision, initial_meta or meta, audit, document, pages, n)
    result = z.result
    times = result.timings
    times["index"] = elapsed(start)
    t = perf_counter_ns()
    bag = scan(z)
    times["imprint_shared"] = elapsed(t)
    for f in (
        *FIELDS[:6],
        "AUTHOR",
        "AUTHOR_EN",
        "AFFILIATION",
        "TITLE",
        "TITLE_EN",
        "ABSTRACT",
        "ABSTRACT_EN",
        "KEYWORD",
        "KEYWORD_EN",
        "REFERENCE",
    ):
        t = perf_counter_ns()
        loc = len(result.local)
        if f != "REFERENCE":
            z.seed(f)
        if f in FIELDS[:6]:
            serial(z, f, bag)
        elif f == "AUTHOR":
            korean(z)
        elif f == "AUTHOR_EN":
            english(z)
        elif f == "AFFILIATION":
            affiliations(z)
            relations(z)
        elif f.startswith("TITLE"):
            titles(z, f)
        elif f.startswith("ABSTRACT"):
            summaries(z, f)
        elif f.startswith("KEYWORD"):
            terms(z, f)
        elif f == "REFERENCE":
            references(z)
        if f != "REFERENCE":
            z.ix.physical(z.groups[f])
        z.groups[f].finish(n, context)
        for j in range(loc, len(result.local)):
            g = result.local[j]
            if f != "REFERENCE":
                z.ix.physical(g)
            if indexed and f == "REFERENCE":
                # The classifier and proof router only need the per-channel witness counts
                # for alternate readings. Keep full candidate exports on the public path.
                if g.kind == "entry":
                    for c in g.choices[1:]:
                        if "entry_reading" in c.methods:
                            lanes = {s.src.channel for s in c.spans}
                            c.features.update(
                                ocr_count=len(lanes.intersection(("dots", "mineru", "paddle"))),
                                native=int("pdf" in lanes),
                            )
                g._keys.clear()
            else:
                g.finish(n, context)
        times[f] = elapsed(t)
    # Consume resident pages once. Keep only numeric signals on the bundle.
    t = perf_counter_ns()
    z.ix.page_text = {} if indexed else None
    result.page_signals = support(
        result.original, result.info, z.ix.resident, PAGE_FEATURES, z.ix.page_text
    )
    role_rows = role_features(result.original, result.info, z.ix.resident)
    for field, signals in role_rows.items():
        result.page_signals[field].update(signals)
    times["page_signals"] = elapsed(t)
    times["total"] = elapsed(start)
    return (result, z.ix) if indexed else result
