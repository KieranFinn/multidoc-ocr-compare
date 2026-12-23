"""Restrict a short-field review to complete, traceable heading blocks.

No new OCR, page lookup, external comparison or guessed coordinates. The caller
keeps the full resident index for other tasks and the independent byline check.
"""
from __future__ import annotations

import re
from dataclasses import replace

from .apply import FAILURES, key, require, ticket

SHORT = frozenset(("AUTHOR", "TITLE", "AUTHOR_EN", "TITLE_EN"))
_BREAK = re.compile(
    r"^(?:국문(?:초록|요약)|내용요약|초록|요약|목차|차례|주제어|키워드|abstract|keywords?|"
    r"(?:[ⅠI1]\.?)(?:서론|머리말|들어가며))", re.I
)
_SKIP = {"Footnote", "Page-footer", "Picture", "Table", "Page-header", "Page-number"}
_CREDIT = re.compile(r"주\s*저자|공동\s*저자|제\s*1\s*저자|교신\s*저자|옮김|번역\s*[:：]")


def _top(view):
    kept = []
    for block in view["blocks"]:
        box = block["box"]
        if not box or not block["readings"] or box[1] > 0.55 or block["role"] in _SKIP:
            continue
        raw = next(iter(block["readings"].values()))
        text = re.sub(r"^[#>*\[\s<【]+|\s+", "", raw)
        if _BREAK.match(text):
            if kept and box[1] > 0.24 and box[3] - box[1] < 0.18:
                break
            continue
        if box[3] - box[1] > 0.56 and any(
            other["role"] == "Section-header" and other["box"]
            and box[1] <= other["box"][1] < min(box[3], 0.4) and other is not block
            for other in view["blocks"]
        ):
            continue
        if len(kept) >= 2 and len(text) > 320 and box[1] > 0.28 and re.search(r"다\.|습니다|하였다", text[:220]):
            if not re.search(r"[†*|┃]|저자|대학|@|<sup", text[:110]):
                break
        kept.append(block)
    return kept


def _contains(blocks, token):
    return any(token in key(s) for b in blocks for s in b["readings"].values())


_SUBTITLE = re.compile(
    r"^(?:[-‐‑–—－:：]\s*(?:[A-Za-z가-힣一-鿿])|(?:with (?:a )?(?:focus|special)|focusing |centered on )"
    r"|.{7,90}(?:중심으로|관점에서|변천사|을 통해|를 통해))", re.I
)


def _continuation(block):
    if not block["box"] or block["role"] in _SKIP or block["box"][1] > 0.72:
        return False
    return sum(bool(_SUBTITLE.match(t.lstrip("# *")[:128])) for t in block["readings"].values()) >= 2


def _parallel_page(document, current, allowed, observed):
    """Look for a longer matching title on the first interior page, never in the body."""
    if not current or 1 not in allowed or 2 in allowed or 2 not in observed:
        return False
    page = document["pages"].get("2") or {}
    prefix = key(current)
    if len(prefix) < 16:
        return False
    for b in page.get("blocks", ()):
        if b["kind"] != "Section-header" or b["box"][1] > page["height"] * 0.48:
            continue
        hits = set()
        for ch, text in b.get("votes", ()):
            text = key(text)
            if text.startswith(prefix) and len(prefix) + 3 <= len(text) <= len(prefix) + 90:
                hits.add(ch)
        if len(hits) >= 2:
            return True
    return False


def _masthead(current, field, original, document):
    if not current:
        return False
    journal = original["JOURNAL_EN" if field == "TITLE_EN" else "JOURNAL"]
    if journal and key(current) == key(journal):
        return True
    # A bilingual issue cover may have only the local journal field populated.
    if not (field == "TITLE_EN" and original["JOURNAL"] and document):
        return False
    for b in document["pages"].get("1", {}).get("blocks", [])[:4]:
        if sum(key(current) in key(line) and key(original["JOURNAL"]) in key(line)
               and bool(re.search(r"제\s*\d+\s*호", line)) for _, line in b.get("votes", [])) >= 2:
            return True
    return False


