"""Verify article/list boundaries and hanging indents in the Russian Foresight layout."""

from __future__ import annotations
from collections import defaultdict, Counter
from difflib import SequenceMatcher
from copy import deepcopy
import re
from layoutx.ru import bibliography, reference_overlap, header_works
from layoutx.ru.note_rows import _key

_RULE = "foresight_sections"
_YEAR = re.compile(r"\(((?:1[5-9]|20)\d\d[а-яa-z]?)\)")
_NOTE = "citations_or_footnotes"
_LOOKALIKE = str.maketrans("авекморстух", "abekmopctyx")
_FOOTER = re.compile(
    r"(?i)(?:20\d{2}\s*[|]\s*[TТ]\.\s*\d+\s*№\s*\d+\s*[|]\s*\**ФОРСАЙТ\**\s*[|]\s*\d+|\d{1,3}\s*\|\s*\**ФОРСАЙТ\**\s*\|\s*[ТT]\.\s*\d+\s*№\s*\d+\s*\|\s*20\d\d|\s+ФОРСАЙТ\s+[ТT]\.\s+\d+\s*№\s*\d+\s*$)"
)
_NOYEAR = re.compile(r"\((?:n\.d\.|forthcoming)\)", re.I)
_DAMAGED = re.compile(r"\((?:19|20)\d\)\s+[A-Z]")


def _shape(s):
    return _key(s).translate(_LOOKALIKE)


def _scan(a):
    headings = [l for p in range(1, a.count + 1) for l in a.rows(p) if l.text.lower() == "библиография"]
    if len(headings) != 1:
        return
    h = headings[0]
    image = a.ocr(h.page)
    if not image.get("h"):
        return
    y = h.y * image["h"] / a.pages[h.page - 1]["h"]
    printed = [
        b
        for b in image.get("unified", [])
        if b.get("uid")
        and _key(b.get("main_text")) == "библиография"
        and b.get("box")
        and abs(b["box"][1] - y) < 24
    ]
    if len(printed) != 1:
        return
    rows = []
    for p in range(h.page, a.count + 1):
        page = a.pages[p - 1]
        if not 569 <= page["w"] <= 595 or not 800 <= page["h"] <= 845:
            return
        end = min(
            [778]
            + [
                l.y - 2
                for l in a.rows(p)
                if l.y > 40
                and re.match(r"Приложение\s+[А-ЯA-Z0-9]+\.", l.text)
                and (p != h.page or l.y > h.bottom)
            ]
        )
        lines = sorted(
            (
                r
                for r in a.rows(p)
                if (h.bottom - 2 if h.page == p else 37) < r.y < end and 7.8 < r.size < 9.8
            ),
            key=lambda l: (round(l.y * 2), l.x),
        )
        if not lines:
            continue
        edge = min(l.x for l in lines)
        if edge < 29 or edge > 98:
            return
        for l in lines:
            if l.x < edge + 2.8:
                rows.append([l])
            elif not rows:
                return
            else:
                rows[-1].append(l)
        if end < 778:
            break
    if len(rows) < 3:
        return
    return h, rows


def _outside(a, h, item):
    p = item["page"]
    if p > h.page or not item.get("uid") or (item.get("confidence") or {}).get("source") != "layoutx_region":
        return
    b = reference_overlap._source(a, p, item["uid"])
    if not b or b.get("type") != "Text" or not b.get("box"):
        return
    if b.get("cross_page", {}).get("joined"):
        return
    page = a.pages[p - 1]
    img = a.ocr(p)
    x, y, r, bot = b["box"]
    if r - x > img["w"] * 0.52 or (p == h.page and bot * page["h"] / img["h"] > h.y + 3):
        return
    q = item["raw"]
    k = _key(q)
    if (
        len(k) < 33
        or not re.match(r"^(?:[1-9]\.\s+)?[А-ЯЁа-яё][а-яё ]", q)
        or re.match(r"^.{1,32}\s+\((?:19|20)\d{2}\)", q)
    ):
        return
    vals = [_key(s) for s in reference_overlap._labels(b)]
    if not any(k[:28] in v for v in vals):
        return
    lines = [
        l
        for l in a.rows(p)
        if (p < h.page or l.bottom <= h.y + 3)
        and x - 34 <= l.x * img["w"] / page["w"] < r + 15
        and y - 32 <= l.y * img["h"] / page["h"] < bot + 18
    ]
    native = _key(" ".join(l.text for l in sorted(lines, key=lambda t: (round(t.y), t.x))))
    if k[:25] not in native:
        alternatives = [z for z in a.rows(p) if (p < h.page or z.bottom < h.y) and k[:25] in _key(z.text)]
        if len(alternatives) != 1 or not any(k in s for s in vals):
            return
        native = _key(alternatives[0].text)
    if not any(k[-22:] in v for v in [native, *vals]):
        return
    return dict(page=p, uid=item["uid"], box=b["box"], quote=q[:105], position="before_heading")


