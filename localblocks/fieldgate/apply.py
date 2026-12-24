"""Evidence-checked, non-mutating field materialization. All inputs are resident.

The caller owns the request and its digest. A reply may name evidence but may
never supply the evidence text, the original value or the chosen field list.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from difflib import SequenceMatcher

from metapy.reference_text import reference_text

from .candidates.core import FIELDS, LISTS, NUM, norm, plain
from .context import CHANNELS
from .risk import ordinal

REF = "REFERENCE"
UNSAFE = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff\ufffd]|<\s*/?\s*(?:script|iframe|svg|img)\b", re.I
)
URL = re.compile(r'https?://[^\s"<>]+', re.I)
ROLE = re.compile(r"(?i)투고|심사|게재|논문접수|received|accepted|abstract|초록|요약|주제어|keywords?")
FAILURES = (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ticket(req):
    """Stable after a JSON round trip (JSON object keys are strings)."""
    obj = {"tasks": req["tasks"], "views": {str(k): v for k, v in req["views"].items()}}
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def key(s):
    return norm(plain(s))


def content(value, limit=8000):
    require(
        type(value) is str and 0 < len(value) <= limit and not UNSAFE.search(value) and key(value),
        "invalid_text",
    )
    return key(value)


def values(v, many, limit=8000):
    parts = v if many else [v]
    require(type(parts) is list and 0 < len(parts) <= 100, "incorrect_type")
    return [content(t, limit) for t in parts]


def index_block(views):
    ix = {}
    for p, view in views.items():
        page = view["page"]
        require(type(page) is int and page > 0 and str(page) == str(p), "page_mismatch")
        for b in view["blocks"]:
            pair = (page, b["uid"])
            require(pair not in ix, "duplicate_uid")
            ix[pair] = b
    return ix


def proof(ix, pages, ev):
    require(type(ev) is list and 1 <= len(ev) <= 80, "evidence_count")
    rows = []
    for e in ev:
        require(type(e) is dict and set(e) == {"page", "uid", "channel"}, "evidence_schema")
        p, u, ch = e["page"], e["uid"], e["channel"]
        require(type(p) is int and p in pages and type(u) is str and ch in CHANNELS, "outside_request")
        block = ix.get((p, u))
        require(block and ch in block["readings"], "unknown_channel_or_uid")
        box = block["box"]
        require(
            box
            and len(box) == 4
            and all(math.isfinite(x) and 0 <= x <= 1 for x in box)
            and box[0] < box[2]
            and box[1] < box[3],
            "invalid_box",
        )
        text = block["readings"][ch]
        require(type(text) is str and text.strip(), "blank_channel")
        rows.append(text)
    return rows


def supports(parts, sources, f):
    """Whole components must be attested, never just a bag of characters."""
    tokens = [key(t) for t in sources]
    joined = "".join(tokens)
    if f == REF and len(tokens) == 2:
        # Adjacent page windows can repeat their common text at a page break.
        left, right = tokens
        for n in range(min(96, len(left) - 1, len(right) - 1), 3, -1):
            if left.endswith(right[:n]):
                tokens.append(left + right[n:])
                break
    if f.startswith("KEYWORD"):
        # In a hanging two-line 'Key / words' label, the second word can
        # interrupt a term. Allow only this label, with both words present.
        extra = [key(re.sub(r"(?i)^(\W*key\b.{1,160}?)\bwords\b", r"\1", t, flags=re.S)) for t in sources]
        tokens.extend(extra)
    require(all(any(x in t for t in tokens) or x in joined for x in parts), "missing_text")
    return joined


def validate_urls(vals, sources):
    # Punctuation is material for URLs. Allow whitespace inside a printed URL.
    strip = lambda v: re.sub(r"\s+", "", v)
    joined = strip("".join(sources))
    for val in vals:
        for uri in URL.findall(val):
            require(uri in joined, "url_mismatch")


def connected(old, new):
    """Check endpoints before replacing an anchored entry, even in a giant block."""
    if min(len(old), len(new)) < 5:
        return old == new
    if len(old) >= 19 and len(new) >= 19 and old[:8] == new[:8] and old[-8:] == new[-8:]:
        return True
    n = min(12, len(old), len(new))
    if old[:n] in new or old[-n:] in new or new[:n] in old or new[-n:] in old:
        return True
    return (
        min(len(old), len(new)) >= 12
        and max(len(old), len(new)) < 480
        and SequenceMatcher(None, old, new).ratio() >= 0.70
    )


def duplicate(source, retained):
    a, b = key(source), key(retained)
    if a == b:
        return True
    if min(len(a), len(b)) < 12 or max(len(a), len(b)) > 800:
        return False
    # Never drop an entry just because most of its words match another year.
    if re.findall(r"\d{4}", source) != re.findall(r"\d{4}", retained):
        return False
    if re.findall(r"\d+", source)[-2:] != re.findall(r"\d+", retained)[-2:]:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.82


def raw_match(row, ev):
    return any(e["page"] == row["page"] and e["uid"] == row["uid"] for e in ev)


def single_change(a, b):
    """One normalized character insertion, substitution or deletion."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    for i, c in enumerate(a):
        if c != b[i]:
            return a[i + int(len(a) == len(b)) :] == b[i + 1 :]
    return len(b) == len(a) + 1