def _other_heading(meta, field, document, allowed, observed):
    """Look for the article heading when the current block is a journal or body text."""
    if field == "AUTHOR_EN":
        # A foreign coauthor on the front page can be the only Latin name
        # there. Prefer a parallel list that independently repeats that name.
        from ..identity import relation

        page = (meta.get("title_en") or {}).get("page")
        if not page or page in allowed or page not in observed:
            return None
        names = [a["roman"] for a in meta.get("authors") or [] if a.get("roman")
                 and re.fullmatch("[가-힣]{2,5}", a.get("name") or "")
                 and not relation(a["name"], a["roman"])]
        if not names:
            return None
        evidence = document["pages"].get(str(page)) or {}
        for block in evidence.get("blocks", ()):
            if block["kind"] in _SKIP or block["box"][1] > evidence["height"] * 0.55:
                continue
            for name in names:
                if sum(key(name) in key(t) and re.search(r"[*†]\s*[,·ㆍ⋅]|[·ㆍ⋅]", t[:140]) is not None
                       and len(re.findall("[A-Za-z]{2,}", t[:140])) >= 4
                       for _, t in block.get("votes", [])) >= 2:
                    return page
        return None
    if not field.startswith("TITLE"):
        return None
    current = (meta.get(field.lower()) or {}).get("value")
    journals = {f: (meta.get(f.lower()) or {}).get("value") for f in ("JOURNAL", "JOURNAL_EN")}
    if 1 in allowed and _masthead(current, field, journals, document):
        return next((p for p in (3, 2) if p in observed and p not in allowed), None)
    if field != "TITLE_EN" or not current:
        return None
    page = (meta.get("abstract_en") or {}).get("page")
    if not page or page in allowed or page not in observed:
        return None
    # Use the abstract's own heading for a body selection, author run, or citation.
    if (any(2 < p < document["count"] - 2 for p in allowed)
            or re.search(r"\([12]\d{3}\)|[·⋅ㆍ]|\b[A-Z]+,\s|^.{0,38}[:：][^:]{1,30}$", current)
            or len(current.split()) < 6 or len(current) > 240):
        return page
    return None


_ABSTRACT = re.compile(r"^[#\s<\[(〈【❙]*abstract\b[\s>\])〉】❙]*", re.I)
_OTHER_CONTENT = re.compile(
    r"(?i)(?:\((?:18|19|20)\d{2}\)|\bibid\.|^article\s+[a-z]\s+\d|"
    r"^this (?:research|work) was supported\b|^[〈<\[]표[-\s]*\d|"
    r"^[A-Za-z ,.-]+(?:18|19|20)\d{2}\s*[-~]\s*(?:18|19|20)\d{2}\)?$)"
)


def _abstract_heading(blocks):
    """An abstract marker may be on the same OCR block as the English title."""
    for i, block in enumerate(blocks):
        if not block["box"] or block["role"] in _SKIP:
            continue
        for raw in block["readings"].values():
            m = _ABSTRACT.match(raw)
            if not m:
                continue
            start = i if re.search("[A-Za-z]{3}", raw[m.end():]) else i + 1
            if start < len(blocks) and any(
                len(re.findall(r"[A-Za-z]{2,}", t[:180])) >= 4
                for t in blocks[start]["readings"].values()
            ):
                return [b for b in blocks[i:start + 2] if b["box"] and b["readings"] and b["role"] not in _SKIP]
    return []


