"""Convert evidence-checked values into the native 86 metadata shapes.

The original, signed localblocks decision remains the first layer. restore_base()
reverses the small second layer before that decision is replayed.
"""

from __future__ import annotations

import re
from collections import Counter
from copy import deepcopy

from ..observation import identity
from .apply import FAILURES, index_block, key, require
from .candidates.core import FIELDS, LISTS, NUM, project
from .risk import ordinal

AUTHORS = ("AUTHOR", "AUTHOR_EN", "AFFILIATION")
TERMS = {"KEYWORD": "keywords", "KEYWORD_EN": "keywords_en"}
RULE = "fieldgate_review"


def location(review, evidence, value=None):
    index = index_block(review.request["views"])
    e = evidence[0]
    if value:
        word = key(value)
        for b in evidence:
            if word and word[:32] in key(index[b["page"], b["uid"]]["readings"][b["channel"]]):
                e = b
                break
    p, u = e["page"], e["uid"]
    w, h = review.sizes[p]
    return dict(
        uid=u, page=p, box=[round(x * b, 2) for x, b in zip(index[p, u]["box"], (w, h, w, h), strict=True)]
    )


def changed_scalar(f, value, answer, review, original):
    if f in NUM:
        if f == "PAGES":
            m = re.fullmatch(r"([0-9]{1,6})[-–]([0-9]{1,6})", value)
            require(m and int(m[1]) <= int(m[2]), "bad_page_range")
        else:
            require(
                bool(re.fullmatch("[0-9]{4}" if f == "YEAR" else "[0-9]{1,4}", value)) and int(value) > 0,
                "bad_serial",
            )
    require(value.strip() == value and "\x00" not in value, "bad_spacing")
    if f.startswith("ABSTRACT"):
        sufficient = not original or len(key(value)) * 3 >= len(key(original))
        if not sufficient and f == "ABSTRACT" and answer.get("parts") and review.decisions[f].get("summary_pages"):
            from .korean_window import HANGUL

            # A Korean abstract can be much shorter than a misplaced translation,
            # or than an extraction that continued through keywords into the body.
            foreign = len(HANGUL.findall(original)) < len(original) * .18
            delimited = False
            if not foreign and getattr(review, "printed", None):
                from .korean_printed import boundary
                from .korean_window import TERMS

                delimited = (any(TERMS.match(t) for t in original.splitlines()) and
                             key(value) == boundary(review.printed, review.decisions[f]["summary_pages"],
                                                    review.bundle.original.get("TITLE")))
            sufficient = (foreign or delimited) and len(HANGUL.findall(value)) >= max(60, len(value) * .35)
        require(len(key(value)) >= 30 and sufficient, "summary_clipped")
    if f.startswith("TITLE"):
        require(len(key(value)) >= 2, "short_title")
    proof = answer["evidence"]
    mark = location(review, proof, value)
    if f in ("ABSTRACT", "ABSTRACT_EN") and answer.get("parts"):
        from .abstract_spans import body_box

        mark = body_box(review, mark, value, proof)
    if f == "YEAR" and str(int(value)) == value:
        value = int(value)
    confidence = dict(level="mid", source=RULE)
    if f.startswith("ABSTRACT"):
        confidence["body_uids"] = list(dict.fromkeys(t["uid"] for t in proof))
    return dict(value=value, confidence=confidence, **mark)