def _source_role(text, ix, evidence):
    """Classify the proposed text only where it is actually present in the cited reading."""
    from layoutx import reference_roles as roles

    number = ordinal(text)
    target = roles.compact(text)
    if not target:
        return ""
    for e in evidence:
        page = e["page"]
        block = ix[page, e["uid"]]
        reading = block["readings"][e["channel"]]
        if target not in roles.compact(reading):
            continue
        if number is not None:
            if block.get("role") == "Footnote" and roles.reason(
                    text, None, [reading], block["box"], None, 1, 1) == "funding_notice":
                return "funding_notice"
            continue
        heads = [u.get("box") for (p, _), u in ix.items()
                 if p == page and u.get("role") in ("Section-header", "Title")
                 and any(roles.heading(t) for t in u["readings"].values())]
        label = heads[0] if len(heads) == 1 else None
        why = roles.reason(text, number, [reading], block["box"], label, 1, 1)
        if why:
            return why
    return ""


def book_edit(edit, ix, pages, visible, original, risks, cache):
    op = edit["op"]
    i = edit["index"]
    ev = edit["evidence"]
    sources = proof(ix, pages, ev)
    require(
        set(edit)
        == (
            {"index", "op", "cause", "peer", "evidence"}
            if op == "drop"
            else {"index", "op", "value", "evidence"}
        ),
        "edit_schema",
    )
    require(type(i) is int and 0 <= i <= len(original), "bad_index")
    if op == "insert":
        require(i in visible or i - 1 in visible, "invisible_insertion")
        pieces = edit["value"] if type(edit["value"]) is list else [edit["value"]]
        keys = values(pieces, True)
        require(
            len(pieces) <= 10 and len(set(keys)) == len(keys) and not set(keys).intersection(cache),
            "already_present",
        )
        supports(keys, sources, REF)
        validate_urls(pieces, sources)
        require(not any(_source_role(v, ix, ev) for v in pieces), "nonreference_insertion")
        if any(ordinal(item) is not None for item in pieces):
            require(i > 0 and i < len(original) and i - 1 in visible and i in visible, "missing_neighbors")
            before = ordinal(original[i - 1])
            require(
                before is not None
                and [ordinal(v) for v in [*pieces, original[i]]]
                == list(range(before + 1, before + 2 + len(pieces))),
                "out_of_sequence",
            )
        return pieces
    require(i in visible and raw_match(visible[i], ev), "different_entry")
    base = original[i]
    if op == "drop":
        require(edit["cause"] in ("nonreference", "fragment", "duplicate"), "invalid_removal")
        if edit["cause"] == "nonreference":
            from layoutx.reference_roles import editorial_cut

            require(editorial_cut(base) is None, "mixed_citation_notice")
            direct_ev = [e for e in ev if raw_match(visible[i], [e])]
            role = _source_role(base, ix, direct_ev)
            risk = risks.get(i)
            require(
                edit["peer"] is None
                and (role or risk in ("editorial_dates", "overlap_abstract", "biography", "endmatter")),
                "no_role_risk",
            )
            item = key(base)
            direct = [s for s, e in zip(sources, ev, strict=True) if raw_match(visible[i], [e])]
            require(
                any(
                    (item[: min(8, len(item))] in key(t) and item[-min(6, len(item)) :] in key(t))
                    or (
                        risk == "editorial_dates"
                        and len(item) <= 160
                        and bool(re.search(r"\d{4}", base))
                        and any(
                            ROLE.search(line)
                            and re.findall(r"\d+", line) == re.findall(r"\d+", base)
                            and len(line) <= 240
                            and SequenceMatcher(None, item, key(line)).ratio() >= 0.9
                            for line in t.splitlines()
                        )
                    )
                    for t in direct
                ),
                "unanchored_removal",
            )
            require(role or any(ROLE.search(s) for s in sources) or risk == "overlap_abstract", "weak_role")
        return []
    if op == "excise":
        val = edit["value"]
        require(
            type(val) is str and 4 <= len(val) < len(base) / 2 and base.count(val) == 1 and key(val),
            "bad_excision",
        )
        require(key(base) in "".join(key(s) for s in sources), "missing_span")
        require(val.strip() in "".join(sources), "absent_noise")
        start = base.index(val)
        require(
            start > 0 and start + len(val) < len(base) and any("\n" in s for s in sources), "no_boundary"
        )
        require(
            any(re.search(r"(?m)^\s*" + re.escape(val.strip()), s) for s in sources), "no_running_header"
        )
        return [base.replace(val, "", 1)]
    require(op in ("set", "split"), "unknown_edit")
    vals = edit["value"] if op == "split" else [edit["value"]]
    keys = values(vals, True)
    if op == "split":
        require(2 <= len(keys) <= 12 and len(set(keys)) == len(keys), "invalid_split")
    witness = supports(keys, sources, REF)
    validate_urls(vals, sources)
    require(not any(_source_role(v, ix, ev) for v in vals), "nonreference_replacement")
    require(connected(key(base), "".join(keys)), "unrelated_replacement")
    if op == "set" and ordinal(base) is not None and key(base).startswith(keys[0]):
        # Citing only the first column proves that the prefix exists. It does
        # not justify losing a publication name or a page range in the next one.
        suffix = key(base)[len(keys[0]):]
        if len(suffix) >= 4 and not re.search(r"[.。!?]$", vals[0].strip()):
            from layoutx.reference_roles import editorial_cut
            from .reference_options import career_prefix
            known = editorial_cut(base) or career_prefix(base)
            represented = any(j != i and key(v) == suffix for j, v in enumerate(original))
            require((known and key(known) == keys[0]) or represented, "unproven_numbered_cut")
    if op == "set" and single_change(key(base), keys[0]):
        # Never let an isolated one-letter variant overrule two matching
        # readings in the same anchored block, e.g. inside a person's name.
        row = visible[i]
        votes = ix[row["page"], row["uid"]]["readings"]
        old, new = key(base), keys[0]
        # For a final-letter insertion, the longer reading also contains
        # the shorter one. Count only independent occurrences.
        readings = [key(t) for t in votes.values()]
        old_only = sum(old in (t.replace(new, "\0") if old in new else t) for t in readings)
        new_only = sum(new in (t.replace(old, "\0") if new in old else t) for t in readings)
        require(not (old_only >= 2 and new_only <= 1), "one_change_minority")
    if op == "split":
        require("".join(keys) in witness, "discontinuous_split")
    return vals