def region(view, field, current):
    """Keep local credits and continuation lines. An unsafe crop falls back to the allowed page."""
    require(field in SHORT, "not_heading")
    blocks = view["blocks"]
    kept = _top(view)
    if field == "TITLE_EN":
        heading = _abstract_heading(blocks)
        if heading and (not current or not _contains(kept, key(current))):
            retained = {b["uid"] for b in kept + heading}
            kept = [b for b in blocks if b["uid"] in retained]
    if not kept or len(kept) == len(blocks):
        return view
    if field.startswith("AUTHOR"):
        # Translators, corresponding authors and stacked bylines may sit below a separator.
        keep = {b["uid"] for b in kept}
        for b in blocks:
            if b["box"] and any(_CREDIT.search(t[:240]) for t in b["readings"].values()):
                keep.add(b["uid"])
        kept = [b for b in blocks if b["uid"] in keep]
        # A bilingual contact block can be immediately below its role block.
        if field == "AUTHOR_EN":
            for b in blocks:
                if b["box"] and b["box"][1] < 0.8 and b["role"] not in _SKIP and any(
                    re.match(r"^[A-Za-zÀ-ž'’., -]{4,64}\n", text) and "@" in text
                    for text in b["readings"].values()
                ):
                    keep.add(b["uid"])
            kept = [b for b in blocks if b["uid"] in keep]
    elif current:
        token = key(current)
        for i, b in enumerate(blocks[:-1]):
            if b in kept and _contains([b], token) and _continuation(blocks[i + 1]):
                if blocks[i + 1] not in kept:
                    kept = [k for k in blocks if k in kept or k is blocks[i + 1]]
                break
    # A second heading below the abstract or a running title can make a fixed
    # Y threshold unsafe. Never hide the only block attesting a current item.
    values = current if isinstance(current, list) else [current]
    for word in values:
        token = key(word) if word else ""
        if len(token) >= 2 and not _contains(kept, token) and _contains(blocks, token):
            return view
    if field.endswith("_EN") and not any(
        re.search("[A-Za-z]{3}", t) and not re.match(r"(?i)^(https?://|doi\b|[ep]?issn)", t)
        for b in kept for t in b["readings"].values()
    ):
        return view
    return dict(view, blocks=kept)


def _refocus(prepared, name, task, views):
    """Suppress a cover masthead or body page when the article heading is also present."""
    current = task["current"]
    if not name.startswith("TITLE") or not current:
        return task, views
    original = prepared.bundle.original
    masthead = _masthead(current, name, original, prepared.printed)
    suspect = masthead or (name == "TITLE_EN" and bool(_OTHER_CONTENT.search(current)))
    focus = []
    if masthead:
        focus = [p for p, v in views.items() if p != 1 and any(
            b["role"] == "Section-header" and b["readings"] and b["box"] and b["box"][1] < 0.55
            for b in v["blocks"])]
    elif name == "TITLE_EN" and len(views) > 1:
        abstract = key(original["ABSTRACT_EN"] or "")[:44]
        for p, view in views.items():
            blocks = view["blocks"]
            if _contains(blocks, key(current)):
                continue
            if _abstract_heading(blocks) or (len(abstract) >= 20 and _contains(blocks, abstract)
                    and any(b["role"] == "Section-header" and b["box"] and b["box"][1] < 0.45
                            and any(len(re.findall("[a-zA-Z]{2,}", t)) >= 5 for t in b["readings"].values())
                            for b in blocks)):
                focus.append(p)
    if len(focus) == 1:
        p = focus[0]
        return dict(task, pages=[p], check_heading=True), {p: views[p]}
    return (dict(task, check_heading=True) if suspect else task), views


def select(prepared, fields):
    """Seal a disjoint request and include only pages allowed for its fields."""
    req = prepared.request
    require(prepared.digest == ticket(req), "stale_request")
    tasks = {f: req["tasks"][f] for f in fields}
    require(tasks and all(prepared.decisions[f]["send"] for f in tasks), "unrequested_field")
    pages = {p for t in tasks.values() for p in t["pages"]}
    views = {p: v for p, v in req["views"].items() if p in pages}
    require(pages == views.keys(), "missing_view")
    if set(tasks) == {"REFERENCE"}:
        from .reference_check import focus
        tasks, views = focus(prepared, tasks["REFERENCE"], views)
    if set(tasks) == {"ABSTRACT"} and prepared.decisions["ABSTRACT"].get("summary_pages"):
        from .korean_extract import focus

        tasks, views = focus(prepared, tasks["ABSTRACT"], views)
    if set(tasks) == {"ABSTRACT_EN"} and prepared.decisions["ABSTRACT_EN"].get("summary_pages"):
        from .abstract_extract import focus

        tasks, views = focus(prepared, tasks["ABSTRACT_EN"], views)
    if len(tasks) == 1 and (f := next(iter(tasks))) in SHORT:
        tasks[f], views = _refocus(prepared, f, tasks[f], views)
        views = {p: region(v, f, tasks[f]["current"]) for p, v in views.items()}
        if f == "AUTHOR":
            if any(re.search(r"[가-힣]\s*[（(][一-鿿]{2,8}[）)]", s) for s in tasks[f]["current"]):
                tasks[f] = dict(tasks[f], preserve_hanja=True)
            if any("옮김" in t for v in views.values() for b in v["blocks"] for t in b["readings"].values()):
                tasks[f] = dict(tasks[f], translation_credit=True)
    return replace(prepared, request=dict(tasks=tasks, views=views))