def byline(meta, review, new, answers, links, changed):
    old = meta.get("authors") or []
    source = review.bundle.original
    names = new["AUTHOR"]
    roman = new["AUTHOR_EN"]
    units = new["AFFILIATION"]
    if not ("AUTHOR" in changed or "AUTHOR_EN" in changed or old):
        return dict(affiliations=units)
    require(len(old) == len(source["AUTHOR"]), "ambiguous_names")
    if "AUTHOR" in changed:
        require(len(set(map(key, names))) == len(names), "duplicate_names")
    if "AUTHOR_EN" in changed:
        require(len(roman) == len(names) and len(set(map(key, roman))) == len(names), "roman_alignment")
    indexed = {key(a["name"]): a for a in old}
    if "AUTHOR" in changed:
        require(len(indexed) == len(old), "ambiguous_byline")
    rows = []
    for i, name in enumerate(names):
        prior = indexed.get(key(name)) if "AUTHOR" in changed else old[i]
        if prior is None:
            prior = dict(name=name, markers=[], affiliation=None, roman=None, role=None, evidence={})
        row = deepcopy(prior)
        if "AUTHOR" in changed and (not row.get("uid") or name != row.get("name")):
            mark = location(review, answers["AUTHOR"]["evidence"], name)
            row.update(
                **mark,
                name=name,
                source=RULE,
                confidence=0.7,
                evidence=dict(parser=RULE, reading=name, **mark),
            )
        if "AUTHOR_EN" in changed:
            e = location(review, answers["AUTHOR_EN"]["evidence"], roman[i])
            row["roman"] = roman[i]
            row["evidence"] = dict(row.get("evidence") or {}, printed_name_en=dict(name=roman[i], **e))
        if links:
            linked = links[i]
            require(key(linked["author"]) == key(name), "unverified_byline_link")
            row["affiliation"] = linked["units"][0]
            row["affiliations"] = list(linked["units"])
            row["evidence"] = dict(row.get("evidence") or {}, institution_bindings=linked["evidence"])
        elif "AFFILIATION" in changed:
            for k in ("affiliation", "affiliations"):
                if not row.get(k):
                    continue
                values = row[k] if isinstance(row[k], list) else [row[k]]
                mapped = []
                for earlier in values:
                    pool = [
                        u for u in units if key(u) == key(earlier) or key(name) + key(u) == key(earlier)
                    ]
                    require(len(pool) == 1, "unresolved_unit_link")
                    mapped.append(pool[0])
                row[k] = mapped if isinstance(row[k], list) else mapped[0]
        rows.append(row)
    if "AUTHOR" in changed:
        require(
            links
            or not any(
                a.get("affiliation") or a.get("affiliations")
                for a in old
                if key(a["name"]) not in set(map(key, names))
            ),
            "would_lose_author_links",
        )
    updated = dict(authors=rows)
    if "AFFILIATION" in changed:
        updated["affiliations"] = units
    return updated


def parse_entry(text, review, proof, previous):
    from metapy import refs as grammar
    from metapy.reference_text import reference_text

    location_data = location(review, proof, text)
    text = reference_text(text)
    fields = grammar._extract_fields(text, tailflow=grammar._manual_like(text))
    if any(k in grammar._validate_fields(fields) for k in grammar.T_NULL_KEYS):
        fields["title"] = None
    keys = (
        "authors",
        "authors_raw",
        "et_al",
        "year",
        "title",
        "source",
        "volume",
        "issue",
        "pages",
        "doi",
        "lang",
        "notice_no",
        "grammar",
        "layout",
        "container_title",
        "publisher",
        "editor",
    )
    number = ordinal(text)
    if previous and previous.get("num") is not None and number is None:
        number = previous["num"]
    return dict(
        **{k: fields.get(k) for k in keys},
        raw=text,
        style=(previous or {}).get("style") or "unknown",
        num=number,
        confidence=dict(level="mid", source=RULE),
        **location_data,
    )


def reindex(spans, refs):
    from ..links import Index

    engine = Index(refs)
    result = []
    for source in spans:
        span = dict(source)
        text = span["citation_text"]
        left = span["sentence"][: span["offset"][0]]
        who = (span.get("authors") or [""])[0]
        year = span.get("year") or ""
        number = None
        if span["kind"] == "numeric":
            group = next(
                (event[3] for event in engine.group_hits(text) if event[0] == 0 and event[1] == len(text)),
                None,
            )
            found = re.findall(r"\d+", text)
            number = group or (int(found[0]) if len(found) == 1 else None)
        hits, available, reason = engine.resolve(span["kind"], who, year, text, left, number)
        span.pop("candidate_refs", None)
        span.update(
            n_candidates=len(available),
            link_basis=reason,
            confidence="exact" if hits else "partial" if available else "unlinked",
            linked_refs=[dict(index=j, uid=refs[j].get("uid"), num=refs[j].get("num")) for j in hits],
        )
        if not hits and available:
            span["candidate_refs"] = list(available)
        result.append(span)
    return result


