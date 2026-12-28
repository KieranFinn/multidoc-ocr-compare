"""Remove duplicated readings of a printed note and restore false cross-page joins."""

from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

from layoutx.ru.note_rows import _key, _body, _integer
from layoutx.ru.reference_overlap import _manual


def _page(a, p):
    return _key(" ".join(r.text for r in a.rows(p)))


def _box(parts):
    boxes = [v["box"] for v in parts]
    return [
        min(v[0] for v in boxes),
        min(v[1] for v in boxes),
        max(v[2] for v in boxes),
        max(v[3] for v in boxes),
    ]


def _body_members(a, p, b):
    """Use the unjoined channels; their own regions are in the original page coordinates."""
    if not b or not b.get("uid") or not p < a.count:
        return
    cp = b.get("cross_page") or {}
    if cp.get("role") != "tail" or cp.get("pages") != [p, p + 1] or not cp.get("joined"):
        return
    heads = [
        r for r in a.ocr(p + 1).get("unified", []) if r.get("cross_page", {}).get("merged_into") == b["uid"]
    ]
    if not heads or heads[0].get("type") != "Text" or not heads[0].get("main_text"):
        return
    h = a.ocr(p + 1).get("h") or 1
    if not heads[0].get("box") or heads[0]["box"][1] > 0.33 * h:
        return
    s = _key(heads[0]["main_text"])
    if len(s) < 40 or s[:40] not in _key(b["main_text"]):
        return
    if re.match(r"^\s*(?:<sup>|\$\s*\^|\d{1,3}\s+[A-Z])", heads[0]["main_text"]):
        return
    next_page = _page(a, p + 1)
    ocr_count = sum(
        any(_key(q.get("text"))[:24] == s[:24] for q in vals) for vals in heads[0].get("members", {}).values()
    )
    if not (next_page[:390].count(s[:28]) == 1 or ocr_count >= 2):
        return
    previous = {}
    for ch, items in b.get("members", {}).items():
        tail = []
        for part in items:
            if not part.get("text") or not part.get("box"):
                continue
            top = part["box"][1] / (a.ocr(p).get("h") or 1)
            if top < 0.40 or part.get("cat") == "Text" and top < 0.53:
                break
            if part.get("cat") in ("Footnote", "Text", "Page-footer"):
                tail.append(part)
        if tail:
            previous[ch] = tail
    if not previous:
        return
    return heads, previous


def _boundary(a, p, n, heads, groups):
    raw = n["raw"]
    value = _key(raw)
    marker = _key(heads[0]["main_text"])[:40]
    suffix = _key(" ".join(q["main_text"] for q in heads if q.get("main_text")))
    if value.count(marker) != 1:
        return
    i = value.index(marker)
    if not suffix.startswith(value[i:]) and not value[i:].startswith(suffix):
        return
    if i < 6:
        return
    # Find a *printed word boundary*, without cutting a title or dropping punctuation.
    matches = [
        m.start()
        for m in re.finditer(r"\s+", raw)
        if abs(m.start() - i) < i * 0.52 + 35 and _key(raw[m.end() : m.end() + 80]).startswith(marker)
    ]
    if len(matches) != 1:
        return
    cut = raw[: matches[0]].rstrip()
    if _key(cut) != value[:i] or len(cut) > 1450:
        return
    native = _page(a, p)
    support = {}
    for ch, items in groups.items():
        joined = _key(" ".join(q["text"] for q in items))
        if joined.endswith(value[:i]):
            support[ch] = items
    if not support or (len(support) < 2 and native.count(value[:i]) != 1):
        return
    # A completed sentence, a signed address or a short bibliographic citation
    # may sit above a genuine non-note continuation in the next text column.
    is_address = bool(
        re.search(
            r"(?i)universi|laboratoire|école |[a-z0-9]@|institut|doutor|graduad|professor|correspond|faculdade|depart[ea]ment|CNRS|C\.N\.R\.S\.|engenheir|CE[Pp]\s|hospital",
            cut,
        )
    )
    is_address = is_address and (
        not _integer(n) or bool(re.search(r"@|(?i:\bcedex\b|CEP\b|orcid|E-mail)\s*[:.\d ]*", cut))
    )
    if cut.count("(") != cut.count(")") or re.search(
        r"\|\s*(?:19|20)\d\d|(?i:\b(?:en|et|und|of|and|de|ou|au|do|da|das|du))$", cut
    ):
        return
    if not (
        is_address
        or re.search(
            r"[.?!…»)\]”]\s*\**$|\b(?:p{1,2}|art)\.\s*\d+(?:\s*[-–]\s*\d+)?(?: et \d+)?$|(?:https?://|www\.)\S+$",
            cut,
        )
        or re.search(r"(?:\d{1,2} [a-zà-ÿ]{3,11}|p\.\s?\d+[-–]\d+,\s?\w{3,9}\.?) (?:18|19|20)\d{2}$", cut)
        and native.count(value[:i]) == 1
        and len(support) >= 2
    ):
        return
    if n.get("page_end", p) != p and not is_address:
        return
    if not is_address and (
        i < 10 and len(support) < 2 or re.search(r"(?i)\b(?:p|pp|art|n|et al|vol|in|cf|ver)\.\s*$", cut)
    ):
        return
    parts = min(support.values(), key=lambda pieces: len(_key(" ".join(q["text"] for q in pieces))))
    box = _box(parts)
    if box[1] / a.ocr(p)["h"] < 0.51:
        return
    return (
        cut,
        box,
        dict(channels=sorted(support), next_page=p + 1, next_uid=heads[0]["uid"], source="page_members"),
    )


