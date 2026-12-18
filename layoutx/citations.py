# -*- coding: utf-8 -*-
"""正文引文区：排除文献区/页眉页脚后，在 layout 正文块中识别并回链参考文献。"""
import collections
import io
import json
import os
import re
import unicodedata

from metapy import cspan as grammar
from metapy.common import read_unified, load_audit, save_audit
try:
    from .references import first_page_body_uids, reference_region
except ImportError:
    from references import first_page_body_uids, reference_region


def body_blocks(pdata, pages, ref_pages, first_page_body=None):
    first_page_body = first_page_body or {}
    blocks = []
    numeric = footnote = 0
    for p in pages:
        body_uids = first_page_body.get(p)
        if p in ref_pages and body_uids is None:
            continue
        for u in pdata[p]["unified"]:
            if p in ref_pages and u["uid"] not in body_uids:
                continue
            if u.get("cross_page", {}).get("role") == "head":
                continue
            if u["type"] == "Footnote":
                footnote += len(grammar.FOOTNOTE_CITE.findall(u.get("main_text") or ""))
                continue
            if u["type"] != "Text":
                continue
            text = (u.get("main_text") or "").strip()
            if not text:
                continue
            numeric += len(grammar.NUM_LOOSE.findall(text))
            blocks.append((p, u, text))
    return blocks, numeric, footnote


def _dedup_key(page, sentence, citation_text, best):
    def norm(value):
        return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "").casefold()).strip()
    return page, norm(sentence), norm(citation_text)


def extract_citations(doc, out_root, *, index_factory=None, numeric_groups=False):
    doc_dir = os.path.join(out_root, doc)
    meta_path = os.path.join(doc_dir, "metadata.json")
    with io.open(meta_path, encoding="utf-8") as fh:
        meta = json.load(fh)
    refs = meta.get("references") or []
    pages, pdata = read_unified(os.path.join(doc_dir, "unified"))
    ref_pages, head = reference_region(pdata, pages)
    if not refs:
        meta["citation_spans"] = []
        with io.open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=1)
        return [], {"entry_count": 0, "region_pages": sorted(p + 1 for p in ref_pages)}
    ridx = grammar._RefIndex(refs)
    resolver = index_factory(refs) if index_factory else None
    blocks, n_num, n_fn = body_blocks(pdata, pages, ref_pages,
                                      first_page_body_uids(pdata, ref_pages, head))
    numeric_on = n_num >= grammar.NUMERIC_CITE_MIN and n_num > n_fn
    ambiguous = not numeric_on and n_num > 0
    spans = []
    seen = set()
    duplicates_removed = 0
    for page, u, text in blocks:
        for sentence in grammar._sentences(text):
            hits = []
            for kind, rx in grammar._SENT_CITE:
                if kind == "numeric" and not numeric_on:
                    continue
                for match in rx.finditer(sentence):
                    hits.append((match.start(), match.end(), kind, match))
            hits.extend(grammar._paren_hits(sentence))
            if numeric_groups and numeric_on and resolver:
                hits.extend(resolver.group_hits(sentence))
            hits.sort(key=lambda x: x[0])
            last_end = -1
            for start, end, kind, match in hits:
                previous_end = last_end
                if start < last_end:
                    continue
                last_end = end
                authors = year = best = number = None
                candidates = 0
                if kind == "narrative":
                    name = match.group(1)
                    if not grammar._narr_name_ok(name) and name.strip().lower() != "al.":
                        continue
                    year = match.group(2).strip("()")[:5]
                    if not grammar._year_ok(year):
                        continue
                    reverse = grammar._narrative_reverse(sentence, match, ridx)
                    if reverse:
                        start, name = reverse
                        if start < previous_end:
                            continue
                    authors = [name]
                elif kind == "parenthetical":
                    name, year = match
                    authors = [name]
                else:
                    number = match if isinstance(match, tuple) else int(match.group(1))
                    if isinstance(number, int) and ridx.max_num and number > ridx.max_num:
                        continue
                extra = {}
                if resolver is not None:
                    linked, pool, reason = resolver.resolve(
                        kind, (authors or [""])[0], year, sentence[start:end], sentence[:start], number)
                    candidates = len(pool)
                    best = ridx.rows[linked[0]] if linked else None
                    targets = [ridx.rows[i] for i in linked]
                    confidence = "exact" if linked else ("partial" if pool else "unlinked")
                    extra["link_basis"] = reason
                    if pool and not linked:
                        extra["candidate_refs"] = list(pool)
                else:
                    if kind == "numeric":
                        best, candidates = ridx.link_num(number, page + 1)
                        confidence = "exact" if best else "unlinked"
                    else:
                        best, candidates, matched_author, matched_year = ridx.link_ay(name, year, page + 1)
                        confidence = ("exact" if best and matched_author and matched_year
                                      and best["y4"] == year[:4] and grammar._author_matches(name, best)
                                      else "partial" if best and (matched_author or matched_year) else "unlinked")
                    targets = [best] if best else []
                key = _dedup_key(page + 1, sentence, sentence[start:end], best)
                if key in seen:
                    duplicates_removed += 1
                    continue
                seen.add(key)
                spans.append({"page": page + 1, "uid": u["uid"], "kind": kind,
                              "sentence": sentence, "raw": sentence,
                              "citation_text": sentence[start:end], "offset": [start, end],
                              "authors": authors, "year": year,
                              "linked_refs": [{k: row[k] for k in ("index", "num", "uid")} for row in targets],
                              "n_candidates": candidates, "confidence": confidence, **extra})
    meta["citation_spans"] = spans
    with io.open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    validation = {"entry_count": len(spans), "duplicates_removed": duplicates_removed,
                  "num_mode": {"on": numeric_on, "n_num": n_num, "n_fn": n_fn, "ambiguous": ambiguous},
                  "kind_dist": dict(collections.Counter(x["kind"] for x in spans)),
                  "conf_dist": dict(collections.Counter(x["confidence"] for x in spans)),
                  "body_blocks": len(blocks), "excluded_ref_pages": sorted(p + 1 for p in ref_pages)}
    audit = load_audit(doc_dir)
    if resolver is not None:
        validation["link_basis"] = dict(collections.Counter(s["link_basis"] for s in spans))
        validation["numeric_groups"] = bool(numeric_groups)
    audit["cspan"] = validation
    save_audit(doc_dir, audit)
    return spans, validation