def reference_changes(meta, review, values, answer, record):
    original = meta["references"]
    require(
        len(original) == len(review.bundle.original["REFERENCE"])
        and all(type(t) is dict for t in original),
        "unaligned_reference",
    )
    # Keep the identity of the retained occurrence. Identical raw strings
    # can be printed in different columns, with different UIDs and evidence.
    changes, inserts = {}, {}
    for op, state in zip(answer["edits"], record["edits"]):
        if not state["accepted"]:
            continue
        i, kind = op["index"], op["op"]
        if kind == "drop":
            changes[i] = []
            continue
        before = None if kind == "insert" else original[i]
        value = op["value"]
        if kind == "excise":
            value = before["raw"].strip().replace(value, "", 1)
        converted = []
        for j, v in enumerate(value if type(value) is list else [value]):
            if not j and before and v == before["raw"].strip():
                converted.append(before)
            else:
                converted.append(parse_entry(v, review, op["evidence"], before if j == 0 else None))
        (inserts if kind == "insert" else changes)[i] = converted
    order = list(range(len(original)))
    if "order" in answer and record["edits"][-1]["accepted"]:
        seq = answer["order"]
        first = min(seq)
        order[first : first + len(seq)] = seq
    out = []
    for i in order:
        out.extend(inserts.get(i, ()))
        out.extend(changes.get(i, [original[i]]))
    out.extend(inserts.get(len(original), ()))
    require([r["raw"].strip() for r in out] == values, "inconsistent_entry_edit")
    old = Counter(r["num"] for r in original if r.get("num") is not None)
    numbers = Counter(r["num"] for r in out if r.get("num") is not None)
    require(all(n <= max(1, old[i]) for i, n in numbers.items()), "duplicate_number")
    updated = dict(references=out)
    if meta.get("citation_spans"):
        updated["citation_spans"] = reindex(meta["citation_spans"], out)
    return updated


def _prefer_printed(meta, review, new, log, answers, links):
    """Keep the verified name/roman/institution bindings as a single reversible layer.

    A valid short answer can confirm a printed list without supplying the
    footnotes. Installing those names alone first would hide the original gap
    from reconcile(), dropping links and English names on subsequent runs.
    """
    from .byline import reconcile

    if not any(log[f]["changed"] for f in ("AUTHOR", "AUTHOR_EN")):
        return links, {}
    try:
        checked, layer = reconcile(meta, review.printed)
    except FAILURES:
        return links, {}
    if not layer:
        return links, {}
    target = project(checked)
    supported = {}
    for f in ("AUTHOR", "AUTHOR_EN"):
        if not log[f]["changed"] or (f not in layer["changed"] and "AUTHOR" not in layer["changed"]):
            continue
        proposed = new[f]
        # For incomplete bilingual lists, do not attach the unverified remainder by position.
        equal = list(map(key, proposed)) == list(map(key, target[f]))
        if equal:
            supported[f] = dict(evidence=answers[f]["evidence"], reason=answers[f]["reason"][:320])
            log[f] = dict(status="corroborated", changed=False)
        else:
            log[f] = dict(status="rejected", changed=False, error="printed_byline_conflict")
        new[f] = list(review.bundle.original[f])
    if links and [key(t["author"]) for t in links] != list(map(key, new["AUTHOR"])):
        log["AFFILIATION"]["relation_error"] = "byline_changed"
        links = []
    return links, supported