def _rebuild(a, n, raw, lang, *, box=None, num=None):
    from layoutx.latin.bibliography import _entry
    from layoutx.latin.library import Block
    from layoutx.ru.source import Line

    p = n["page"]
    page = a.pages[p - 1]
    img = a.ocr(p)
    box = box or n["box"]
    lw, lh = page["w"] / img["w"], page["h"] / img["h"]
    l = Line(p, box[0] * lw, box[1] * lh, box[2] * lw, box[3] * lh, 0, 0, -1, raw)
    b = Block(l, "Footnote", n["uid"], raw, raw, page["w"])
    q = _entry(a, raw, [b], note=str(num if num is not None else n["num"]))
    q.update(
        uid=n["uid"],
        page=p,
        page_end=p,
        box=box,
        confidence={"level": "mid", "source": lang + "_verified_note_edges"},
    )
    return q


def _scales(a, p, block, values, lang):
    if lang != "pt" or not block or len(values) < 3:
        return
    key = block.get("main_text") or ""
    if not key or _page(a, p).count(_key(key)) != 1:
        return
    plain = re.sub(r"</?sup>", "", key)
    if not all(_key(x["raw"]) in _key(key) for _, x in values):
        return
    if (
        re.search(r"\b(?:RMN|NMR)\s*\d{1,2}C", plain)
        and re.search(r"\b1H[-–]1H[-–](?:COSY|NOESY)", plain)
        and plain.startswith("* ")
        and values[0][1].get("num") == "*"
        and all(_integer(r) == 1 for _, r in values[1:])
    ):
        return "isotopes", plain[2:].strip()
    scale = re.match(
        r"^(\d+)\s+((?:Notas|Valores) atribuí[^\n;]+;\s*(\d+)\s*[–-]\s*aprovação máxima;\s*(\d+)\s*[–-]\s*desaprovação máxima[.;]?)$",
        plain,
    )
    if (
        scale
        and _integer(values[0][1]) == int(scale[1])
        and {int(scale[3]), int(scale[4])} == {_integer(r) for _, r in values[1:]}
    ):
        return "rating_scale", scale[2]


def _check(a, n, cache):
    p = n["page"]
    if p not in cache:
        cache[p] = _page(a, p), {b.get("uid"): b for b in a.ocr(p).get("unified", [])}
    return cache[p]


def _shorter(a, p, num, shorter, longer, notes):
    """A collapsed tail is removable only when its complete content is available separately."""
    x = _key(_body(shorter["raw"], num))
    y = _key(_body(longer["raw"], num))
    if not y.startswith(x) or x == y:
        return False
    pending = y[len(x) :]
    for j in range(num, num + 18):
        if not pending:
            return True
        if not pending.startswith(str(j)):
            continue
        options = {
            _key(_body(n["raw"], j)) for n in notes if n.get("page") in (p, p + 1) and _integer(n) == j
        }
        matches = [s for s in options if s and pending.startswith(str(j) + s)]
        if len(matches) != 1:
            return False
        pending = pending[len(str(j)) + len(matches[0]) :]
    return not pending


