"""Use printed summary boundaries across columns, title bands and page breaks."""

import re
import unicodedata

VERSION = "printed_synopses_v1"
RULES = (
    "department_summary", "dash_summary", "framed_front_summary", "primary_front_summary",
    "detached_summary_label", "continued_before_terms", "method_headings", "ending_national_summary",
)
_KO = re.compile("[가-힣]")
_FORBIDDEN = re.compile(
    r"(?i)[\x00-\x08\ue000-\uf8ff\ufffd]|@|https?://|www\.|<table|orcid|ISSN|"
    r"\b(?:correspond(?:ence|ing)\s+(?:author|to)|received(?:\s*[:：]|\s+\d{1,2}|\s+[A-Z][a-z]+\s+\d+)|copyright|references|fig\.|key\s*words?\s*:)\b|"
    r"투고일|게재확정|주제어\s*:|접수일|참고문헌"
)
_EN_END = re.compile(r"(?im)^[ \t]*key[ \t]*words?[ \t]*[:：—–\-]")
_DASH = re.compile(r"(?im)^[ \t]*Abstract[ \t]*[-–—][ \t]*(?=[A-Z])")
_FRAME = re.compile(r"(?im)^[ \t]*([❙│|])[ \t]*Abstract[ \t]*\1[ \t]*\n")
_UNIT = re.compile(r"\b(?:Departments?|Division|College|School|Center|Institute)\s+of\b", re.I)
_ADDRESS = re.compile(r"\b(?:University|Hospital|College|School of Medicine|Institute|Medical Center)\b", re.I)
_COUNTRY = re.compile(r"(?im)^.*\bKorea\.?[ \t]*\n")
_LOCAL = re.compile(r"(?m)^[ \t]*\[?국문\s*초록\]?[ \t]*\n")
_TAIL = re.compile(r"(?m)^[ \t]*(?:〈주요[ \t]*용어〉|핵심어[ \t]*[:：]|주제어[ \t]*[:：])")
_HEADER = re.compile(r"^(?:\d{1,4}|\d{1,4}\s+.{1,38}제\s*\d+\s*권\s*제?\s*\d+호(?:\([^()]{1,16}\))?)$")
_FOOT = re.compile(r"^(?:\*{1,3}(?:\s|$)|[가-힣· ]{2,30}(?:대학교|대학원|연구소|연구원)\*?$)")


def _key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "").casefold() if c.isalnum())


def _flat(s):
    # Some fonts map the discretionary hyphen at a line wrap to STX.
    return " ".join(re.sub(r"(?<=[A-Za-z])\x02(?=[a-z])", "", s).split())


def _witness(region, body):
    by_channel = {}
    index = {}
    target = _key(body)
    for unit in region:
        for reading in unit.get("readings") or []:
            ch = reading.get("ch")
            if not ch:
                continue
            seq = _key(reading.get("text"))
            by_channel[ch] = by_channel.get(ch, "") + seq
            if target[:28] in seq or target[-28:] in seq:
                index[unit.get("uid")] = unit.get("box")
    hits = sorted(ch for ch, text in by_channel.items() if target[:28] in text and target[-28:] in text)
    return {"channels": hits, "units": [{"uid": k, "box": v} for k, v in index.items() if k]} if len(hits) >= 2 else None


def _english(front, units):
    ends = list(_EN_END.finditer(front))
    if len(ends) != 1:
        return
    end = ends[0]
    prefix = front[:end.start()]
    dash = list(_DASH.finditer(prefix))
    frame = list(_FRAME.finditer(prefix))
    headings = list(re.finditer(r"(?m)^(Purpose|Methods?|Results?|Conclusions?):\s*", prefix))
    if (
        [h[1].rstrip("s") for h in headings] == ["Purpose", "Method", "Result", "Conclusion"]
        and not (dash or frame)
        and re.search(r"(?i)\b(?:received|correspondence|corresponding author)\b", front[end.end():])
        and not re.search(r"(?im)^abstract\b", prefix)
    ):
        start, opening, rule = headings[0].start(), headings[0][0].strip(), "method_headings"
    elif len(dash) + len(frame) == 1:
        match = (dash or frame)[0]
        start = match.end()
        opening = match[0].strip()
        rule = "dash_summary" if dash else "framed_front_summary"
    else:
        if dash or frame or re.search(r"(?im)^\s*abstract\b", prefix):
            return
        addresses = list(_COUNTRY.finditer(prefix))
        if not addresses:
            return
        start = addresses[-1].end()
        address = "\n".join(prefix[:start].strip().splitlines()[-6:])
        if not (_UNIT.search(address) and _ADDRESS.search(address)):
            return
        if not re.search(r"(?i)(?:correspondence|corresponding author|received\b)", front[end.end():]):
            return
        opening = addresses[-1][0].strip()
        rule = "department_summary"
    body = _flat(prefix[start:])
    if (
        not 190 <= len(body) <= 4800
        or not re.match("[A-Z]", body)
        or not body.endswith((".", "?", "!", ".”", ".)"))
        or _KO.search(body)
        or _FORBIDDEN.search(body)
        or re.search(r"(?i)^(?:E-mail|(?:\d+\s*)?Departments? of|Received|Introduction\s)", body)
        or body.count("(") != body.count(")")
    ):
        return
    proof = _witness(units(1), body)
    if proof:
        return rule, body, dict(proof, head=opening, tail=end[0], start=body[:55], end=body[-55:])