def _support(a, parts, text, cache):
    p = parts[0].page
    if parts[-1].page != p:
        return
    if p not in cache:
        cache[p] = header_works._member_index(a, p)
    matches = header_works._recognised(cache[p], text)
    if len(matches) >= 2:
        return dict(
            page=p, channels=sorted(matches), uid=Counter(x[0] for x in matches.values()).most_common(1)[0][0]
        )
    # An OCR engine may split a title or put the DOI in a separate block.
    k = _shape(text)
    if len(k) < 56:
        return
    units = defaultdict(list)
    for b in a.ocr(p).get("unified", []):
        if b.get("uid"):
            for item in b.get("readings") or []:
                v = _shape(item.get("text"))
                if item.get("ch") and k[:28] in v and k[-25:] in v:
                    units[b["uid"]].append(item["ch"])
    ids = [(uid, sorted(set(s))) for uid, s in units.items() if len(set(s)) >= 2]
    if len(ids) == 1:
        return dict(page=p, channels=ids[0][1], uid=ids[0][0])


def _same(left, right):
    left = left.translate(_LOOKALIKE)
    right = right.translate(_LOOKALIKE)
    if left == right:
        return True
    if min(len(left), len(right)) < 36 or abs(len(left) - len(right)) > max(3, len(right) * 0.035):
        return False
    if left[:14] != right[:14] and left[-18:] != right[-18:]:
        return False
    return SequenceMatcher(None, left, right, autojunk=False).ratio() >= 0.965


def _map(a, m, head, rows):
    refs = m["references"]
    raw = [bibliography._join(part) for part in rows]
    keys = [_key(t) for t in raw]
    index = defaultdict(set)
    for j, k in enumerate(keys):
        index[k[:18].translate(_LOOKALIKE)].add(j)
        index[k[-18:].translate(_LOOKALIKE)].add(j)
    mapping = {}
    outside = {}
    unresolved = []
    for i, r in enumerate(refs):
        if proof := _outside(a, head, r):
            outside[i] = proof
            mapping[i] = []
            continue
        text = _key(_FOOTER.sub("", r["raw"]))
        supports = index[text[:18].translate(_LOOKALIKE)] | index[text[-18:].translate(_LOOKALIKE)]
        found = []
        for j in sorted(supports):
            if abs(r["page"] - rows[j][0].page) > 1:
                continue
            group = ""
            for end in range(j, min(len(raw), j + 6)):
                group += keys[end]
                if _same(text, group):
                    found.append(list(range(j, end + 1)))
                elif end == j and text.startswith(group) and len(text) > len(group) + 29:
                    tail = text[len(group) :]
                    if group.endswith(tail):
                        found.append([j])
                    elif j + 1 < len(keys) and tail.count(keys[j + 1][:17]) == 2 and keys[j + 1] in tail:
                        extra = tail.split(keys[j + 1], 1)
                        if (
                            len(extra) == 2
                            and len(extra[0]) >= 42
                            and len(extra[1]) < 24
                            and _same(extra[0], keys[j + 1][: len(extra[0])])
                        ):
                            found.append([j, j + 1])
                elif end > j and text.startswith(group) and len(text) > len(group) + 55:
                    tail = text[len(group) :]
                    prior = _key(" ".join(line.text for line in a.rows(head.page) if line.bottom < head.y))
                    if (
                        tail[:35] in prior
                        and tail[-30:] in prior
                        and sum("а" <= v <= "я" for v in tail) > len(tail) * 0.55
                    ):
                        found.append(list(range(j, end + 1)))
                if len(group) > len(text) + 10:
                    break
        if len(found) != 1:
            unresolved.append(i)
        else:
            mapping[i] = found[0]
    return raw, keys, mapping, outside, unresolved


def _new(a, rows, text, proof):
    year = _YEAR.search(text)
    if not (year or _NOYEAR.search(text) or _DAMAGED.search(text)) or len(text) < 39 or not proof.get("uid"):
        return
    item = bibliography._entry(a, None, rows, text)
    item.update(uid=proof["uid"], confidence=dict(level="high", source="ru_printed_hanging_work"))
    if year:
        item["year"] = year[1][:4]
        item["year_evidence"] = dict(page=proof["page"], printed=year[1], rule="ru_printed_hanging_work")
    else:
        item["year"] = None
        if _DAMAGED.search(text):
            item["source_review"] = dict(reason="incomplete_year", printed=_DAMAGED.search(text)[0][:5])
    return item