def nominate(meta, document, decisions, cap, known, limits):
    """Nominate an eligible missed byline only on an already requested page."""
    row = decisions["AUTHOR"]
    if (row["send"] or not row["eligible"] or not known or not limits.check_boundaries
            or sum(d["send"] for d in decisions.values()) >= cap + limits.bonus
            or not set(row["pages"]).intersection(known)):
        return
    from .byline import reconcile

    try:
        checked, proof = reconcile(meta, document)
    except FAILURES:
        return
    if (proof and proof["page"] in row["pages"] and proof["page"] in known
            and len(checked["authors"]) > len(meta["authors"])):
        row.update(send=True, pages=[proof["page"]], review_reason="printed_byline_gap")


def recover_parallel_names(index, bundle, decisions, gate, known, limits):
    """Recover a missing candidate under the parallel title on a scanned page.

    Require an existing Latin coauthor and two independent, co-located OCR
    readings for the entire list. This only restores a missing review opportunity.
    """
    from . import recover
    from .risk import short_field

    task = decisions["AUTHOR_EN"]
    if (not known or not limits.rescue or task["send"] or task["eligible"]
            or bundle.info.get("missing") or bundle.info.get("upstream_abstain")
            or bundle.groups["AUTHOR_EN"].choices or bundle.original["AUTHOR_EN"]
            or not decisions["AUTHOR"]["send"] or task["score"] < limits.overflow_minimum
            or sum(r["send"] for r in decisions.values()) >= gate.cap + limits.bonus):
        return
    title = key(bundle.original["TITLE_EN"] or "")
    names = bundle.original["AUTHOR"]
    if len(title) < 18 or not any(re.search("[A-Za-z]{3}", n) for n in names):
        return
    used = {p for r in decisions.values() if r["send"] for p in r["pages"]}
    candidates = {}
    for p, blocks in index.by_page.items():
        if p not in bundle.info["observed"] or len((used | {p}) - known) > limits.page_budget:
            continue
        for i, b in enumerate(blocks):
            if b.y > 0.55 or b.role != "Text" or not any(
                t.role in ("Section-header", "Title") and title in t.key for t in blocks[max(0, i-2):i]
            ):
                continue
            for reading in recover.get_votes(index, b):
                parts = recover.parse_block(reading.text, False)
                if not 2 <= len(parts) <= 16 or len(set(map(key, parts))) != len(parts):
                    continue
                if not any(key(s) in key(n) for s in parts for n in names if len(key(s)) >= 7):
                    continue
                spans = recover.locate(index, p, parts, b.uid)
                if len({s.src.channel for s in spans}) >= 2:
                    candidates[p, tuple(map(key, parts))] = recover.Offer(
                        "AUTHOR_EN", parts, "parallel_byline", spans
                    )
    if len(candidates) != 1:
        return
    recover.augment(index, bundle, {"AUTHOR_EN": next(iter(candidates.values()))})
    focus = short_field(bundle, "AUTHOR_EN", [], set(bundle.info["observed"]))
    if focus.eligible:
        task.update(send=True, eligible=True, pages=list(focus.pages), review_reason="parallel_byline",
                    signals=list(focus.reasons), locators=list(focus.location))