def validate_drop(edit, visible, changes, original):
    if edit["cause"] == "nonreference":
        return
    i, other = edit["index"], edit["peer"]
    require(type(other) is int and other != i and other in visible, "absent_peer")
    require(raw_match(visible[other], edit["evidence"]), "peer_anchor")
    a = key(original[i])
    retained = changes.get(other, [original[other]])
    if edit["cause"] == "fragment":
        require(len(a) >= 6 and any(a in key(s) for s in retained), "orphan_fragment")
        # A full OCR column can swallow several independent entries. It
        # cannot act as the surviving citation for each swallowed row.
        for value in retained:
            whole = key(value)
            if a not in whole:
                continue
            require(len(whole) <= 800, "merged_peer")
            require(not any(j not in (i, other) and len(token := key(r["text"])) >= 18
                            and token not in a and token in whole and a not in token
                            for j, r in visible.items()), "merged_peer")
    else:
        require(any(duplicate(original[i], s) for s in retained), "different_reference")


def check_order(order, visible, changes, old, sources):
    require(
        type(order) is list and 2 <= len(order) <= 300 and all(type(i) is int for i in order), "bad_order"
    )
    span = sorted(order)
    require(
        span == list(range(span[0], span[0] + len(order))) and set(span) <= set(visible), "nonlocal_order"
    )
    require(len({(visible[i]["uid"], visible[i]["page"]) for i in span}) == 1, "multi_block_order")
    for s in sources:
        source = key(s)
        head = 0
        for i in order:
            if i in changes and not changes[i]:
                continue
            sample = key(changes.get(i, [old[i]])[0])[:18]
            pos = source.find(sample, head)
            if pos < 0 or len(sample) < 4:
                break
            head = pos + len(sample)
        else:
            return span[0]
    raise ValueError("order_unattested")


