"""Reconcile duplicate renderings only when original printed starts are unique."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from difflib import SequenceMatcher
from itertools import combinations
import re

from . import header_works as native

_RULE = "reference_copies"
_FIELDS = ("linked_refs", "candidate_refs")
_FOOT = re.compile(r"(?i)^(?:note\s+\d|[0-9]+[.)]|\[\d+]|(?:fig|tableau)\.?\s+\d)")
_LEAD = re.compile(
    r"^[A-ZÀ-ÝА-ЯЁ][\w’' –.-]{1,48}(?:,\s*[A-ZÀ-ÝА-ЯЁ]|\s+[A-ZÀ-ÝА-ЯЁ]{1,3}\.?"
    r"|\s*\(\d{4})"
)
_END = re.compile(r"[.?!\d»)\]]$|https?://\S+$")


def _key(raw):
    return (
        native._key(re.sub(r"\\(?:underline|text|url|mathrm|href)\s*\{", "", raw or ""))
        .replace("œ", "oe")
        .replace("æ", "ae")
    )


def _near(x, y):
    """Require the same numbers; OCR may drop an alphabetic ligature."""
    if x == y:
        return True
    if min(len(x), len(y)) < 55 or abs(len(x) - len(y)) > 3:
        return False
    if re.findall(r"\d+", x) != re.findall(r"\d+", y):
        return False
    if x[:12] != y[:12] and x[-24:] != y[-24:]:
        return False
    matcher = SequenceMatcher(None, x, y, autojunk=False)
    if matcher.ratio() < 0.975:
        return False
    differences = [(x[a:b], y[c:d]) for op, a, b, c, d in matcher.get_opcodes() if op != "equal"]
    return len(differences) <= 3 and all(
        max(len(l), len(r)) <= 2 and (l + r).isalpha() for l, r in differences
    )


def _usable(row):
    return (
        row.get("style") == "authoryear"
        and row.get("num") is None
        and row.get("uid")
        and row.get("raw")
        and not _FOOT.match(row["raw"])
        and row.get("page_end", row["page"]) in (row["page"], None)
    )


class Page:
    """Keep the exact native row boundaries. A matching substring alone is insufficient."""

    def __init__(self, a, page):
        self.a, self.page = a, page
        self.rows = a.rows(page)
        self.starts = {}
        self.ends = {}
        self.offsets = []
        self.full = ""
        self.cache = {}
        self.readings = []
        for j, line in enumerate(self.rows):
            self.offsets.append(len(self.full))
            key = _key(line.text)
            if not key:
                continue
            self.starts[len(self.full)] = j
            self.full += key
            self.ends[len(self.full)] = j
        for block in a.ocr(page).get("unified", ()):
            uid = block.get("uid")
            if not uid:
                continue
            for engine, parts in (block.get("members") or {}).items():
                for part in parts:
                    value = _key(part.get("text"))
                    if value and part.get("cat") in ("Text", "Paragraph", "Reference"):
                        self.readings.append((uid, engine, value, block.get("type"), part.get("cat")))

    def match(self, key):
        if key not in self.cache:
            self.cache[key] = self._match(key)
        return self.cache[key]

    def _match(self, key):
        if len(key) < 37 or self.full.count(key) != 1:
            return
        offset = self.full.index(key)
        first, last = self.starts.get(offset), self.ends.get(offset + len(key))
        if first is None or last is None or last - first > 17:
            return
        lines = self.rows[first : last + 1]
        if any(line.bottom - line.y > max(34, 3 * line.size) for line in lines):
            return
        # Check for a second physical occurrence with merely spelling/ligature
        # differences, even when the OCR assigned both starts the same UID.
        for off, j in self.starts.items():
            if j == first:
                continue
            other = self.full[off : off + len(key) + 3]
            if key[:12] not in other[:16] and key[16:38] not in other[12:42]:
                continue
            if any(
                _near(key, other[: len(key) + n])
                for n in (-3, -2, -1, 0, 1, 2, 3)
                if off + len(key) + n in self.ends
            ):
                return
        loc = self.a.location(lines)
        return dict(
            first=first, last=last, lines=lines, key=key, loc=loc, text=native._text(lines), offset=offset
        )

    def source(self, segment):
        """Find independent OCR witnesses and their actual block ownership."""
        key = segment["key"]
        proof = defaultdict(dict)
        for uid, engine, value, kind, category in self.readings:
            if key in value:
                proof[uid][engine] = (uid, kind, category, value == key)
        return proof

    def evidence(self, segment):
        proof = self.source(segment)
        return dict(
            page=self.page,
            box=segment["loc"]["box"],
            quote=segment["text"],
            row_start=segment["first"],
            row_end=segment["last"],
            printed_count=1,
            ocr={uid: sorted(v) for uid, v in proof.items()},
        )


def _pairs(refs, keys):
    by_page = defaultdict(list)
    for i, r in enumerate(refs):
        if _usable(r) and len(keys[i]) >= 32:
            by_page[r["page"]].append(i)
    for p, indices in by_page.items():
        for i, j in combinations(indices, 2):
            if len(keys[i]) > len(keys[j]):
                i, j = j, i
            x, y = keys[i], keys[j]
            if not (x[:12] == y[:12] or x[-16:] == y[-16:]):
                continue
            if not (native._YEAR.search(refs[i]["raw"]) or native._YEAR.search(refs[j]["raw"])):
                continue
            if _near(x, y):
                yield p, i, j, "spelling"
            elif len(y) - len(x) >= 22 and (y.startswith(x[:13]) or y.endswith(x[-17:])):
                yield p, i, j, "compound"


def _source_rank(page, segment, entry):
    proof = page.source(segment)
    voices = proof.get(entry["uid"], {})
    score = sum(int(v[3]) for v in voices.values())
    y = (entry.get("box") or [0, 0])[1]
    return len(voices), score, -abs(y - segment["loc"]["box"][1])


def _group(rule, old, slots, routes, records):
    return dict(rule=rule, old=sorted(old), slots=slots, routes=routes, proof=records)


def _plain(page, refs, keys, i, j):
    x, y = keys[i], keys[j]
    first, second = page.match(x), page.match(y)
    if (first is None) == (second is None) and x != y:
        return
    segment = first or second
    if segment is None:
        return
    if x == y:
        keep = max((i, j), key=lambda n: _source_rank(page, segment, refs[n]))
    else:
        keep = i if first else j
    drop = j if keep == i else i
    if x != y and keys[drop] in page.full:
        return
    if not native._YEAR.search(segment["text"]):
        return
    proof = page.source(segment)
    if not proof.get(refs[keep]["uid"]):
        return
    seen = {
        engine
        for uid, engine, text, *_ in page.readings
        if uid in (refs[i]["uid"], refs[j]["uid"]) and (x in text or y in text)
    }
    if len(seen) < 2:
        return
    return _group(
        "one_printed_work", (i, j), {keep: refs[keep]}, {drop: [keep], keep: [keep]}, [page.evidence(segment)]
    )


def _full_work(page, segment):
    if not segment:
        return False
    raw = segment["text"]
    return (
        len(segment["key"]) >= 42
        and _LEAD.match(raw)
        and native._YEAR.search(native._CUT.split(raw, 1)[0])
        and (_END.search(raw) or re.search(r"https?://\S+[-/]\s+\S+$", raw))
        and not _FOOT.match(raw)
        and not re.search(r"(?i)@|copyright|ISSN|soumis le|aceito em|принята к публикации", raw)
    )


def _new_entry(page, language, segment, independent=False):
    options = page.source(segment)
    keys = [
        uid for uid, v in options.items() if len(v) >= 2 and (independent or any(p[3] for p in v.values()))
    ]
    if len(keys) != 1:
        return
    data = dict(rows=segment["lines"], text=segment["text"], proof=options[keys[0]])
    result = native._parse(page.a, language, data)
    result["confidence"]["source"] = language + "_" + _RULE
    if result.get("authors") and result.get("year") and result.get("title"):
        return result


def _covered(refs, keys, indices, segment):
    exact = [k for k in indices if keys[k] == segment["key"]]
    near = [k for k in indices if keys[k] != segment["key"] and _near(keys[k], segment["key"])]
    return exact + near


def _marked_fields(entry, source, segment):
    """Only use a marked title immediately following the printed publication year."""
    year = entry.get("year")
    if not year:
        return entry
    pattern = r"\b" + re.escape(str(year)) + r"\b[.,: ]{1,5}\*{1,2}([^*]{9,330})\*{1,2}"
    marked = [m[1] for m in re.finditer(pattern, source) if _key(m[1]) in segment["key"]]
    if len(marked) != 1:
        return entry
    raw = segment["text"]
    head = raw.split(str(year), 1)[0].rstrip(" ,(")
    if not head or _key(marked[0]) in _key(head):
        return entry
    result = dict(entry, title=marked[0].strip())
    if re.fullmatch(r"(?:[A-ZÀ-Ý][\w’'-]+ [A-ZÀ-Ý]\.,\s*)+[A-ZÀ-Ý][\w’'-]+ [A-ZÀ-Ý]\.", head):
        result.update(authors_raw=head, authors=head.split(", "))
    return result


def _compound(page, language, refs, keys, i, j, indices):
    """A complete printed pair may also occur in the output as one combined block."""
    full = page.match(keys[j])
    if not full or full["first"] == full["last"]:
        return
    plans = []
    for cut in range(full["first"] + 1, full["last"] + 1):
        relative = page.offsets[cut] - full["offset"]
        left, right = keys[j][:relative], keys[j][relative:]
        if not (_near(left, keys[i]) or _near(right, keys[i])):
            continue
        A, B = page.match(left), page.match(right)
        if not (_full_work(page, A) and _full_work(page, B)):
            continue
        if A["last"] + 1 != B["first"]:
            continue
        if abs(A["lines"][0].x - B["lines"][0].x) > 28 or abs(A["lines"][0].size - B["lines"][0].size) > 2:
            continue
        leaders = [_covered(refs, keys, indices, s) for s in (A, B)]
        if any(len(found) > 1 for found in leaders) or not any(i in found for found in leaders):
            continue
        if any(not page.source(s) for s in (A, B)):
            continue
        old = {j, *[found[0] for found in leaders if found]}
        slots, route, items = {}, {}, []
        for segment, found in zip((A, B), leaders):
            if found:
                old_index = found[0]
                entry = refs[old_index]
                # A damaged OCR copy is not enough to reconstruct a new work.
                # The canonical spelling must occur in an independent reading.
                if keys[old_index] != segment["key"]:
                    item = _new_entry(page, language, segment, independent=True)
                    if not item:
                        break
                    entry = item
                elif not page.source(segment).get(entry["uid"]):
                    break
                else:
                    front = native._CUT.split(segment["text"], 1)[0]
                    years = set(native._YEAR.findall(front))
                    if (
                        len(years) == 1
                        and entry.get("year")
                        and str(entry["year"]) not in years
                        and str(entry["year"]) in segment["text"][len(front) :]
                    ):
                        entry = dict(entry, year=next(iter(years)))
                        entry = _marked_fields(entry, refs[j]["raw"], segment)
            else:
                old_index = None
                entry = _new_entry(page, language, segment)
                if not entry:
                    break
                entry = _marked_fields(entry, refs[j]["raw"], segment)
            items.append((old_index, entry))
        if len(items) != 2:
            continue
        keep = sorted(old - {j}) if len(old) == 3 else sorted(old)
        for slot, (old_index, entry) in zip(keep, items):
            slots[slot] = entry
            if old_index is not None:
                route[old_index] = [slot]
        route[j] = keep
        plans.append(_group("combined_and_separate", old, slots, route, [page.evidence(A), page.evidence(B)]))
    return plans[0] if len(plans) == 1 else None


def _running_title(page, refs, keys, i, j):
    """Exclude a detached vertical heading appended to a complete DOI."""
    if refs[i]["uid"] != refs[j]["uid"] or not keys[j].startswith(keys[i]):
        return
    suffix = keys[j][len(keys[i]) :]
    if not 23 <= len(suffix) <= 90 or any(c.isdigit() for c in suffix):
        return
    short = page.match(keys[i])
    if not short or not re.search(r"https?://(?:dx\.)?doi\.org/\S+$", refs[i]["raw"]):
        return
    matches = []
    for n, line in enumerate(page.rows):
        text = _key(line.text)
        if (
            n < short["first"]
            and line.text.isupper()
            and line.bottom - line.y > 4 * line.size
            and text[:18] == suffix[:18]
            and SequenceMatcher(None, text, suffix).ratio() > 0.94
        ):
            matches.append(line)
    if len(matches) != 1 or len(page.source(short).get(refs[i]["uid"], {})) < 2:
        return
    marker = matches[0]
    proof = page.evidence(short)
    proof["edge_label"] = dict(page.a.location(marker), quote=marker.text)
    return _group("detached_running_title", (i, j), {i: refs[i]}, {i: [i], j: [i]}, [proof])


def _plans(a, refs, language):
    keys = [_key(v["raw"]) for v in refs]
    pages = {}
    by_page = defaultdict(list)
    for n, v in enumerate(refs):
        if _usable(v):
            by_page[v["page"]].append(n)
    used = set()
    pairs = list(_pairs(refs, keys))
    for p, i, j, kind in sorted(pairs, key=lambda x: x[3]):
        if i in used or j in used:
            continue
        if p not in pages:
            pages[p] = Page(a, p)
        page = pages[p]
        if kind == "spelling":
            group = _plain(page, refs, keys, i, j)
        else:
            group = _running_title(page, refs, keys, i, j) or _compound(
                page, language, refs, keys, i, j, by_page[p]
            )
        if group and used.isdisjoint(group["old"]):
            used.update(group["old"])
            yield group


def _tokens(text):
    return [
        _key(v)
        for v in re.findall(r"[^\W\d_]{3,}", text or "")
        if v.casefold() not in ("and", "eds", "org", "dans")
    ]


def _choose(span, group, slots):
    """Disambiguate coauthors explicitly. A shared first author never breaks a tie."""
    label = span.get("citation_text") or ""
    years = set(native._YEAR.findall(label))
    if not years and span.get("year"):
        years.add(str(span["year"]))
    words = _tokens(label)
    if not words or len(years) != 1:
        return None
    scores = {}
    for k in slots:
        entry = group["slots"][k]
        year = str(entry.get("year") or "")
        if not year or year not in years:
            continue
        head = entry["raw"].split(year, 1)[0][:145]
        names = _tokens(head)
        if not names or words[0] != names[0]:
            continue
        scores[k] = len(set(words) & set(names))
    if not scores:
        return None
    best = [k for k, v in scores.items() if v == max(scores.values())]
    return best[0] if len(best) == 1 else None


def _bind(a, spans, group):
    group["citation_targets"] = {}
    unresolved = []
    conflict = []
    for n, span in enumerate(spans):
        for field in _FIELDS:
            for old in span.get(field) or ():
                i = old["index"]
                slots = group["routes"].get(i)
                if not slots or len(slots) < 2:
                    continue
                target = _choose(span, group, slots)
                if target is not None:
                    group["citation_targets"][n, i] = target
                    continue
                unresolved.append(n)
                years = set(native._YEAR.findall(span.get("citation_text") or ""))
                printed = {str(group["slots"][t].get("year") or "") for t in slots}
                if (
                    len(years) == 1
                    and len(printed) == 1
                    and "" not in printed
                    and years.isdisjoint(printed)
                    and field == "linked_refs"
                ):
                    label = span.get("citation_text") or ""
                    page = span.get("page")
                    if (
                        isinstance(page, int)
                        and 1 <= page <= a.count
                        and _key(label) in _key(" ".join(l.text for l in a.rows(page)))
                    ):
                        conflict.append(
                            dict(
                                span=n,
                                old_index=i,
                                page=page,
                                uid=span.get("uid"),
                                quote=label,
                                printed_year=next(iter(printed)),
                            )
                        )
    return not unresolved, conflict


def _position(group, refs, positions):
    """Prefer the instance near its printed neighbors over an OCR copy appended elsewhere."""
    page = group["proof"][0]["page"]
    lo, hi = group["proof"][0]["row_start"], group["proof"][-1]["row_end"]
    before = [
        i
        for i in range(len(refs))
        if i not in group["old"]
        and (refs[i]["page"] < page or refs[i]["page"] == page and positions.get(i, lo) < lo)
    ]
    after = [
        i
        for i in range(len(refs))
        if i not in group["old"]
        and (refs[i]["page"] > page or refs[i]["page"] == page and positions.get(i, hi) > hi)
    ]

    def cost(slot):
        neighbors = [i for i in before if refs[i]["page"] == page] + [
            i for i in after if refs[i]["page"] == page
        ]
        adjacent = sum(
            1
            for i in neighbors
            if abs(i - slot) == 1
            and ((i < slot and 0 < lo - positions[i] <= 8) or (i > slot and 0 < positions[i] - hi <= 8))
        )
        return (
            -adjacent,
            sum(i > slot for i in before) + sum(i < slot for i in after),
            slot not in group["slots"],
            slot,
        )

    return min(group["old"], key=cost)


_LABEL = re.compile(r"\b([A-ZÀ-Ý][a-zà-ÿ]{4,})\s+et al\.?,?\s*(\d{4})\b")


def _printed_target(a, span, records):
    """Recheck a mismatched year only if the printed label and work are unique."""
    page = span.get("page")
    match = _LABEL.fullmatch((span.get("citation_text") or "").strip(" ()"))
    if (
        not match
        or span.get("confidence") != "partial"
        or type(page) is not int
        or not 1 <= page <= a.count
        or match[2] != str(span.get("year"))
    ):
        return
    candidates = []
    for line in a.rows(page):
        for hit in _LABEL.finditer(line.text):
            if hit[2] != match[2]:
                continue
            if match[1] == hit[1] or match[1] == re.sub(r"([a-z])\1", r"\1", hit[1], count=1):
                candidates.append((line, hit))
    if len(candidates) != 1:
        return
    line, hit = candidates[0]
    works = [
        (i, t)
        for i, t in enumerate(records)
        if _usable(t) and str(t.get("year")) == hit[2] and t["raw"].split(" ", 1)[0].strip(",") == hit[1]
    ]
    if len(works) != 1:
        return
    index, work = works[0]
    source = Page(a, work["page"])
    original = source.match(_key(work["raw"]))
    if not original or work["uid"] not in source.source(original):
        return
    return index, dict(citation=dict(a.location(line), quote=hit[0]), work=source.evidence(original))


def _update(spans, index, redirect, final):
    result = deepcopy(spans)
    for n, span in enumerate(result):
        removed = 0
        for key in _FIELDS:
            if not span.get(key):
                continue
            links = []
            origins = {}
            for item in span[key]:
                i = item["index"]
                to = redirect.get((n, i), index[i])
                if to is None:
                    return
                new = dict(item, index=to, uid=final[to].get("uid"), num=final[to].get("num"))
                if new not in links or origins.get(to) == i:
                    links.append(new)
                    origins[to] = i
            removed = max(removed, len(span[key]) - len(links))
            span[key] = links
        if removed and isinstance(span.get("n_candidates"), int):
            span["n_candidates"] = max(
                span["n_candidates"] - removed, *(len(span.get(k) or []) for k in _FIELDS)
            )
    return result


def apply(a, meta, language):
    """Keep unrelated fields, review notes, and all original link evidence."""
    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    if (
        language not in ("pt", "fr", "ru")
        or len(refs) < 2
        or _RULE in a.evidence
        or a.evidence.get("collection_entries")
        or getattr(a, "incomplete_source", None)
        or "references" in a.flags
        or "references" in a.absences
        or meta.get("manual")
        or meta.get("manual_note")
        or meta.get("protected")
        or native._PROTECTED.intersection(getattr(a, "protected", ()) or ())
    ):
        return
    if any(
        not isinstance(row, dict) or row.get("manual") or row.get("protected") or row.get("manual_note")
        for row in (*refs, *spans)
    ):
        return
    if any(not r.get("raw") or type(r.get("page")) is not int or not 1 <= r["page"] <= a.count for r in refs):
        return
    if not native._valid(spans, refs):
        return
    groups = []
    reviews = []
    before = {}
    for group in _plans(a, refs, language):
        ready, conflict = _bind(a, spans, group)
        if conflict:
            reviews.append(dict(original_indices=group["old"], printed=group["proof"], citations=conflict))
        if not ready and not conflict:
            continue
        before.update({str(i): deepcopy(refs[i]) for i in group["old"]})
        if ready:
            groups.append(group)
    if not groups and not reviews:
        return
    positions = {}
    pages = {g["proof"][0]["page"] for g in groups}
    for p in pages:
        page = Page(a, p)
        for i, r in enumerate(refs):
            if r["page"] != p:
                continue
            head = _key(r["raw"])[:50]
            if len(head) >= 21 and page.full.count(head) == 1:
                point = page.starts.get(page.full.index(head))
                if point is not None:
                    positions[i] = point
    scheduled = {_position(g, refs, positions): g for g in groups}
    used = {i for g in groups for i in g["old"]}
    final = []
    rank = {}
    for i, r in enumerate(refs):
        if i not in used:
            rank[i] = len(final)
            final.append(r)
        if i in scheduled:
            for slot, value in scheduled[i]["slots"].items():
                rank[slot] = len(final)
                final.append(value)
    index = [rank.get(i) for i in range(len(refs))]
    split = {}
    redirect = {}
    decisions = []
    for group in groups:
        for i, targets in group["routes"].items():
            if len(targets) == 1:
                index[i] = rank[targets[0]]
            else:
                index[i] = None
                split[str(i)] = [rank[v] for v in targets]
        redirect.update({k: rank[v] for k, v in group["citation_targets"].items()})
        decisions.append(
            dict(
                rule=group["rule"],
                old_indices=group["old"],
                new_indices=[rank[v] for v in group["slots"]],
                printed=group["proof"],
            )
        )
    moved = []
    singles = {i for group in groups if group["rule"] == "one_printed_work" for i in group["old"]}
    for n, span in enumerate(spans):
        targets = span.get("linked_refs") or []
        if len(targets) != 1 or targets[0]["index"] not in singles or span.get("candidate_refs"):
            continue
        old = targets[0]["index"]
        if (
            not span.get("year")
            or not final[index[old]].get("year")
            or str(span["year"]) == str(final[index[old]]["year"])
        ):
            continue
        found = _printed_target(a, span, final)
        if found:
            target, proof = found
            redirect[n, old] = target
            moved.append(dict(span=n, old_index=old, index=target, **proof))
    updated = _update(spans, index, redirect, final)
    if updated is None or not native._valid(updated, final):
        return
    source = language + "_" + _RULE
    a.evidence[_RULE] = dict(
        rule=source,
        old_count=len(refs),
        new_count=len(final),
        original_rows=before,
        old_to_new=index,
        split_targets=split,
        decisions=decisions,
        relocated=moved,
        unresolved=reviews,
        old_citations={str(n): deepcopy(s) for n, s in enumerate(spans) if updated[n] != s},
    )
    if refs != final:
        meta["references"] = final
        a.changes["references"] = source
    if spans != updated:
        meta["citation_spans"] = updated
        a.changes["citation_spans"] = source
    for group in reviews:
        citations = group["citations"]
        pages = "、".join(str(p) for p in sorted({c["page"] for c in citations}))
        item = citations[0]
        explanation = (
            f"正文第 {pages} 页「{item['quote']}」与第 {group['printed'][0]['page']} 页"
            f"书目所列年份 {item['printed_year']} 不一致。原文有两条独立书目，"
            "无法唯一确认引文对应项，已保留原记录和关联，需核对。"
        )
        old = a.flags.get("citations_or_footnotes") or ""
        if explanation not in old:
            a.flags["citations_or_footnotes"] = (old + " " + explanation).strip()