def _displaced_title(current, pages, document):
    """Require both a wrong role and a separate English heading, never a short length alone."""
    author = re.fullmatch(r"[A-Za-zÀ-ž ,.'’\-]{3,44}(?:[·⋅ㆍ][A-Za-zÀ-ž ,.'’\-]{3,44})+", current)
    position = re.match(r"^[A-Za-z ,.'’\-]{3,45}\s*\([^)]*\b(?:School|University|Professor|Teacher)\b", current, re.I)
    prose = re.match(r"(?i)^(?:first|second|third|finally|in conclusion),\s.{45,}\.$", current)
    if not (author or position or prose):
        return False
    for page in pages:
        native = document["pages"].get(str(page)) or {}
        for block in native.get("blocks", ()):
            if (block["kind"] not in ("Section-header", "Title")
                    or block["box"][1] > native["height"] * 0.53):
                continue
            supporting = {
                ch for ch, s in block.get("votes", ()) if len(re.findall("[A-Za-z]{2,}", s[:300])) >= 5
                and key(current) not in key(s)
            }
            if len(supporting) >= 2:
                return True
    return False


def _cut_subtitle(current, blocks):
    """Two readings continue a subtitle that currently ends at a wrap inside the block."""
    tail = key(current)[-10:]
    if len(tail) < 10 or not re.search("[가-힣]", tail):
        return False
    for block in blocks:
        if block["role"] not in ("Text", "Section-header") or not block["box"] or block["box"][1] > 0.5:
            continue
        n = 0
        for text in block["readings"].values():
            if not re.match(r"^[#\s]*[-‐‑–—－:：]", text) or len(text) > 200:
                continue
            # A whole team of authors can follow a complete subtitle in the same
            # OCR block. Never count the byline below it as a continuation.
            joined = re.sub(r"\n\s*(?=[「『〈《“‘【])", "", text)
            for line in joined.splitlines():
                line = re.split(r"<sup>|[†‡*|┃]", line, maxsplit=1)[0]
                prefix, found, rest = key(line).partition(tail)
                if found and len(prefix) < 60 and len(rest) >= 9 and re.search("[가-힣]", rest):
                    n += 1
                    break
        if n >= 2:
            return True
    return False


def extend_titles(meta, document, decisions, cap, known, limits, observed):
    """Use only observed heading pages, within the original workload and page budgets."""
    if not known or not limits.check_boundaries:
        return
    from .context import page_view

    used = {p for d in decisions.values() if d["send"] for p in d["pages"]}
    title_en = (meta.get("title_en") or {}).get("value")
    displaced = title_en and _displaced_title(title_en, decisions["TITLE_EN"]["pages"], document)
    titles = ("TITLE_EN", "TITLE") if displaced else ("TITLE", "TITLE_EN")
    for f in (*titles, "AUTHOR_EN"):
        row = decisions[f]
        current = (meta.get(f.lower()) or {}).get("value") if f != "AUTHOR_EN" else None
        if (not current and f != "AUTHOR_EN") or not row["eligible"] or not row["pages"]:
            continue
        pages = list(row["pages"])
        reason = None
        if f == "TITLE_EN" and displaced and not row["send"]:
            reason = "misplaced_title"
        elif _parallel_page(document, current, pages, observed):
            pages.append(2)
            reason = "parallel_heading"
        elif extra := _other_heading(meta, f, document, pages, observed):
            pages.append(extra)
            reason = "article_heading"
        elif not row["send"] and current:
            for p in sorted(set(pages).intersection(used)):
                if str(p) not in document["pages"]:
                    continue
                blocks = page_view(p, document, {})["blocks"]
                if f == "TITLE" and _cut_subtitle(current, blocks):
                    reason = "subtitle_wrap"
                    break
                if any(b["role"] == "Section-header" and _contains([b], key(current))
                       and _continuation(blocks[i + 1]) for i, b in enumerate(blocks[:-1])):
                    reason = "subtitle_continuation"
                    break
        if not reason or len((used | set(pages)) - known) > limits.page_budget:
            continue
        if row["send"]:
            row.update(pages=sorted(set(pages)), evidence_reason=reason)
        elif sum(d["send"] for d in decisions.values()) < cap + limits.bonus:
            if pages != row["pages"]:
                pages = sorted(set(pages))
            row.update(send=True, pages=pages, review_reason=reason)
        else:
            continue
        used.update(pages)