def book(answer, task, ix, original, risks, sources):
    edits = answer["edits"]
    require(type(edits) is list and 1 <= len(edits) <= 100, "edit_count")
    require(all(type(e) is dict and type(e.get("index")) is int for e in edits), "edit_shape")
    counts = Counter(e["index"] for e in edits)
    visible = {e["index"]: e for e in task["current"]}
    changes, inserted, logs = {}, {}, []
    cache = set(map(key, original))
    for e in edits:
        i = e["index"]
        log = dict(index=i, op=e.get("op"), accepted=False)
        logs.append(log)
        try:
            require(counts[i] == 1, "conflicting_edits")
            x = book_edit(e, ix, task["pages"], visible, original, risks, cache)
            x = [reference_text(item) for item in x]
            for item in x:
                content(item)
            if e["op"] == "insert":
                inserted[i] = x
                cache.update(map(key, x))
            else:
                changes[i] = x
            log["accepted"] = True
        except FAILURES as err:
            log["error"] = str(err)[:80]
    # Validate references to other edits against the retained content. A
    # duplicate or fragment may never cite an item also scheduled for removal.
    scheduled = {i for i, v in changes.items() if v == []}
    for e, log in zip(edits, logs, strict=True):
        if e.get("op") == "drop" and log["accepted"]:
            try:
                require(e.get("peer") not in scheduled, "peer_removed")
                validate_drop(e, visible, changes, original)
            except FAILURES as err:
                log.update(accepted=False, error=str(err)[:80])
                changes.pop(e["index"])
    order = list(range(len(original)))
    if "order" in answer:
        log = dict(op="order", index=None, accepted=False)
        logs.append(log)
        try:
            part = answer["order"]
            pos = check_order(part, visible, changes, original, sources)
            require(not set(part).intersection(inserted), "insertion_order_conflict")
            order[pos : pos + len(part)] = part
            log["accepted"] = True
        except FAILURES as err:
            log["error"] = str(err)[:80]
    out = []
    for i in order:
        out.extend(inserted.get(i, []))
        out.extend(changes.get(i, [original[i]]))
    out.extend(inserted.get(len(original), []))
    require(out or not original, "would_clear_bibliography")
    initial = Counter(map(key, original))
    if any(n > max(1, initial[k]) for k, n in Counter(map(key, out)).items()):
        # A split and removal can depend on one another. Check the resulting
        # transaction, not an intermediate state with a transient duplicate.
        for line in logs:
            if line["accepted"]:
                line.update(accepted=False, error="would_duplicate_row")
        return list(original), logs
    return out, logs


# Digits and letters alone cannot distinguish opposite measurements.
_DECIMAL = re.compile(r"(?<![\d.])([+−-]?)[ \t]*(\d{1,12}[.]\d{1,12})(?!\d)")


def decimal_signs(text):
    return Counter((sign.replace("−", "-"), number) for sign, number in _DECIMAL.findall(text))


def verify_measurements(replacement, sources):
    proposed = decimal_signs(replacement)
    if not proposed:
        return
    observed = decimal_signs("\n".join(sources))
    # Restrict this guard to explicit sign conflicts. Do not guess across
    # a broken decimal, a page break, or genuinely different OCR readings.
    signed = {n for sign, n in observed.keys() | proposed.keys() if sign}
    for pair, count in proposed.items():
        if pair[1] in signed:
            require(count <= observed[pair], "unsupported_decimal_sign")


