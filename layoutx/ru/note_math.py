"""Recover damaged mathematical notes only when two recognizers agree on the formula."""

from __future__ import annotations

import re
import unicodedata

from .reference_overlap import _manual

_MARK = re.compile(r"^\s*(?:<sup>(\d+)</sup>|(\d+)\s+|\$\s*\^\{(\d+)\})")
_EXPR = re.compile(r"\$([^$]+)\$")


def _math(s):
    # Normalize typographic choices, but retain the operators and grouping
    # of compound sub/superscripts, fractions, sums and radical expressions.
    s = re.sub(r"\s+|\\(?:left|right)(?![a-zA-Z])", "", s)
    s = re.sub(r"\\mathrm\{([A-Za-z])\}", r"\1", s)
    s = re.sub(r"([_^])\{([A-Za-z0-9])\}", r"\1\2", s)
    return s


def _formulas(s):
    return [_math(v) for v in _EXPR.findall(s) if "\\" in v]


def _words(s):
    return "".join(re.findall(r"[а-яё]{3,}", s.casefold()))


def _stripped(s, num):
    s = unicodedata.normalize("NFKC", s)
    m = _MARK.match(s)
    if not m or num not in m.groups():
        return
    return ("$" if m[3] else "") + s[m.end() :].strip()


def _agree(main, other):
    first = _formulas(main)
    second = _formulas(other)
    if not first or max(map(len, first)) < 17 or len(first) != len(second):
        return False
    for x, y in zip(first, second):
        if x == y:
            continue
        # A pair of delimiters may be placed just outside inline math.
        if x == "(" + y + ")" and re.search(r"\(\s*\$[^$]+\$\s*\)", other):
            continue
        return False
    return True


def _repair(a, row):
    num = str(row.get("num") or "")
    raw = row.get("raw") or ""
    page = row.get("page")
    if not raw or "�" not in raw or not num.isdecimal() or not page or not row.get("uid"):
        return
    if _manual(row) or row.get("source_review") or row.get("page_end", page) != page:
        return
    old = _words(raw)
    if len(old) < 40:
        return
    native = " ".join(l.text for l in a.rows(page))
    printed = _words(native)
    if printed.count(old) != 1:
        return
    blocks = a.ocr(page).get("unified") or []
    original = next((j for j, b in enumerate(blocks) if b.get("uid") == row["uid"]), None)
    if original is None:
        return
    found = []
    for j in (original, original + 1):
        if j >= len(blocks):
            break
        block = blocks[j]
        if block.get("type") != "Footnote" or not block.get("box"):
            continue
        if original != j and _stripped(blocks[original].get("main_text") or "", num) is None:
            continue
        readings = {
            r["ch"]: _stripped(r["text"], num)
            for r in block.get("readings") or []
            if r.get("ch") and r.get("text")
        }
        for ch, s in readings.items():
            if not s or re.search(r"[\x00\ufffd□☐]", s) or not s.endswith(".") or s.count("$") % 2:
                continue
            words = _words(s)
            if len(words) < 40 or not old.startswith(words):
                continue
            # The dominant expression may be identical even if the second
            # reading misread a short sequence of inline variable names.
            shared = [
                k
                for k, y in readings.items()
                if k != ch
                and y
                and _words(y) == words
                and (
                    _agree(s, y)
                    or (
                        _formulas(s)
                        and len(_formulas(s)[-1]) >= 72
                        and _formulas(s)[-1:] == _formulas(y)[-1:]
                        and len(_formulas(s)) == 1
                        and s.count("$") > 2
                        and _inline(s, native)
                    )
                )
            ]
            if not shared:
                continue
            location = [blocks[original]["box"], block["box"]]
            if words != old:
                continuation = [
                    b
                    for b in blocks[j + 1 : j + 4]
                    if b.get("type") == "Footnote"
                    and b.get("main_text")
                    and _words(b["main_text"]) == old[len(words) :]
                    and len(_words(b["main_text"])) >= 30
                    and raw.endswith(b["main_text"].strip())
                    and not _MARK.match(b["main_text"])
                ]
                if len(continuation) != 1:
                    continue
                s += " " + continuation[0]["main_text"].strip()
                location.append(continuation[0]["box"])
            if _words(s) != old:
                continue
            found.append((ch, shared, block["uid"], s, location))
    if len({(uid, _math(s.replace("$", ""))) for _, _, uid, s, _ in found}) != 1:
        return
    ch, shared, uid, s, location = found[0]
    return {
        "raw": s,
        "box": [
            min(b[0] for b in location),
            min(b[1] for b in location),
            max(b[2] for b in location),
            max(b[3] for b in location),
        ],
        "confidence": {"level": "mid", "source": "ru_formula_readings"},
    }, dict(channels=[ch, *shared], uid=uid)


def _inline(s, native):
    # Do not replace a connective ("and") with the set membership symbol.
    parts = re.findall(r"\$([A-Za-z])\$\s+и\s+\$([A-Za-z])\$", s)
    return len(parts) == 1 and re.search(rf"\b{parts[0][0]}\s+и\s+{parts[0][1]}\b", native)


def apply(a, m, language):
    if language != "ru" or getattr(a, "incomplete_source", False):
        return
    changes = []
    for i, row in enumerate(m.get("footnote_refs") or []):
        match = _repair(a, row)
        if not match:
            continue
        fields, proof = match
        changes.append(dict(proof, page=row["page"], index=i, num=row["num"], before=row.copy()))
        row.update(fields)
    if changes:
        a.evidence["formula_notes"] = {"rule": "ru_formula_readings", "changes": changes}
        a.changes["footnote_refs"] = "ru_formula_readings"