def _transport(parts):
    states = {p["status"] for p in parts}
    status = dict(status=next(iter(states)) if len(states) == 1 else "partial", parts=parts)
    for key_name in ("model", "channel", "direct"):
        values = {p[key_name] for p in parts if key_name in p}
        if len(values) == 1:
            status[key_name] = values.pop()
    usage = {}
    for part in parts:
        for name, n in part.get("usage", {}).items():
            if type(n) is int and n >= 0:
                usage[name] = usage.get(name, 0) + n
    if usage:
        status["usage"] = usage
    return status


def _title(field, proposed, original):
    """Remove an exact, separately extracted parallel title, never translate or add characters."""
    cleaned = re.sub(r"\s+", " ", proposed).strip()
    if field != "TITLE" or not re.search("[가-힣]", cleaned):
        return cleaned
    english = key(original.get("TITLE_EN") or "")
    if len(english) < 16 or not key(cleaned).endswith(english):
        return cleaned
    for m in re.finditer(r"\s+(?=[A-Za-z])", cleaned):
        if key(cleaned[m.end():]) == english:
            prefix = cleaned[:m.start()].rstrip(" -:–—")
            if re.search("[가-힣]", prefix) and key(original.get("TITLE") or "") in key(prefix):
                return prefix
    return cleaned


def _book_cover(views, evidence):
    """An illustration below a review's byline is not an English article heading."""
    for e in evidence:
        blocks = views[e["page"]]["blocks"]
        if not any(key(s) == "서평" for b in blocks for s in b["readings"].values()):
            return False
        box = next(b["box"] for b in blocks if b["uid"] == e["uid"])
        if not any(b["role"] == "Picture" and b["box"] and b["box"][1] < box[1]
                   for b in blocks):
            return False
    return bool(evidence)


def _printed_repetition(prepared, text, evidence):
    """Restore an adjacent word only when PDF text and two cited OCR channels agree."""
    if not prepared.printed or len(text.split()) < 6 or len(text) > 600:
        return text, None
    channels = {}
    for e in evidence:
        channels.setdefault((e["page"], e["uid"]), set()).add(e["channel"])
    alternatives = {}
    for (p, uid), cited in channels.items():
        if len(cited) < 2:
            continue
        native = prepared.printed["pages"].get(str(p)) or {}
        pdf = key(" ".join(row["text"] for row in native.get("rows", [])))
        if not pdf:
            continue
        block = next(b for b in prepared.request["views"][p]["blocks"] if b["uid"] == uid)
        options = {ch: key(block["readings"][ch]) for ch in cited}
        for match in re.finditer(r"\b([a-zA-Z]{2,24})\s+\1\b", "\n".join(block["readings"].values()), re.I):
            word = match[1]
            for point in re.finditer(r"\b" + re.escape(word) + r"\b", text, re.I):
                candidate = text[:point.end()] + " " + word + text[point.end():]
                token = key(candidate)
                if token not in pdf:
                    continue
                votes = sorted(c for c, value in options.items() if token in value)
                if len(votes) >= 2:
                    alternatives[candidate] = dict(page=p, uid=uid, channels=votes)
    return next(iter(alternatives.items())) if len(alternatives) == 1 else (text, None)