def _ordered(a, refs, rows, raw, keys, mp, out, un):
    # A printed note may follow a short bibliography on the same page.
    # Leave it in the notes; never turn an unmatched paragraph into a new work.
    if un or len(refs) - len(out) < 3:
        return
    prior = defaultdict(list)
    for i, indices in mp.items():
        for j in indices:
            prior[j].append(i)
    headings = [
        j for j in range(len(raw)) if j in prior or not re.match(r"^\d{1,3}\s+(?:[А-ЯЁ]|См\.)", raw[j])
    ]
    if not headings:
        return
    final = []
    by_new = {}
    support = []
    cache = {}
    for j in headings:
        owners = prior[j]
        simple = [i for i in owners if len(mp[i]) == 1]
        if len(owners) > 2 or len(set(owners)) != len(owners):
            return
        if not owners:
            if not (_YEAR.search(raw[j]) or "(forthcoming)" in raw[j]) or not re.match(r"^[^\W\d_]", raw[j]):
                return
            if len(keys[j]) < 40 or any(keys[j] in _key(v["raw"]) for v in refs):
                return
        clean = False
        if len(owners) == 1 and simple:
            old = refs[simple[0]]["raw"]
            clean = bool(_FOOTER.search(old)) or len(_key(old)) > len(keys[j]) + 30
        if len(owners) == 1 and simple and not clean:
            row = refs[simple[0]]
        else:
            proof = _support(a, rows[j], raw[j], cache)
            if not proof:
                return
            if len(simple) > 1:
                return
            if simple and not clean:
                row = refs[simple[0]]
            else:
                row = _new(a, rows[j], raw[j], proof)
                if not row:
                    return
            kind = (
                "boundary" if clean else "duplicate" if len(owners) > 1 else "split" if owners else "restored"
            )
            support.append(dict(proof, index=len(final), prior=owners, quote=raw[j][:123], action=kind))
        by_new[j] = len(final)
        final.append(row)
    links = [[by_new[j] for j in mp[i]] for i in range(len(refs))]
    return final, links, support


def _recognise(span, raw):
    match = _YEAR.search(raw)
    if not match:
        return False
    head = raw[: match.start()].strip()
    name = re.match(r"(?:von\s+|van\s+(?:de[rn]?\s+)?|de\s+|den\s+)?[\wÀ-žА-я’'-]{2,}", head, re.I)
    if not name:
        return False
    for segment in (span.get("citation_text") or "").split(";"):
        if not re.search(r"(?<!\d)" + re.escape(match[1]) + r"(?![a-zа-я\d])", segment, re.I):
            continue
        author = _key(
            re.split(r",|\bet al\b|\d", re.sub(r"^\(?подробнее см\.:\s*", "", segment, flags=re.I))[0]
        )
        if author == _key(name[0]) and len(author) >= 3:
            return True
        # The citation spells out two given names while the bibliography uses initials.
        pair = re.fullmatch(
            r"\(?([A-Z])[\w'-]+ ([A-Z][\w'-]+), ([A-Z])[\w'-]+ (?:([A-Z])[\w'-]+ )?([A-Z][\w'-]+), \d{4}\)?",
            segment.strip(),
        )
        if pair and _key(head) == _key(pair[2] + pair[1] + pair[5] + pair[3] + (pair[4] or "")):
            return True
    return False


def _remap(a, spans, refs, links, out, support):
    changes = {}
    unresolved = []
    recovered = []
    corrected = deepcopy(spans)
    added = {q["index"] for q in support if q["action"] == "restored" or q["action"] == "split"}
    for i, span in enumerate(corrected):
        old = span.get("linked_refs") or []
        updated = []
        relink = False
        for t in old:
            source = t["index"]
            targets = links[source]
            if len(targets) == 1:
                indices = targets
            elif targets:
                indices = [j for j in targets if _recognise(span, refs[j]["raw"])]
                if not indices:
                    possible = [j for j, item in enumerate(refs) if _recognise(span, item["raw"])]
                    if len(possible) == 1 and ";" not in span.get("citation_text", ""):
                        indices = possible
                    else:
                        unresolved.append(
                            dict(
                                index=i,
                                page=span["page"],
                                quote=span.get("citation_text", ""),
                                old=source,
                                prior_targets=targets,
                            )
                        )
                relink = True
            elif source in out:
                indices = [j for j, item in enumerate(refs) if _recognise(span, item["raw"])]
                if len(indices) != 1:
                    indices = []
                    unresolved.append(
                        dict(index=i, page=span["page"], quote=span.get("citation_text", ""), old=source)
                    )
                relink = True
            else:
                return
            for index in indices:
                hit = {**t, **reference_overlap._target(refs[index], index)}
                if hit not in updated:
                    updated.append(hit)
        if span.get("citation_text") and added and not span.get("linked_notes") and (not old or relink):
            for part in span["citation_text"].split(";"):
                candidate = dict(citation_text=part)
                if any(_recognise(candidate, refs[j]["raw"]) for j in added):
                    found = [j for j, item in enumerate(refs) if _recognise(candidate, item["raw"])]
                    if (
                        len(found) == 1
                        and found[0] in added
                        and not any(t["index"] == found[0] for t in updated)
                    ):
                        updated.append(reference_overlap._target(refs[found[0]], found[0]))
                        relink = True
        if updated != old or relink:
            changes[str(i)] = spans[i]
            span["linked_refs"] = updated
        if relink and (
            len(updated) != len(old)
            or any(
                link["index"] in out or links[link["index"]][0] != target["index"]
                for link, target in zip(old, updated)
            )
        ):
            span["n_candidates"] = len(updated)
            span["confidence"] = "partial" if updated else "unlinked"
            if updated:
                recovered.append(dict(index=i, targets=[v["index"] for v in updated]))
    return corrected, changes, unresolved, recovered