def degree_only(unit, sources):
    """A degree after a separately named employer is insufficient for a byline link."""
    target = key(unit)
    evidence = [line for s in sources for line in s.splitlines() if target in key(line)]
    if not evidence:
        return False
    for line in evidence:
        parts = re.split(r"[,，;；]", line)
        if not any(target in key(part) for part in parts):
            return False
        workplaces = [i for i, v in enumerate(parts) if re.search(r"\S\s+근무(?:\s|$)", v.strip())]
        for i, part in enumerate(parts):
            if target not in key(part):
                continue
            if not workplaces or min(workplaces) >= i:
                return False
            if not re.search(r"(?:석사|박사)(?:\s*학위)?(?:\s*취득)?[.)\s]*$", part):
                return False
    return True


def _exclude_new_translators(original, values, sources):
    """An explicit translation credit in a byline does not establish coauthorship."""
    prior = set(map(key, original))
    for source in sources:
        for line in source.splitlines():
            split = re.search(r"[/／]+(.{1,100}?)옮김|(?:번역|옮긴이)\s*[:：]\s*(.{1,80})", plain(line))
            if split:
                credit = key(split[1] or split[2])
                require(not any(k not in prior and k in credit for k in map(key, values)), "translator_credit")


def one_field(f, orig, task, answer, ix, risks, original=None):
    require(type(answer) is dict, "answer_type")
    if f == REF and task.get("mode"):
        from .reference_check import MODE, check
        require(task["mode"] == MODE, "unknown_reference_mode")
        return check(orig, task, answer, ix, risks)
    if f == "ABSTRACT" and task.get("mode"):
        from .korean_extract import MODE, check

        require(task["mode"] == MODE, "unknown_abstract_mode")
        return check(orig, task, answer, ix, original or {})
    if f == "ABSTRACT_EN" and task.get("mode"):
        from .abstract_extract import MODE, check

        require(task["mode"] == MODE, "unknown_abstract_mode")
        return check(orig, task, answer, ix, original or {})
    kind = answer["action"]
    fields = {"action", "evidence", "reason"}
    if kind == "edit":
        fields.add("edits")
        if "order" in answer:
            fields.add("order")
    if kind == "replace":
        fields.add("value")
    require(
        set(answer) == fields and type(answer["reason"]) is str and len(answer["reason"]) <= 2000,
        "bad_schema",
    )
    sources = proof(ix, task["pages"], answer["evidence"])
    if kind in ("keep", "defer"):
        return orig, dict(status=kind)
    if f == REF:
        require(kind == "edit", "whole_book_forbidden")
        val, logs = book(answer, task, ix, orig, risks, sources)
        accepted = sum(x["accepted"] for x in logs)
        status = "repaired" if accepted == len(logs) else "partial" if accepted else "rejected"
        return val, dict(status=status, edits=logs)
    require(kind == "replace", "invalid_action")
    val = answer["value"]
    parts = values(val, f in LISTS, 50000 if f.startswith("ABSTRACT") else 1800)
    supports(parts, sources, f)
    validate_urls(val if isinstance(val, list) else [val], sources)
    if f.startswith("ABSTRACT"):
        verify_measurements(val, sources)
    if f in NUM:
        require(any(val in text for text in sources), "unattested_number")
    if f == "AUTHOR":
        _exclude_new_translators(orig, val, sources)
    if f.startswith("AUTHOR"):
        require(all("@" not in it and len(it) <= 120 for it in val), "invalid_author")
    if f == "AFFILIATION":
        require(not any(degree_only(unit, sources) for unit in val), "degree_without_affiliation")
        require(len(set(parts)) == len(parts) and all("@" not in it for it in val), "invalid_institution")
    return val, dict(status="repaired" if val != orig else "keep")


def _marked_relations(ix, pages, authors):
    """Look for separate, mutually corroborated bylines on the allowed pages.

    A shared block can contain two valid names AND two valid units while
    providing evidence for only one pairing. Use the trusted view, independent
    of which OCR channel a reply chose to cite. Never create links here.
    """
    from .lines import _roster

    named = set(map(key, authors))
    bound = {}
    for (page, _), block in ix.items():
        if page not in pages:
            continue
        readings = block.get("readings", {})
        votes = Counter(
            parsed
            for ch in CHANNELS
            if isinstance((text := readings.get(ch)), str) and (parsed := _roster(text)) is not None
        )
        for (people, printed), n in votes.items():
            if n < 2 or not set(people).intersection(named):
                continue
            for a, unit in zip(people, printed, strict=True):
                bound.setdefault(a, set()).add(unit)
    return bound


