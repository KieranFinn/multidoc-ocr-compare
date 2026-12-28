"""French textual references in the absence of conventional parenthetical citations.

Confirm an explicit attribution in both native text and an independent reading.
A personal name or a calendar date alone is not a reference.
"""

from __future__ import annotations
import re

from layoutx.ru.note_rows import _key
from layoutx.ru.note_credits import _body, _line_text, _span

_MONTH = r"(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)"
_WHEN = rf"\d(?:\s?\d)?(?:er)?\s+{_MONTH}\s+[12](?:\s?\d){{3}}"
_NAME = r"[A-ZÀ-Ý][a-zà-ÿ]+(?:-[A-Za-zÀ-ÿ]+)?(?:\s+(?:de|du|des|d[’']|le|la))?\s+[A-ZÀ-Ý][a-zà-ÿ-]{2,}"
_REPORT = re.compile(
    rf"\brapport ([A-ZÀ-Ý][a-zà-ÿ-]{{3,}})(?:, édité en (?i:{_MONTH}) (\d{{4}}))?(?=, (?:qui (?:détaille|souligne|présente)|indique|précise|signale|révèle|rappelle))"
)
_STUDY = re.compile(
    r"\bétude de faisabilité réalisée par le cabinet (?:spécialisé )?(?:[A-Z]\.)(?:[A-Z0-9]\.){2,}(?: international)?"
)
_ACT = re.compile(
    rf"(?i)\b(?:article [0-9]+ de la )?(?:décret|loi|arrêté|ordonnance) (?:n[º°o0]\s*\d{{2,4}}[-‐–]\d+ )?du\s+{_WHEN}\b"
)
_LAW = re.compile(
    r"(?i)\b(?:art(?:icle|\.)\s+(?:[LR]\.?\s*)?\d{1,4}(?:-\d+)?\s+du\s+code\s+(?:civil|rural|forestier|pénal|du travail|de l’environnement|de l'urbanisme|précité))\b"
)
_NAMED_ACT = re.compile(
    r"(?i)\b(?:19|20)\d\d,\s+(?:l[’']Acte unique|traité de [A-ZÀ-Ý][\w-]{3,}|traité sur la Communauté économique européenne \(CEE\))"
)
_TREATY = re.compile(r"\b[Tt]raité sur [^().;:]{15,94}\([A-Z]{3,8} signé en \d{4}\)")
_ATTR = re.compile(
    r"\b([A-ZÀ-Ý][a-zà-ÿ-]{3,}), en ((?:18|19|20)\d{2}) (?=indiquait|écrivait|annonçait|notait|soulignait)"
)
_CONFERENCE = re.compile(r"\(cf\.\s+([A-ZÀ-Ý][a-zà-ÿ-]{5,})['’]\s*\d{2}\)")
_GROUP = re.compile(
    rf"(?:interprété|étudié|analysé)[^.:;]{{0,43}}par trois chercheurs\s*:\s*(({_NAME}), ({_NAME}) et ({_NAME}))"
)
_PERSON = re.compile(
    rf"(?:étude|recherche) [^.!?]{{4,101}}, déjà (?:engagée|menée|initiée) par ({_NAME})(?=,|\.| )", re.I
)


def _printed(q):
    return _key(re.sub(r"\bn[0º°o](?=\d{2,4}[-‐–]\d)", "n", q, re.I))


def _parts(text, refs):
    for pat in (_ACT, _LAW, _NAMED_ACT, _TREATY, _STUDY, _REPORT, _ATTR, _CONFERENCE):
        for q in pat.finditer(text):
            names = [q[1]] if pat in (_REPORT, _ATTR) else []
            years = (
                re.findall(r"(?<!\d)[12](?:\s?\d){3}(?!\d)", q[0])
                if pat in (_ACT, _NAMED_ACT, _TREATY, _REPORT, _ATTR)
                else []
            )
            year = re.sub(r"\s", "", years[-1]) if years else None
            yield q.start(), q.start() + len(q[0].rstrip()), names, year, []
    for pat in (_GROUP, _PERSON):
        for q in pat.finditer(text):
            names = list(q.groups()[1:]) if pat is _GROUP else [q[1]]
            options = [
                [i for i, r in enumerate(refs) if _key(r.get("raw")).startswith(_key(n))] for n in names
            ]
            if not all(len(z) == 1 for z in options) or len({z[0] for z in options}) != len(names):
                continue
            # Even a unique bibliography match for a name does not prove the work cited.
            yield q.start(1), q.end(1), names, None, [z[0] for z in options]