def publish(meta, review, decision):
    original = review.bundle.original
    require(project(meta) == original, "stale_meta")
    new, log, links, answers, status = decision
    supported = {}
    summary_retry = any(set(review.request["tasks"]) == {f} and review.decisions[f].get("retry")
                        for f in ("ABSTRACT", "ABSTRACT_EN"))
    if not summary_retry and "parts" in status and getattr(review, "printed", None):
        new, log = dict(new), deepcopy(log)
        links, supported = _prefer_printed(meta, review, new, log, answers, links)
    if ("parts" in status and log["AUTHOR_EN"]["changed"]
            and len(new["AUTHOR_EN"]) != len(new["AUTHOR"])):
        new = dict(new, AUTHOR_EN=list(original["AUTHOR_EN"]))
        log["AUTHOR_EN"] = dict(status="rejected", changed=False, error="roman_alignment")
    changes = {f for f in FIELDS if new[f] != original[f]}
    result = dict(meta)
    evidence = {}
    if links:
        # The institution string may already be right while its assignment is missing.
        bound = [
            a.get("affiliations") or ([a["affiliation"]] if a.get("affiliation") else [])
            for a in meta.get("authors") or []
        ]
        if bound != [r["units"] for r in links]:
            changes.add("AFFILIATION")
    for group in [AUTHORS, *[(f,) for f in FIELDS if f not in AUTHORS]]:
        fields = changes.intersection(group)
        if not fields:
            continue
        try:
            f = group[0]
            if group == AUTHORS:
                patch = byline(meta, review, new, answers, links, fields)
            elif f == "REFERENCE":
                patch = reference_changes(meta, review, new[f], answers[f], log[f])
            elif f in TERMS:
                require(len(new[f]) == len(set(map(key, new[f]))), "repeated_term")
                patch = {TERMS[f]: new[f]}
            else:
                require(f not in LISTS, "unsupported_list")
                patch = {f.lower(): changed_scalar(f, new[f], answers[f], review, original[f])}
            preview = project({**meta, **patch})
            require(
                all(preview[k] == (new[k] if k in fields else original[k]) for k in FIELDS),
                "coupled_field_mismatch",
            )
            result.update(patch)
            if group == AUTHORS and links and "AFFILIATION" in fields:
                log["AFFILIATION"].update(changed=True, status="repaired", bindings=len(links))
        except FAILURES as exc:
            for k in fields:
                log[k].update(status="rejected", changed=False, error=str(exc)[:80])
    actual = project(result)
    changed = [
        f for f in FIELDS if original[f] != actual[f] or (f == "AFFILIATION" and log[f].get("bindings"))
    ]
    for f in changed:
        require(review.decisions[f]["send"] and log[f]["changed"], "unsolicited_change")
        record = answers[f]
        evidence[f] = dict(evidence=record["evidence"], reason=record["reason"][:320])
        if f == "AFFILIATION" and links:
            evidence[f]["relations"] = links
        if f == "REFERENCE":
            evidence[f]["steps"] = [
                dict(index=r["index"], op=r["op"], evidence=r["evidence"])
                for r, l in zip(record["edits"], log[f]["edits"])
                if l["accepted"]
            ]
    prior = {k: meta.get(k) for k, v in result.items() if v != meta.get(k)}
    accepted = sorted(prior)
    before = identity({k: meta.get(k) for k in accepted})
    after = identity({k: result[k] for k in accepted})
    ledger = dict(
        version="binary-review/1",
        model=review.model,
        decisions=review.decisions,
        ticket=review.digest,
        status=status["status"],
        transport=status,
        log=log,
        changed=changed,
        proof=evidence,
        requested=list(review.request["tasks"]),
        sent=(
            list(review.request["tasks"])
            if status["status"] in ("received", "unavailable", "invalid_json")
            else []
        ),
        before=before,
        after=after,
        prior=prior,
        created=[k for k in prior if k not in meta],
        input=identity(original),
        output=identity(actual),
    )
    if "parts" in status:
        sent = {f for part in status["parts"] if part["status"] in ("received", "unavailable", "invalid_json")
                for f in part["fields"]}
        ledger["sent"] = [f for f in ledger["requested"] if f in sent]
    if (not summary_retry and getattr(review, "printed", None) and not review.bundle.info.get("upstream_abstain")
            and not review.bundle.info.get("missing")):
        from .byline import reconcile

        try:
            checked, layer = reconcile(result, review.printed)
        except FAILURES as exc:
            # A malformed optional PDF row cannot discard a verified model correction.
            ledger["byline_skipped"] = type(exc).__name__
        else:
            if layer is not None:
                ledger["printed_byline"] = layer
                ledger["model_output"] = ledger["output"]
                ledger["output"] = identity(project(checked))
                result = checked
    if supported:
        final = project(result)
        for f, proof in supported.items():
            if list(map(key, final[f])) == list(map(key, answers[f]["value"])):
                ledger.setdefault("corroborated", {})[f] = proof
            else:
                log[f] = dict(status="rejected", changed=False, error="printed_byline_conflict")
    require(restore_base(result, ledger) == meta, "failed_restore")
    return result, ledger


