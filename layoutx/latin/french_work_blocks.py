"""French lists that need their own block boundaries before the common pass."""

from __future__ import annotations

from copy import deepcopy
import re

from layoutx.latin.affiliations import fold
from layoutx.ru.bibliography import _FIELDS


_NOTE = re.compile(
    r"^([A-ZÀ-ÝŒ][A-ZÀ-ÝŒ’'-]{2,}\s+[A-ZÀ-Ý]\.(?:-[A-ZÀ-Ý]\.)?)"
    r"(\s+et al\.)?\s+((?:19|20)\d{2})\s+[–-]\s+(.{7,130})$"
)
_JOURNAL = re.compile(r"^(.+?)\s+([IVXLCDM]+|\d+)[-–](\d+),\s*p+\.\s*(\d+[-–]\d+)$")
_NAME = r"[A-ZÀ-Ý][a-z]{0,2}\.\s+[A-ZÀ-Ý][\w’'-]+(?:\s+[A-ZÀ-Ý][\w’'-]+){0,2}"
_BOOK = re.compile(
    rf"^({_NAME}(?:\s+et\s+{_NAME})?)\s+\(((?:19|20)\d{{2}})\)\s+[-–]\s+"
    r"(.{7,170}?)\s+[-–]\s+(.{5,160}),\s+(\d{2,4})\s+p\.$"
)


def _new(loc, raw, rule, **values):
    entry = {k: None for k in _FIELDS}
    entry.update(loc)
    entry.update(raw=raw, lang="fr", confidence={"source": rule, "level": "mid"})
    entry.update(values)
    return entry


def _note_list(a, old, notes):
    """One note can list several independent works. Retain the entire
    original note, including its anchor. Only its bibliography mirror splits.
    """
    if old.get("style") != "footnote" or not str(old.get("num") or "").isdigit():
        return
    p, number = old["page"], old["num"]
    exact = [n for n in notes if all(n.get(k) == old.get(k) for k in ("page", "uid", "num", "raw"))]
    if len(exact) != 1 or old.get("page_end", p) != p:
        return
    b = next((v for v in a.ocr(p).get("unified", []) if v.get("uid") == old["uid"]), None)
    if not b or b.get("type") != "Footnote" or (b.get("cross_page") or {}).get("spans"):
        return
    lead = re.compile(rf"^{re.escape(str(number))}\s*[-–]\s+")

    def lines(s):
        return [line.strip() for line in lead.sub("", s).splitlines() if line.strip()]

    main = b.get("main_text") or ""
    parts = lines(main)
    if not lead.match(main) or not 2 <= len(parts) <= 8 or " ".join(parts) != old["raw"]:
        return
    agree = {
        t.get("ch") for t in b.get("readings", []) if t.get("ch") and lines(t.get("text") or "") == parts
    }
    if len(agree) < 2:
        return
    entries, proof = [], []
    loc = {k: old[k] for k in ("page", "uid", "box")}
    for i, text in enumerate(parts):
        hit = _NOTE.fullmatch(text)
        if not hit:
            return
        who, others, year, imprint = hit.groups()
        surname = fold(who.split()[0])
        journal = _JOURNAL.fullmatch(imprint)
        tail = fold(journal[4]) if journal else fold(imprint)[-6:]
        native = [
            l
            for l in a.rows(p)
            if surname in fold(l.text)
            and year in fold(l.text)
            and (not journal or fold(journal[1]) in fold(l.text))
            and fold(l.text).endswith(tail)
            and l.y > 0.63 * a.pages[p - 1]["h"]
        ]
        if len(native) != 1:
            return
        at = a.location(native[0])
        if not (
            at["box"][2] > loc["box"][0]
            and at["box"][0] < loc["box"][2]
            and at["box"][1] <= loc["box"][3] + 12
            and at["box"][3] >= loc["box"][1] - 28
        ):
            return
        rule = "fr_separate_works_in_note"
        anchor = dict(loc, box=at["box"])
        row = _new(
            anchor,
            text,
            rule,
            style="footnote",
            num=number,
            page_end=p,
            authors=[who],
            authors_raw=who + (others or ""),
            et_al=bool(others),
            year=year,
            source=imprint,
            note_work={"part": i, "count": len(parts)},
        )
        if journal:
            row.update(
                source=journal[1], volume=journal[2], issue=journal[3], pages=journal[4].replace("–", "-")
            )
        entries.append(row)
        proof.append(dict(at, quote=native[0].text, original_line=i + 1))
    return entries, {"rule": rule, "ocr_channels": sorted(agree), "printed": proof}