def _same_number(a, values, notes, cache):
    if len(values) != 2 or any(len(x.get("box") or []) != 4 for _, x in values):
        return
    (i, x), (j, y) = values
    p = x["page"]
    num = _integer(x)
    native, blocks = _check(a, x, cache)
    same = x["uid"] == y["uid"]
    s, t = [_key(_body(v["raw"], num)) for v in (x, y)]
    if not s or not t:
        return
    if (
        same
        and s == t
        and (
            len(s) >= 25
            or len(s) >= 7
            and any("verified_note_edges" in (v.get("confidence") or {}).get("source", "") for v in (x, y))
        )
    ):
        if native.count(s) > 1:
            return
        if native.count(s) == 1 or _key((blocks.get(x["uid"]) or {}).get("main_text")).count(s) == 1:
            return (i if _TAG.search(x["raw"]) or not _TAG.search(y["raw"]) else j), "same_location"
    if same and len(s) == len(t) and len(s) >= 24 and sum(x != y for x, y in zip(s, t)) <= 2:
        if [native.count(s), native.count(t)] in ([1, 0], [0, 1]):
            return (i if native.count(s) else j), "unique_native"
    if len(s) > len(t):
        (i, x), (j, y), s, t = (j, y), (i, x), t, s
    if t.startswith(s) and len(s) >= 8 and _shorter(a, p, num, x, y, notes):
        if same and native.count(s) == 1 or native.count(str(num) + s) == 1:
            return i, "joined_tail"
        if same and min(len(s), len(t)) >= 14:
            block = blocks.get(x["uid"]) or {}
            if _key(block.get("main_text")).endswith(s) and re.search(r"\$\s*\^\{|<sup>", y["raw"]):
                return i, "separate_ocr"
    if (
        same
        and len(s) > 35
        and native.count(s) + native.count(t) == 1
        and SequenceMatcher(None, s, t, autojunk=False).ratio() > 0.84
    ):
        if abs(len(s) - len(t)) <= 4:
            return (i if native.count(s) else j), "unique_native"


def _bis(a, p, num, values, notes, lang):
    """A printed bis/ter is a distinct label; check its own body call and separate block."""
    if lang != "fr" or len(values) != 2 or any(len(x.get("box") or []) != 4 for _, x in values):
        return
    (i, x), (j, y) = sorted(values, key=lambda v: len(v[1]["raw"]))
    if x["uid"] != y["uid"] or i != j + 1:
        return
    hit = re.fullmatch(re.escape(x["raw"]) + rf"\s+({num}(?:bis|ter))\s+(.{{16,}})", y["raw"])
    if not hit or any(n.get("num") == hit[1] for n in notes):
        return
    rows = a.rows(p)
    indices = [
        k for k, l in enumerate(rows) if re.fullmatch(re.escape(hit[1]) + r"\s+" + re.escape(hit[2]), l.text)
    ]
    if len(indices) != 1 or not indices[0]:
        return
    at = indices[0]
    lines = rows[at - 1 : at + 1]
    if not _key(lines[0].text) == str(num) + _key(x["raw"]) or abs(lines[0].x - lines[1].x) > 3:
        return
    if not any(re.search(rf"\w{hit[1]}\b", l.text) for l in rows[: at - 1]):
        return
    matches = [
        b
        for b in a.ocr(p).get("unified", [])
        if b.get("uid") and b["uid"] != x["uid"] and _key(b.get("main_text")) == _key(hit[1] + hit[2])
    ]
    if len(matches) != 1:
        return
    base = {**x, "uid": matches[0]["uid"]}
    return j, x, i, _rebuild(a, base, hit[2], lang, box=matches[0]["box"], num=hit[1])


_TAG = re.compile(r"<sup>|\$\s*\^\{")