def _clean(prepared, new, log, answers):
    original = prepared.bundle.original
    # A transport change never authorizes arbitrary rewrites of supported text.
    for f in ("TITLE", "TITLE_EN", "AUTHOR", "AUTHOR_EN"):
        if not log[f]["changed"]:
            continue
        old, proposed = original[f], new[f]
        if f.startswith("TITLE"):
            value = _title(f, proposed, original)
            if f == "TITLE_EN" and (not re.search("[A-Za-z]", value)
                    or len(re.findall("[가-힣]", value)) > len(re.findall("[a-zA-Z]", value))):
                new[f] = old
                log[f].update(status="rejected", changed=False, error="not_english_title")
                continue
            if f == "TITLE_EN":
                evidence = answers[f]["evidence"]
                if _book_cover(prepared.request["views"], evidence):
                    new[f] = old
                    log[f].update(status="rejected", changed=False, error="book_cover_only")
                    continue
                value, repeated = _printed_repetition(prepared, value, evidence)
                if repeated:
                    log[f]["printed_repeat"] = repeated
            if f == "TITLE" and prepared.pdf_path and prepared.printed and key(value) != key(old or ""):
                from .scan_heading import verify

                try:
                    reading = verify(prepared.printed, prepared.pdf_path, answers[f]["evidence"], value, old)
                except (OSError, ValueError, IndexError, KeyError, TypeError, ImportError, RuntimeError) as exc:
                    log[f]["scan_skipped"] = type(exc).__name__
                else:
                    if reading:
                        value, log[f]["printed_glyph"] = reading
            same = key(value.replace("ㆍ", "·")) == key((old or "").replace("ㆍ", "·"))
        else:
            value = [name.strip().rstrip(",，").strip() for name in proposed]
            same = list(map(key, value)) == list(map(key, old))
        if same:
            new[f] = old
            log[f].update(status="keep", changed=False, formatting_only=True)
        elif value != proposed:
            log[f]["cleaned"] = True
            new[f] = value


def _align(new, log, links):
    """An independent roster must not inherit position-based links for other people."""
    if links and [key(row["author"]) for row in links] != [key(n) for n in new["AUTHOR"]]:
        log["AFFILIATION"]["relation_error"] = "byline_changed"
        return []
    return links


def _for_byline(prepared, names):
    """Give the affiliation task the verified author order, without expanding its pages."""
    updated = dict(prepared.bundle.original, AUTHOR=list(names))
    tasks = dict(prepared.request["tasks"])
    tasks["AFFILIATION"] = dict(tasks["AFFILIATION"], authors=list(names))
    return replace(
        prepared,
        bundle=replace(prepared.bundle, original=updated),
        request=dict(prepared.request, tasks=tasks),
    )