def _compact_year(text):
    return re.sub(r"\(\s*([12])\s*(\d)\s*(\d)\s*(\d)\s*\)", r"(\1\2\3\4)", " ".join(text.split()))


def _book_list(a, old):
    """Verify a short side column between its own two headings and the next
    section. Every entry must have a full book imprint and an explicit extent.
    """
    p = old["page"]
    if old.get("style") != "authoryear" or old.get("num") or not _BOOK.fullmatch(_compact_year(old["raw"])):
        return
    width, height = a.pages[p - 1]["w"], a.pages[p - 1]["h"]
    rows = a.rows(p)
    start = next((l for l in rows if fold(l.text) == "pourensavoirplus"), None)
    if not start or start.x < 0.53 * width:
        return
    above = [
        l
        for l in rows
        if fold(l.text) == "bibliographie" and abs(l.x - start.x) < 25 and 8 < start.y - l.y < 85
    ]
    if len(above) != 1:
        return
    labels = [l for l in a.ocr_lines(p) if abs(l.x - start.x) < 26 and l.y > start.y + 4]
    if len(labels) < 2:
        return
    selected = []
    end = start.bottom
    for label in labels:
        block = a.ocr(p)["unified"][-label.block - 1]
        if block.get("type") == "Section-header" or label.y - end > 0.045 * height:
            break
        text = _compact_year(block.get("main_text") or "")
        match = _BOOK.fullmatch(text)
        if not match or not block.get("uid"):
            return
        corroboration = {
            r.get("ch")
            for r in block.get("readings", [])
            if r.get("ch") and fold(_compact_year(r.get("text") or "")) == fold(text)
        }
        actual = " ".join(
            l.text for l in rows if l.x > start.x - 28 and label.y - 5 <= l.y <= label.bottom + 3
        )
        if (
            len(corroboration) < 2
            or fold(match[3]) not in fold(actual)
            or match[2] not in fold(actual)
            or not fold(actual).endswith(match[5] + "p")
        ):
            return
        end = label.bottom
        selected.append((block, text, match, sorted(corroboration)))
    if (
        not 2 <= len(selected) <= 6
        or sum(t[0]["uid"] == old["uid"] and t[1] == old["raw"] for t in selected) != 1
    ):
        return
    entries, proof = [], []
    rule = "fr_bibliography_book_column"
    for block, text, hit, witnesses in selected:
        loc = dict(page=p, box=block["box"], uid=block["uid"])
        row = _new(
            loc,
            text,
            rule,
            style="authoryear",
            num=None,
            authors=hit[1].split(" et "),
            authors_raw=hit[1],
            et_al=False,
            year=hit[2],
            title=hit[3],
        )
        entries.append(row)
        proof.append(dict(loc, quote=block["main_text"], extent=int(hit[5]), ocr_channels=witnesses))
    return entries, {"rule": rule, "heading": a.location([above[0], start]), "printed": proof}


def apply(a, meta, language):
    if (
        language != "fr"
        or "french_work_blocks" in a.evidence
        or getattr(a, "incomplete_source", None)
        or "references" in a.flags
        or "references" in a.absences
        or meta.get("manual")
        or meta.get("manual_note")
        or {"references", "footnote_refs", "citation_spans"}.intersection(getattr(a, "protected", ()) or ())
        or any(x.get("linked_refs") for x in meta.get("citation_spans") or [])
    ):
        return
    current = meta.get("references") or []
    if len(current) != 1 or not isinstance(current[0], dict):
        return
    old = current[0]
    p = old.get("page")
    if (
        not old.get("uid")
        or not old.get("box")
        or not old.get("raw")
        or old.get("manual")
        or type(p) is not int
        or not (getattr(a, "article_start", None) or a.start)
        <= p
        <= min(a.count, getattr(a, "article_end", None) or a.count)
    ):
        return
    result = _note_list(a, old, meta.get("footnote_refs") or []) or _book_list(a, old)
    if not result:
        return
    entries, proof = result
    proof["before"] = deepcopy(old)
    meta["references"] = entries
    a.changes["references"] = proof["rule"]
    a.evidence["french_work_blocks"] = proof