def _continued(first, second, old, units):
    heads = list(_LOCAL.finditer(first))
    tails = list(_TAIL.finditer(second))
    if len(heads) != 1 or len(tails) != 1 or _TAIL.search(first) or not old:
        return
    head, tail = heads[0], tails[0]
    left = [v.strip() for v in first[head.end():].splitlines() if v.strip()]
    right = [v.strip() for v in second[:tail.start()].splitlines() if v.strip()]
    if not right or len(left) < 4 or len(right) > 30:
        return
    header = right.pop(0) if _HEADER.fullmatch(right[0]) else ""
    foot = next((i for i, row in enumerate(left) if _FOOT.match(row)), None)
    if foot is None or foot < 3 or len(left) - foot > 7:
        return
    notes = left[foot:]
    if not any(s.startswith("*") for s in notes) or not any(
        re.search(r"대학|연구|교수|과정|센터|강사|박사|학예", s) for s in notes
    ):
        return
    if not header and not (right and re.match("[가-힣]", right[0])):
        return
    a, b = _flat(" ".join(left[:foot])), _flat(" ".join(right))
    if (
        len(_key(a)) < 90 or not b or len(b) > 1650
        or not re.search(r"다\.[’”]?$", b)
        or _FORBIDDEN.search(a + b)
        or re.search(r"(?:^|\s)[ⅠⅡⅢI]+\.\s*(?:서론|머리말|들어가며)", b)
        or re.search(r"^\d+[.)]\s*(?:서론|머리말)", b)
        or not _key(old).startswith(_key(a)[:35])
        or _key(old) == _key(a + b)
    ):
        return
    wa, wb = _witness(units(1), a), _witness(units(2), b)
    if wa and wb:
        return a + "\n" + b, dict(pages=[1, 2], parts=[a, b], head=head[0].strip(), tail=tail[0],
                                     notes=notes, next_header=header, witnesses=[wa, wb])


def _detached(second, meta, old, units):
    # On a contents leaf the summary label may be emitted after the body.
    if not old or not re.search(r"●\s*논문투고일", second):
        return
    rows = [v.strip() for v in second.splitlines() if v.strip()]
    stops = [i for i, s in enumerate(rows) if re.match(r"^주제어\s+\S", s)]
    if len(stops) != 1 or rows.count("국문초록") != 1:
        return
    start, stop = rows.index("국문초록"), stops[0]
    title = _key((meta.get("title") or {}).get("value"))
    if start == stop - 1:
        anchors = [i for i, s in enumerate(rows[:start]) if len(_key(s)) >= 22 and _key(old).startswith(_key(s)[:22])]
        if len(anchors) != 1:
            return
        body = _flat(" ".join(rows[anchors[0]:start]))
    else:
        indexes = [i for i in range(start + 2, min(start + 6, stop)) if _key(" ".join(rows[start + 1:i])) == title]
        if len(indexes) != 1:
            return
        body = _flat(" ".join(rows[indexes[0]:stop]))
    if (
        len(_key(body)) < 140 or _key(body) == _key(old)
        or not body.endswith("다.") or _FORBIDDEN.search(body)
        or not (_key(body)[:35] in _key(old) or _key(body)[-35:] in _key(old))
    ):
        return
    witness = _witness(units(2), body)
    if witness:
        return body, dict(witness, head="국문초록", tail=rows[stop], start=body[:46], end=body[-46:])


def _ending(pages, old, units):
    if not _FRAME.search(pages.get(1, "")) or not old or _KO.search(old):
        return
    found = []
    for pg in sorted(pages)[-2:]:
        page = pages[pg]
        headers = list(_LOCAL.finditer(page))
        ends = list(re.finditer(r"(?<![가-힣])주제어\s*[:：]", page))
        if pg <= 2 or len(headers) != 1 or len(ends) != 1 or headers[0].end() >= ends[0].start():
            continue
        body = _flat(page[headers[0].end():ends[0].start()])
        if (
            not 120 <= len(_KO.findall(body)) <= 2100 or not body.endswith("다.")
            or _FORBIDDEN.search(body) or "서론\n" in body
        ):
            continue
        anchor = _witness(units(pg), body)
        if anchor:
            found.append((body, pg, dict(anchor, head=headers[0][0], tail=ends[0][0], start=body[:46], end=body[-46:])))
    return found[0] if len(found) == 1 else None


def reconcile(meta, pages, units, offer, disabled):
    first, second = pages.get(1, ""), pages.get(2, "")
    if not first:
        return
    local = (meta.get("abstract") or {}).get("value") or ""
    english = (meta.get("abstract_en") or {}).get("value") or ""
    if "continued_before_terms" not in disabled and (cross := _continued(first, second, local, units)):
        offer("continued_before_terms", "abstract", cross[0], 1, cross[1])
    if "detached_summary_label" not in disabled and (label := _detached(second, meta, local, units)):
        offer("detached_summary_label", "abstract", label[0], 2, label[1])
    ending = _ending(pages, local, units)
    if ending and "ending_national_summary" not in disabled:
        offer("ending_national_summary", "abstract", *ending)
    record = _english(first, units)
    if not record:
        return
    rule, text, evidence = record
    if rule in disabled:
        return
    for field, old in (("abstract_en", english), ("abstract", local)):
        if _key(text) == _key(old):
            continue
        source = ((meta.get(field) or {}).get("confidence") or {}).get("source", "")
        tail = source == "layoutx_tail_english_without_header"
        if field == "abstract":
            if (
                "primary_front_summary" in disabled
                or _KO.search(local)
                or ending
                or _key(local) != _key(english)
                or _LOCAL.search(first + "\n" + second)
            ):
                continue
            active = "primary_front_summary"
        else:
            active = rule
        suspect = not old or tail or _KO.search(old) or _FORBIDDEN.search(old)
        if suspect or _key(old) in _key(text) or _key(text) in _key(old):
            offer(active, field, text, 1, dict(evidence, anchor_rule=rule))