def apply(a, m, language):
    if (
        language != "ru"
        or getattr(a, "profile", None) != "foresight"
        or getattr(a, "incomplete_source", False)
        or _RULE in a.evidence
    ):
        return
    refs = m.get("references") or []
    spans = m.get("citation_spans") or []
    if len(refs) < 3 or any(
        not x.get("raw") or not x.get("page") or x.get("style") == "footnote" for x in refs
    ):
        return
    if not reference_overlap._valid(spans, refs) or any(s.get("linked_notes") for s in spans):
        return
    if any(reference_overlap._manual(v) or v.get("source_review") for v in [*refs, *spans]):
        return
    info = _scan(a)
    if not info:
        return
    head, rows = info
    raw, keys, mapping, outside, unresolved = _map(a, m, head, rows)
    ordered = _ordered(a, refs, rows, raw, keys, mapping, outside, unresolved)
    if ordered and ordered[0] == refs:
        return
    if ordered:
        result = _remap(a, spans, ordered[0], ordered[1], outside, ordered[2])
        if not result:
            ordered = None
    if ordered:
        final, links, support = ordered
    elif outside:
        final = []
        links = []
        support = []
        for j, r in enumerate(refs):
            if j in outside:
                links.append([])
            else:
                links.append([len(final)])
                final.append(r)
        result = _remap(a, spans, final, links, outside, support)
    else:
        return
    if not final or final == refs or not result:
        return
    after, changes, conflicts, recovered = result
    if not reference_overlap._valid(after, final):
        return
    rule = "ru_verified_hanging_works"
    a.evidence[_RULE] = dict(
        rule=rule,
        old_count=len(refs),
        new_count=len(final),
        heading=dict(a.location(head), quote=head.text),
        excluded=[dict(q, index=i) for i, q in outside.items()],
        printed_order=bool(ordered),
        changes=support,
        old_to_new=links,
        archived={str(i): v for i, v in enumerate(refs) if len(links[i]) != 1 or v != final[links[i][0]]},
        old_citations=changes,
        conflicts=conflicts,
        retargeted=recovered,
    )
    m["references"] = final
    a.changes["references"] = rule
    if spans != after:
        m["citation_spans"] = after
        a.changes["citation_spans"] = rule
    incomplete = [r for r in final if (r.get("source_review") or {}).get("reason") == "incomplete_year"]
    if incomplete:
        row = incomplete[0]
        warning = f"第 {row['page']} 页书目「{row['raw'][:36]}…」的年份原印为 {row['source_review']['printed']}，仅三位数，已保留原文并留空年份，需核对。"
        a.flags["references"] = " ".join(t for t in (a.flags.get("references"), warning) if t)
    if conflicts:
        pages = "、".join(str(x) for x in sorted({s["page"] for s in conflicts}))
        kind = "合并条目" if any("prior_targets" in c for c in conflicts) else "正文段落"
        text = f"第 {pages} 页「{conflicts[0]['quote']}」等 {len(conflicts)} 处原关联到{kind}。已撤销误连并保留原引文，书目区未见可唯一对应的出处，需核对。"
        old = a.flags.get(_NOTE) or ""
        if old and all(c["quote"] in old for c in conflicts) and "已保留原记录和关联" in old:
            a.evidence[_RULE]["previous_warning"] = old
            a.flags[_NOTE] = old.replace("已保留原记录和关联", "已撤销误连，旧关联已归档")
        else:
            a.flags[_NOTE] = " ".join(t for t in (old, text) if t)
