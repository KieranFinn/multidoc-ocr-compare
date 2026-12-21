"""Offline candidate arbitration. Neither extractor nor registry is imported here."""
import re
import unicodedata
from copy import deepcopy
from collections import Counter

GROUPS = (("title",), ("title_en",), ("abstract",), ("abstract_en",),
          ("authors","affiliations"), ("keywords","keywords_en"))
VERSION = "physical_choice_v1"


def letters(s):
    return "".join(c for c in unicodedata.normalize("NFKC",s or "").casefold() if c.isalnum())


def value(m, f):
    v = m.get(f)
    return v.get("value") if isinstance(v,dict) else v


def attest(field, prior, candidate, trace, pdf, units):
    """Read the underlying PDF text anew, independent of B's OCR votes."""
    ev = trace["evidence"]
    n = trace["page"]
    evidence = {}
    sources = {}

    def read(page):
        if page not in sources:
            ch = {}
            for unit in units(page):
                for r in unit.get("readings") or ():
                    ch.setdefault(r.get("ch"), []).append(letters(r.get("text")))
            words = pdf[page-1].get_text("words",sort=True)
            sources[page] = ("".join(letters(w[4]) for w in words),ch)
        return sources[page]

    def voted(s, page):
        t, ch = read(page)
        needle = letters(s)
        return [k for k,v in ch.items() if needle and any(needle in part for part in v)]

    if not candidate or prior == candidate:
        return False, {"reason":"empty_or_unchanged"}
    if field in ("authors","affiliations"):
        names = [p["name"] for p in candidate] if field == "authors" else candidate
        text, _ = read(n)
        if field == "authors" and len(set(map(letters,names))) != len(names):
            return False, {"reason":"duplicate"}
        checks = []
        for name in names:
            key = letters(name)
            channels = voted(name,n)
            hit = key in text
            parts = [letters(x) for x in re.split(r"[\s,]+",name) if len(letters(x))>=3]
            whole = bool(parts) and all(p in text for p in parts)
            checks.append([name, hit, channels, whole])
        ok = all(hit or whole or len(ch)>=2 for _,hit,ch,whole in checks)
        return ok, {"names_or_units": checks}
    if field.startswith("keywords"):
        pages = ev.get("pages") or [n]
        if ev.get("next_page"):
            pages = list(pages)+[ev["next_page"]]
        text = "".join(read(p)[0] for p in pages)
        hits = [[term,letters(term) in text,[k for p in pages for k in voted(term,p)]] for term in candidate]
        return all(hit or ch for _,hit,ch in hits), {"terms":hits}
    if not isinstance(candidate,str) or not letters(candidate):
        return False, {"reason":"bad_text"}
    frames = ev.get("sections") or [ev]
    pages = [v.get("page",n) for v in frames]
    rows = [row for frame in frames for row in frame.get("rows",[])]
    if not rows:
        votes = voted(candidate,n)
        return len(votes)>=2, {"ocr_only":votes}
    # Count physical characters per baseline inside each proposed box.
    # Missing fonts or an ungrounded proposal default to the stable engine.
    physical = []
    for p,frame in zip(pages,frames):
        page = pdf[p-1]
        tp = page.get_textpage()
        for row in frame["rows"]:
            x,y,x2,y2 = row["box"]
            box = (x-2,y-2,x2+2,y2+2)
            observed = letters(page.get_textbox(box,textpage=tp))
            physical.append(observed)
    raw = "".join(letters(r["text"]) for r in rows)
    a,b = letters(prior),letters(candidate)
    observed = "".join(physical)
    evidence = dict(pages=pages, rows=len(rows), physical_chars=len(observed),
                    before_unseen=sum((Counter(a)-Counter(raw)).values()),
                    after_unseen=sum((Counter(b)-Counter(raw)).values()),
                    omitted_before=sum((Counter(raw)-Counter(a)).values()),
                    omitted_after=sum((Counter(raw)-Counter(b)).values()))
    if not raw or not observed or sum((Counter(b)-Counter(observed)).values()) > max(3,len(b)//25):
        return False, dict(evidence,reason="unverified_glyphs")
    if evidence["after_unseen"]>max(3,len(b)//40):
        return False, dict(evidence,reason="outside_zone")
    if a==raw and b!=raw and a!=b and ev.get("typographic_runs")==[]:
        return False, dict(evidence,reason="stable_matches_print")
    if field.startswith("abstract") and len(b)<55:
        return False, dict(evidence,reason="short_paragraph")
    if field.startswith("title") and re.search(r"(?i)@|https?://|(?:^|\s)abstract\s*:",candidate):
        return False, dict(evidence,reason="foreign_boundary")
    if field.startswith("title") and not ev.get("following"):
        return False, dict(evidence,reason="no_end_boundary")
    return True, evidence


def select(stable, rebuilt, changes, pdf, units, *, locked=(), disabled=()):
    """No in-place mutation. A group either wins intact or stays on A."""
    out = deepcopy(stable)
    log = []
    for group in GROUPS:
        delta = [f for f in group if value(stable,f)!=value(rebuilt,f)]
        if not delta:
            continue
        checks = {}
        for f in delta:
            proof = changes.get(f) or {}
            if (set(group).intersection(locked) or proof.get("rule") in disabled or
                    proof.get("before")!=value(stable,f) or not proof.get("evidence")):
                checks[f] = False, {"reason":"frozen_or_unproven"}
            else:
                checks[f] = attest(f,value(stable,f),value(rebuilt,f),proof,pdf,units)
        use = all(v[0] for v in checks.values())
        if use:
            for f in delta:
                out[f] = deepcopy(rebuilt[f])
        log.append(dict(group=group, fields=delta, selected="B" if use else "A", checks=checks))
    return out,log


def compare_regions(stable, challenger, changes, regions, pdf, units, *, locked=(), disabled=()):
    """Keep the unscreened region stream separate from the reconstructed proposal."""
    selected,log = select(stable,challenger,changes,pdf,units,locked=locked,disabled=disabled)
    region_log = {}
    for field, options in regions.items():
        a = value(stable, field)
        if not a:
            continue
        records = []
        for index, option in enumerate(options):
            t = option["value"]
            if t == a:
                status = "same"
            elif field in locked:
                status = "protected"
            elif t == value(selected,field) and t != a:
                status = "B"
            elif letters(t) == letters(a):
                status = "A_keep_typography"
            else:
                # Each candidate needs independent, material evidence of
                # an error in A. A shorter block is often one title line.
                status = "A_no_defect_proof"
                if field.startswith("title"):
                    page=pdf[option["page"]-1]
                    lines=option["lines"]
                    left=min(r["box"][0] for r in lines)
                    top=min(r["box"][1] for r in lines)
                    right=max(r["box"][2] for r in lines)
                    bottom=max(r["box"][3] for r in lines)
                    gap=max(r["size"] for r in lines)*2.2
                    context=page.get_textbox((max(0,left-.33*page.rect.width),max(0,top-gap),
                                              min(page.rect.width,right+.33*page.rect.width),bottom+gap))
                    if letters(a) in letters(context):
                        status="A_confirmed_in_surrounding_lines"
            records.append({"candidate":index,"decision":status})
        region_log[field]=records
    return selected,log,region_log


def choose_document(stable, rebuilt, rebuilt_audit, pdf, units, regions, *, locked=(), disabled=()):
    """Both complete runs must belong to one article. Never rewrite the input objects."""
    from printed.physical_citations import choose
    if not stable.get("doc") or stable["doc"] != rebuilt.get("doc"):
        raise ValueError("different documents")
    if any(stable.get(k)!=rebuilt.get(k) for k in ("references","citation_spans","footnote_refs")):
        raise ValueError("unstable link graph")
    result,log,reasons=compare_regions(stable,rebuilt,rebuilt_audit["source_boundaries"]["changes"],
                                       regions,pdf,units,locked=locked,disabled=disabled)
    refs=[]
    if stable.get("references") and "references" not in locked:
        result["references"],refs=choose(stable["references"],pdf,disabled)
    return result,dict(version=VERSION,groups=log,regions=reasons,references=refs)



def compete(stable, reconstructed, audit, pdf, units, regions, *, locked=(), disabled=()):
    """Expose unique physical alternatives even where upstream did not recommend a change.

    A raw candidate alone cannot override a complete A. It needs defect
    evidence, the same as every reconstructed candidate. No third-party
    value is consulted. Raw choices are never used to fill a missing field.
    """
    challenger=deepcopy(reconstructed)
    raw_choices={}
    for field,options in regions.items():
        if field not in ("title","title_en","abstract","abstract_en"):
            raise ValueError("not a text field")
        if (len(options)!=1 or not value(stable,field)
                or value(stable,field)!=value(reconstructed,field)):
            continue
        option=options[0]
        if option["value"]==value(stable,field):
            continue
        challenger[field]={"value":option["value"],"page":option["page"],
                           "confidence":{"source":"independent_region","level":"low"}}
        raw_choices[field]=option["page"]
    result,proof=choose_document(stable,challenger,audit,pdf,units,regions,
                                 locked=locked,disabled=disabled)
    proof["raw_choices"]=raw_choices
    return challenger,result,proof