def decide(prepared, send):
    """Validate each reply in its own view before merging any accepted fields.

    A reply may not cite a UID seen only by a different task, even on the same
    page. Never graft an answer onto a new ticket or merge unverified text.
    """
    from .apply import finalize

    req = prepared.request
    tasks = req["tasks"]
    new, log, links = finalize(prepared.bundle, req)
    answers, parts = {}, []

    def execute(fields):
        nonlocal links
        item = select(prepared, fields)
        updated_byline = "AFFILIATION" in fields and log["AUTHOR"]["changed"]
        if updated_byline:
            item = _for_byline(item, new["AUTHOR"])
        values, details, verified, replies, status = item.decide(True, send)
        summary = next((f for f in fields if f in ("ABSTRACT", "ABSTRACT_EN")
                        and item.request["tasks"][f].get("mode")), None)
        if summary:
            if summary == "ABSTRACT":
                from .korean_extract import followup
                label = "korean_abstract"
            else:
                from .abstract_extract import followup
                label = "english_abstract"

            second = followup(item, details)
            if second is not None:
                counts = {str(p): len(v["blocks"]) for p, v in item.request["views"].items()}
                parts.append(dict(status, fields=fields, ticket=item.digest, blocks=counts,
                                  available=sum(counts.values()), context=label,
                                  issue=details[summary]["error"]))
                item = second
                values, details, verified, replies, status = item.decide(True, send)
        for f in fields:
            new[f], log[f] = values[f], details[f]
            if item.request["tasks"][f].get("check_heading") and log[f]["status"] == "keep":
                log[f].update(status="defer", error="no_article_heading")
            if details[f]["status"] not in ("rejected", "no_response") and f in replies:
                answers[f] = replies[f]
        if "AFFILIATION" in fields:
            links = verified
        pages = item.request["views"]
        counts = {str(p): len(v["blocks"]) for p, v in pages.items()}
        total = sum(len(req["views"][p]["blocks"]) for p in {p for f in fields for p in tasks[f]["pages"]})
        parts.append(dict(status, fields=fields, ticket=item.digest, blocks=counts, available=total,
                          context="heading" if sum(counts.values()) < total else "full"))
        if summary:
            checked = item.request["tasks"][summary].get("check")
            parts[-1]["context"] = label + ("_check" if checked else "")
        if fields == ["REFERENCE"] and item.request["tasks"]["REFERENCE"].get("mode"):
            parts[-1].update(context="reference_items", check=item.request["tasks"]["REFERENCE"]["check"])
        if updated_byline:
            parts[-1]["byline_ticket"] = next(q["ticket"] for q in parts if q["fields"] == ["AUTHOR"])

    for f in tasks:
        if f in SHORT:
            execute([f])
    _clean(prepared, new, log, answers)
    rest = [f for f in tasks if f not in SHORT]
    if "AFFILIATION" in rest and log["AUTHOR"]["changed"]:
        # The new byline now controls a separate relation check. Its reply
        # schema should never mix in bibliography edit operations.
        execute(["AFFILIATION"])
        rest.remove("AFFILIATION")
    for f in ("ABSTRACT_EN", "ABSTRACT"):
        if f in rest and prepared.decisions[f].get("summary_pages"):
            execute([f])
            rest.remove(f)
    if "REFERENCE" in rest:
        execute(["REFERENCE"])
        rest.remove("REFERENCE")
    if rest:
        execute(rest)
    require(prepared.digest == ticket(req), "stale_request")
    links = _align(new, log, links)
    return new, log, links, answers, _transport(parts)


def retry(prepared, meta, document, pages, fields, *, diagnostic=False):
    """Explicit, field-only review of the caller's local snapshot.

    The selection is just a set of names. Resolve values and pages locally. The
    classifier's scores are preserved and manual selection is recorded separately.
    """
    from .candidates.core import project
    from .context import requests

    selected = set(fields)
    require(selected and selected <= SHORT, "not_heading")
    require(not prepared.bundle.info.get("missing"), "missing_evidence")
    # An explicit diagnostic may request a reading for an abstained article.
    # Preserve the abstention flag so finalize() always rejects publication.
    require(diagnostic or not prepared.bundle.info.get("upstream_abstain"), "upstream_abstain")
    if prepared.printed is not None:
        require(prepared.printed is document or (document.get("source")
                and prepared.printed.get("source") == document["source"]), "different_document")
    if prepared.article is not None:
        require(meta.get("doc") == prepared.article, "different_document")
    resident = document["pages"]
    snapshot = replace(prepared.bundle, original=project(meta))
    decisions = {f: dict(r, send=False) for f, r in prepared.decisions.items()}
    sizes = dict(prepared.sizes)
    for f in selected:
        choice = decisions[f]
        title = meta.get("title_en" if f.endswith("_EN") else "title") or {}
        allowed = list(choice["pages"])
        if not allowed and title.get("page"):
            allowed.append(title["page"])
        if f.startswith("TITLE") and _parallel_page(document, snapshot.original[f], allowed, snapshot.info["observed"]):
            allowed.append(2)
        elif extra := _other_heading(meta, f, document, allowed, snapshot.info["observed"]):
            allowed.append(extra)
        require(allowed and set(allowed) <= set(snapshot.info["observed"]), "no_heading_page")
        for p in allowed:
            page = resident.get(str(p)) or resident.get(p)
            sizes[p] = (page.get("frame") or (page["width"], page["height"])) if page else (
                pages[p]["w"], pages[p]["h"])
        choice.update(send=True, pages=allowed, retry=True, previously_sent=prepared.decisions[f]["send"])
    req = requests(snapshot, decisions, document, pages)
    return replace(prepared, bundle=snapshot, decisions=decisions, request=req, sizes=sizes,
                   printed=document)