def chain_retry(ledger, previous):
    """Attach an earlier review to a retry made against its exact output.

    Keep both the original model choices and the retry tickets. A retry can
    supersede a printed byline pass when replayed from its preceding snapshot.
    """
    require("previous_review" not in ledger and ledger["input"] == previous["output"], "broken_lineage")
    merged = dict(ledger, previous_review=deepcopy(previous), previous_review_sha=identity(previous))
    if "base_publication" in previous:
        merged["base_publication"] = deepcopy(previous["base_publication"])
    return merged


def restore_base(meta, ledger):
    """Recover the first local snapshot, including before any explicit retries."""
    while True:
        meta = _restore_one(meta, ledger)
        if "previous_review" not in ledger:
            require("previous_review_sha" not in ledger, "broken_lineage")
            return meta
        previous = ledger["previous_review"]
        require(
            isinstance(previous, dict)
            and ledger.get("previous_review_sha") == identity(previous)
            and ledger["input"] == previous.get("output"),
            "broken_lineage",
        )
        ledger = previous


def _restore_one(meta, ledger):
    expected = ledger["output"]
    if "printed_byline" in ledger:
        from .byline import undo

        require(identity(project(meta)) == expected, "unrelated_metadata")
        meta = undo(meta, ledger["printed_byline"])
        expected = ledger["model_output"]
    prior = ledger["prior"]
    require(
        identity(prior) == ledger["before"] and identity({k: meta[k] for k in prior}) == ledger["after"],
        "edited_fields_changed",
    )
    require(identity(project(meta)) == expected, "unrelated_metadata")
    restored = {**meta, **deepcopy(prior)}
    for k in ledger["created"]:
        require(k in prior and prior[k] is None, "invalid_created_key")
        del restored[k]
    require(identity(project(restored)) == ledger["input"], "broken_lineage")
    return restored


def audit_update(meta, result, ledger, audit):
    """Align per-entry review rows and citation counts without erasing 86 evidence."""
    if "REFERENCE" not in ledger["changed"]:
        return {}
    refs = result["references"]
    spans = result.get("citation_spans") or []
    base = meta["references"]
    summary = dict(
        before=len(base),
        after=len(refs),
        citations=len(spans),
        linked=sum(bool(r.get("linked_refs")) for r in spans),
    )
    update = {}
    rows = audit.get("references")
    # Unchanged rows in reference_changes are carried forward by identity,
    # even for repeated raw strings and reordering inside an OCR block.
    inherited = {}
    if isinstance(rows, list) and len(rows) == len(base):
        inherited = {id(ref): row for ref, row in zip(base, rows, strict=True)}
    update["references"] = [
        inherited.get(id(r))
        or dict(
            num=r.get("num"),
            uid=r.get("uid"),
            page=r.get("page"),
            basis=RULE,
            ch_agree=None,
            review_comment=None,
        )
        for r in refs
    ]
    region = audit.get("layout_reference_region")
    if isinstance(region, dict):
        update["layout_reference_region"] = dict(region, entry_count=len(refs))
    cs = audit.get("cspan")
    if isinstance(cs, dict):
        update["cspan"] = dict(
            cs,
            entry_count=len(spans),
            conf_dist=dict(Counter(r["confidence"] for r in spans)),
            link_basis=dict(Counter(r["link_basis"] for r in spans)),
        )
    ledger["reference_counts"] = summary
    ledger["prior_audit"] = {k: audit[k] for k in update if k in audit}
    ledger["created_audit"] = [k for k in update if k not in audit]
    return update