def _bands(a, first, last, refs):
    yield from _body(a, first, last, refs, "fr")
    # The first works on the last page can start at the top right,
    # beside the end of the article in the left column.
    if not refs or not all(r.get("page") == refs[0].get("page") for r in refs):
        return
    if not refs[0].get("page") or not first <= refs[0]["page"] <= last:
        return
    last = refs[0]["page"]
    rows = a.rows(last)
    heads = [(i, l) for i, l in enumerate(rows) if re.fullmatch("Bibliographie", l.text, re.I)]
    if len(heads) != 1:
        return
    i, head = heads[0]
    if head.x < a.pages[last - 1]["w"] * 0.55:
        return
    for j, l in enumerate(rows[:i]):
        if l.end >= head.x or not _ACT.search(l.text):
            continue
        near = [r for r in rows[max(0, j - 1) : min(i, j + 2)] if r.end < head.x and abs(r.x - l.x) < 24]
        if l in near:
            yield near


def _restore_act(a, p, item):
    s = item["citation_text"]
    if not _ACT.fullmatch(s):
        return
    corrected = re.sub(r"(?<=\d) (?=\d)", "", s)
    if re.search(r"\bn0\d{2}-\d+", s) and any(
        re.search(r"\bn[°º]\d{2}-\d+", v.text) and _printed(s) in _printed(v.text) for v in a.ocr_lines(p)
    ):
        corrected = re.sub(r"\bn0(?=\d{2}-\d+)", "n°", corrected)
    if s == corrected:
        return
    lo, hi = item["offset"]
    item["sentence"] = item["raw"] = item["raw"][:lo] + corrected + item["raw"][hi:]
    item["offset"] = [lo, lo + len(corrected)]
    item["citation_text"] = corrected


def recover(a, meta, log, first, last):
    signed = log.get("separate_signatures") or []
    if signed:
        if first == 1 and signed[0]["page"] == 2:
            from layoutx.latin import cover

            if cover(a):
                first = 2
        people = {_key(p.get("name")) for p in meta.get("authors") or []}
        if len(signed) < 2 or signed[0]["page"] != first or len(people) != 1:
            return []
        if not _key(signed[0]["quote"]).endswith(next(iter(people))) or signed[1]["page"] <= first:
            return []
        last = min(last, signed[1]["page"] - 1)
    refs = meta.get("references") or []
    per_page = {}
    seen = set()
    result = []
    for b in _bands(a, first, last, refs):
        p = b[0].page
        text = _line_text(b)
        for start, end, names, year, options in sorted(_parts(text, refs)):
            quote = text[start:end]
            key = _printed(quote)
            if len(key) < 11 or (p, key) in seen:
                continue
            if p not in per_page:
                per_page[p] = _printed(" ".join(l.text for l in a.ocr_lines(p)))
            if per_page[p].count(key) != 1:
                continue
            item, rows = _span(a, b, text, start, end, names=names, year=year)
            if not item.get("uid"):
                left, top, right, bottom = item["box"]
                hits = [
                    v
                    for v in a.ocr(p).get("unified") or []
                    if v.get("box")
                    and v.get("uid")
                    and key in _printed(v.get("main_text") or "")
                    and v["box"][0] <= (left + right) / 2 <= v["box"][2]
                    and v["box"][1] <= (top + bottom) / 2 <= v["box"][3]
                ]
                if len(hits) != 1:
                    continue
                item["uid"] = hits[0]["uid"]
            site = dict(a.location(rows), uid=item["uid"], quote=quote, source="pdf_plus_ocr")
            _restore_act(a, p, item)
            if options:
                site["possible_works"] = options
            log.setdefault("narrative_sources", []).append(site)
            seen.add((p, key))
            result.append((item, rows))
    if result and signed:
        a.flags.setdefault(
            "article_scope",
            f"第 {first} 页与第 {signed[1]['page']} 页署名不同，引文仅取首篇，其他篇目的署名注已分开保留。",
        )
    return result