def _within_printed_row(name, selected, bound):
    if name not in bound:
        return True
    # When two distinct units have the same suffix, require the whole
    # institution. Do not conflate a school and a subdivision with that school.
    actual = bound[name]
    if len(actual) != 1:
        return False
    printed = next(iter(actual))
    return all(u == printed or (printed[:1] in ("전", "현") and printed[1:] == u) for u in selected)


def links(rows, ix, pages, authors, units):
    require(
        type(rows) is list and len(rows) == len(authors) and bool(units) and len(rows) <= 100,
        "incomplete_byline",
    )
    require(len(set(map(key, authors))) == len(authors), "ambiguous_names")
    bound = _marked_relations(ix, pages, authors)
    result = []
    for q, a in zip(rows, authors, strict=True):
        require(key(q["author"]) == key(a), "wrong_author")
        loc = q["aff_indices"]
        require(
            type(loc) is list
            and 0 < len(loc) <= len(units)
            and len(set(loc)) == len(loc)
            and all(type(i) is int and 0 <= i < len(units) for i in loc),
            "absent_unit",
        )
        evidence = proof(ix, pages, q["evidence"])
        supports([content(q["author"]), *[content(units[i]) for i in loc]], evidence, "AFFILIATION")
        require(not any(degree_only(units[i], evidence) for i in loc), "degree_without_affiliation")
        require(_within_printed_row(key(a), [key(units[i]) for i in loc], bound), "wrong_byline_row")
        result.append(dict(author=a, units=[units[i] for i in loc], evidence=q["evidence"]))
    return result


def finalize(bundle, req, reply=None):
    """Use a worker-owned request. Only pass an untrusted response in reply.

    Returns (16-field object, decision ledger, verified relation proposals).
    Unknown keys and stale responses fail closed. Never reuse the writable
    response object as a source for a future article.
    """
    old = bundle.original
    require(tuple(old) == tuple(FIELDS), "incomplete_original")
    tasks = req["tasks"]
    out = {f: list(v) if type(v) is list else v for f, v in old.items()}
    log = {f: dict(status="no_response" if f in tasks else "not_triggered", changed=False) for f in FIELDS}
    if reply is None or not tasks:
        return out, log, []
    try:
        require(
            not bundle.info.get("missing") and not bundle.info.get("upstream_abstain"), "upstream_abstain"
        )
        require(
            type(reply) is dict
            and set(reply) <= {"ticket", "answers", "relations"}
            and reply["ticket"] == ticket(req),
            "stale_reply",
        )
        answers = reply["answers"]
        require(type(answers) is dict and set(answers) <= set(tasks) <= set(FIELDS), "unrequested_field")
        ix = index_block(req["views"])
        risks = {}
        for f, t in tasks.items():
            if f == REF:
                loc = {g.at: g.meta for g in bundle.local if g.kind == "entry"}
                for row in t["current"]:
                    i = row["index"]
                    require(
                        old[f][i] == row["text"]
                        and loc[i].get("page") == row["page"]
                        and loc[i].get("uid") == row["uid"],
                        "stale_entry",
                    )
                    risks[i] = loc[i].get("risk")
            else:
                require(t["current"] == old[f], "stale_field")
                if f == "AFFILIATION":
                    require(t["authors"] == old["AUTHOR"], "stale_byline")
    except FAILURES as err:
        for f in tasks:
            if f in log:
                log[f].update(status="rejected", error=str(err)[:80])
        return out, log, []
    for f, answer in answers.items():
        try:
            val, rec = one_field(f, old[f], tasks[f], answer, ix, risks, old)
            out[f] = list(val) if type(val) is list else val
            log[f] = dict(**rec, changed=old[f] != out[f])
        except FAILURES as err:
            log[f].update(status="rejected", error=str(err)[:80])
    relations = []
    if reply.get("relations") and "AFFILIATION" in answers:
        try:
            require(log["AFFILIATION"]["status"] in ("repaired", "keep"), "unverified_units")
            relations = links(
                reply["relations"], ix, tasks["AFFILIATION"]["pages"], out["AUTHOR"], out["AFFILIATION"]
            )
        except FAILURES as err:
            log["AFFILIATION"]["relation_error"] = str(err)[:80]
    elif log["AFFILIATION"]["changed"] and out["AUTHOR"]:
        log["AFFILIATION"]["relation_error"] = "no_relation_evidence"
    return out, log, relations
