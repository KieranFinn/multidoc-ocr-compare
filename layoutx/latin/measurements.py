"""Distinguish decimal measurements from misrecognized superscript citations."""

from __future__ import annotations

import re
import unicodedata

from .affiliations import fold


def _measurement(span, rows, readings):
    label, raw = span.get("citation_text") or "", span.get("sentence") or ""
    offset = span.get("offset") or ()
    if len(offset) != 2 or raw[slice(*offset)] != label:
        return
    left, right = offset
    lead = fold(raw[:left])[-16:]
    if len(lead) < 12:
        return
    number = "".join(label.split())
    # The two sides of a decimal must be contiguous on the printed baseline.
    # Technical units and radius variables are not bibliographic labels.
    pat = re.compile(rf"(?<!\d){re.escape(number)}\s+(m[Ll]|[cmun]?m|[kμm]?g|[a-z])\b")
    hits = []
    for match in pat.finditer(rows):
        if fold(rows[: match.start()]).endswith(lead):
            hits.append(match)
    if len(hits) != 1:
        return
    match = hits[0]
    unit = match[1]
    radius = bool(re.search(r"(?i)\b(?:rayon|raio)\s*$", raw[:left]))
    if len(unit) == 1 and unit.islower() and not radius and unit not in {"m", "g"}:
        return
    if not radius and not re.match(rf"\s*{re.escape(unit)}\b", raw[right:]):
        return
    agreed = {}
    for source, value in readings.items():
        candidates = [
            m for m in pat.finditer(value) if m[1] == unit and fold(value[: m.start()]).endswith(lead)
        ]
        if len(candidates) == 1:
            agreed[source] = value[candidates[0].end() :][:80]
    if len(agreed) < 2:
        return
    return match, agreed


def _attached(rows, match, agreed, raw, links):
    """A true citation may appear as a raised number after the unit."""
    inline = re.match(r"[^,.;]{0,12},(\d{1,3})\s+([^\W\d_]{3,})", rows[match.end() :])
    if not inline or len(links.numbers.get(int(inline[1]), [])) != 1:
        return
    number = inline[1]
    raised = rf"(?:<sup>\s*{number}\s*</sup>|\^\s*{{\s*{number}\s*}})"
    if sum(bool(re.search(raised + r"\s*\$?\s*" + re.escape(inline[2]), v)) for v in agreed.values()) < 2:
        return
    start = rows.rfind(raw[:18], max(0, match.start() - 420), match.start())
    end = rows.find(raw[-18:], match.end(), match.end() + 420)
    if start < 0 or end < 0:
        return
    text = rows[start : end + 18]
    pos = match.end() + inline.start(1) - start
    return text, number, [pos, pos + len(number)]


def correct(a, spans, links):
    """Record exactly which printed number replaced a false decimal link."""
    result, evidence = [], []
    for row in spans:
        label = row.get("citation_text") or ""
        if row.get("kind") != "numeric" or not re.fullmatch(r"\d{1,3}\s*,\s*\d{1,3}", label):
            result.append(row)
            continue
        p = row["page"]
        block = next(
            (v for v in a.ocr(p).get("unified", []) if row.get("uid") and v.get("uid") == row["uid"]), {}
        )
        if len(block.get("members") or {}) < 2:
            result.append(row)
            continue
        readings = {
            key: unicodedata.normalize("NFKC", " ".join(b.get("text") or "" for b in group))
            for key, group in block["members"].items()
        }
        native = unicodedata.normalize("NFKC", " ".join(r.text for r in a.rows(p)))
        found = _measurement(row, native, readings)
        if not found:
            result.append(row)
            continue
        match, agreed = found
        replacement = _attached(native, match, agreed, row["sentence"], links)
        if replacement:
            text, num, offset = replacement
            new = dict(row, raw=text, sentence=text, citation_text=num, offset=offset)
            links.relink(new)
            result.append(new)
        evidence.append(
            {
                "page": p,
                "uid": row.get("uid"),
                "label": label,
                "sources": sorted(agreed),
                "quote": native[max(0, match.start() - 42) : match.end() + 52],
                "replacement": replacement[1] if replacement else None,
            }
        )
    if evidence:
        a.evidence["citation_measurements"] = {"rule": "printed_decimal_unit", "entries": evidence}
    return result