def apply(a, m, lang):
    if lang not in ("pt", "fr") or getattr(a, "incomplete_source", False) or "note_edges" in a.evidence:
        return
    notes = m.get("footnote_refs") or []
    refs = m.get("references") or []
    spans = m.get("citation_spans") or []
    if not notes or any(s.get("linked_notes") for s in spans):
        return
    if any(_manual(x) or x.get("source_review") for x in notes):
        return
    groups = defaultdict(list)
    cache = {}
    for i, n in enumerate(notes):
        if n.get("page") and n.get("num") and n.get("uid") and n.get("raw") and n.get("box"):
            groups[n["page"], n["uid"]].append((i, n))
    edits = {}
    deleted = set()
    proof = []
    for (p, uid), items in groups.items():
        if not (len(items) > 1 or p < a.count and len(items[0][1]["raw"]) >= 50):
            continue
        native, blocks = _check(a, items[0][1], cache)
        block = blocks.get(uid)
        if result := _scales(a, p, block, items, lang):
            action, raw = result
            i, n = items[0]
            if any(r.get("uid") == uid for r in refs):
                continue
            edits[i] = _rebuild(a, n, raw, lang)
            deleted.update(j for j, _ in items[1:])
            proof.append(dict(action=action, page=p, uid=uid, index=i))
            continue
        if not (result := _body_members(a, p, block)):
            continue
        heads, previous = result
        continuation = _key(" ".join(v["main_text"] for v in heads))
        for i, n in items:
            found = _boundary(a, p, n, heads, previous)
            if not found:
                continue
            cut, box, where = found
            edits[i] = _rebuild(a, n, cut, lang, box=box)
            proof.append(dict(action="cut", page=p, uid=uid, index=i, **where))
            if n["num"] == "*" and re.search(
                r"(?:<sup>\d{1,2}</sup>|\$\s*\^\{\d{1,2}\}\s*\$)\s*C\b", heads[0]["main_text"]
            ):
                for j, other in items:
                    if (
                        j != i
                        and _integer(other)
                        and re.match(r"^C(?:[., ]|$)", other["raw"])
                        and (str(_integer(other)) + _key(other["raw"])) in continuation
                    ):
                        deleted.add(j)
    jobs = defaultdict(list)
    for i, orig in enumerate(notes):
        if i in deleted or not _integer(orig) or not orig.get("uid") or not orig.get("page"):
            continue
        n = edits.get(i, orig)
        jobs[n["page"], _integer(n)].append((i, n))
    revised = [edits.get(i, n) for i, n in enumerate(notes) if i not in deleted]
    for (p, num), pair in jobs.items():
        if result := _bis(a, p, num, pair, notes, lang):
            j, x, i, y = result
            edits[j], edits[i] = x, y
            proof.append(
                dict(action="separate_bis", page=p, index=j, number=num, new_label=y["num"], uid=y["uid"])
            )
            continue
        if not (match := _same_number(a, pair, revised, cache)):
            continue
        keep, rule = match
        drop = next(i for i, n in pair if i != keep)
        deleted.add(drop)
        proof.append(dict(action=rule, page=p, index=drop, kept=keep, number=num))
    if not proof:
        return
    current = [edits.get(i, r) for i, r in enumerate(notes) if i not in deleted]
    if not current:
        return
    updated = {}
    for j, r in enumerate(refs):
        if r.get("style") != "footnote" or _manual(r):
            continue
        ids = [
            i
            for i, n in enumerate(notes)
            if i in deleted | edits.keys()
            and r["page"] == n.get("page")
            and r.get("uid") == n.get("uid")
            and str(r.get("num")) == str(n.get("num"))
        ]
        if not ids:
            continue
        hits = [
            x
            for x in current
            if x.get("page") == r["page"]
            and x.get("uid") == r.get("uid")
            and str(x.get("num")) == str(r.get("num"))
        ]
        if len(hits) != 1:
            continue
        if _key(hits[0]["raw"]) == _key(r["raw"]):
            continue
        if not any(_key(notes[ix]["raw"]) == _key(r["raw"]) for ix in ids):
            continue
        fixed = _rebuild(a, hits[0], hits[0]["raw"], lang)
        updated[j] = {**fixed, "style": "footnote", "num": r["num"]}
    rule = lang + "_verified_note_edges"
    a.evidence["note_edges"] = dict(
        rule=rule,
        changes=proof,
        before={str(i): notes[i] for i in sorted(edits.keys() | deleted)},
        prior_refs={str(j): refs[j] for j in updated},
        removed=sorted(deleted),
    )
    a.changes["footnote_refs"] = rule
    m["footnote_refs"] = current
    if updated:
        a.changes["references"] = rule
        m["references"] = [updated.get(j, r) for j, r in enumerate(refs)]
