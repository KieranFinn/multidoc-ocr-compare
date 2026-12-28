"""Geometry-preserving readings of the printed article, in PDF points.

The PDF's embedded text is independent of the OCR block grouping. In particular
a byline and the lead of an abstract may share one unified block.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path


def clean(text):
    text = unicodedata.normalize("NFC", text or "")
    text = text.translate(
        str.maketrans(
            {
                "\xad": "-",
                "\u2011": "-",
                "\u2010": "-",
                "\u200b": "",
                "\ufeff": "",
                "\x08": " ",
                "\ufb01": "fi",
                "\ufb02": "fl",
            }
        )
    )
    return " ".join(text.split())


def key(text):
    return re.sub(r"[\W_]+", "", (text or "").casefold()).replace("ё", "е")


def read_pdf(path):
    import fitz

    path = Path(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    pages = []
    with fitz.open(path) as pdf:
        for page in pdf:
            info = page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
            rows = []
            superscripts = {}
            for b, block in enumerate(info["blocks"]):
                for line in block.get("lines", ()):
                    spans = line["spans"]
                    text = clean("".join(s["text"] for s in spans))
                    if not text:
                        continue
                    main = max(spans, key=lambda s: len(s["text"].strip()))
                    box = [round(x, 1) for x in line["bbox"]]
                    rows.append([*box, round(main["size"], 1), main["flags"], b, text])
                    if len(spans) > 1:
                        # Later pages can contain numbered marginal notes. Keep their
                        # markers separate so they never become byline superscripts.
                        raised = [s for s in spans if s["flags"] & fitz.TEXT_FONT_SUPERSCRIPT]
                        if pages and not any(re.fullmatch(r"[1-9]\d{0,2}", s["text"].strip()) for s in raised):
                            continue
                        if raised:
                            marks = ", ".join(clean(s["text"]) for s in raised if s["text"].strip())
                            plain = clean(
                                "".join(s["text"] for s in spans if not s["flags"] & fitz.TEXT_FONT_SUPERSCRIPT)
                            )
                            superscripts[str(len(rows) - 1)] = (marks, plain)
            pages.append({"w": round(info["width"], 1), "h": round(info["height"], 1), "lines": rows})
            if superscripts:
                pages[-1]["superscripts" if len(pages) == 1 else "note_markers"] = superscripts
    return {"sha256": digest, "pages": pages}


def cyr(text):
    return bool(re.search("[а-яёА-ЯЁ]", text or ""))


def _wrap(left, right, article):
    """Resolve a printed word break, using intact spellings in this PDF only."""
    before = re.search(r"(\w+)-$", left)
    after = re.match(r"\w+", right)
    if not before or not after:
        return None
    a, b = before[1], after[0]
    head, tail = a.casefold(), b.casefold()
    if tail in {"и", "или", "and", "or"} and not right.startswith(b + "-"):
        # A suspended prefix shares the following noun: "кино- и медиаискусства".
        return "- "
    if re.fullmatch(r"[IVX]+", a) and not re.fullmatch(r"[IVX]+", b):
        return "- "
    forms = article.word_forms
    solid, compound = head + tail in forms, head + "-" + tail in forms
    if compound and not solid:
        return "-"
    if solid and not compound:
        return ""
    if head == "практико" and tail.startswith("ориентир"):
        return "-"
    if a.isdigit() or a.isupper() or b.isupper() or a.istitle() and b.istitle():
        return "-"
    return None


def join(parts, *, article=None):
    """Unwrap discretionary hyphens. Use article evidence for front matter."""
    text = ""
    for s in parts:
        if not s:
            continue
        s = s.replace("\x8a", "-")
        if article is not None:
            # Some text layers insert the gap inside a mixed-script line.
            s = re.sub(r"\b(?![IVX]+-)([A-Z]{2,})- (?=[А-ЯЁ]{4,}\b)", r"\1-", s)
            if text.endswith("-") and (sep := _wrap(text, s, article)) is not None:
                text = text[:-1] + sep + s
                continue
        if re.search(
            r"(?i)\b(?:социально|научно|информационно|финансово|государственно|"
            r"политико|экономико|бизнес|онлайн|интернет|веб|медиа|организационно|"
            r"учебно|кредитно|гражданско|регионально|национально|программно)-$",
            text,
        ) and re.match(r"\w", s):
            text += s
        elif re.search(r"[А-ЯЁA-Zа-яёa-z][а-яёa-z]-$", text) and re.match("[а-яёa-z]", s):
            text = text[:-1] + s
        else:
            text += " " + s
    return clean(text)


@dataclass(frozen=True, slots=True)
class Line:
    page: int
    x: float
    y: float
    end: float
    bottom: float
    size: float
    flags: int
    block: int
    text: str
    superscripts: str = ""
    baseline_text: str = ""

    @property
    def bold(self):
        return bool(self.flags & 16)

    @property
    def italic(self):
        return bool(self.flags & 2)


def aligned(rows, *, wide=False):
    """Reassemble separated words and superscripts, but not adjacent columns."""
    groups = []
    for row in sorted(rows, key=lambda l: ((l.y + l.bottom) / 2, l.x)):
        mid = (row.y + row.bottom) / 2
        if not groups or mid - groups[-1][0] > max(2.1, min(row.size * 0.26, 4.6)):
            groups.append((mid, [row]))
        else:
            groups[-1][1].append(row)
    result = []
    for _, parts in groups:
        line = None
        for row in sorted(parts, key=lambda l: l.x):
            if line and row.text == line.text and abs(row.x - line.x) < 2:
                continue
            gap = row.x - line.end if line else 0
            if line and (wide or (-2 <= gap <= max(18, row.size * 1.35) and abs(line.size - row.size) < 1.4)):
                main = max([line, row], key=lambda x: len(x.text))
                line = Line(
                    row.page,
                    line.x,
                    min(line.y, row.y),
                    max(row.end, line.end),
                    max(row.bottom, line.bottom),
                    main.size,
                    main.flags,
                    main.block,
                    line.text + " " + row.text,
                    ", ".join(filter(None, (line.superscripts, row.superscripts))),
                    (line.baseline_text or line.text) + " " + (row.baseline_text or row.text)
                    if line.superscripts or row.superscripts
                    else "",
                )
                result[-1] = line
            else:
                line = row
                result.append(row)
    return result


class Article:
    def __init__(self, data, source_dir):
        self.sha256 = data["sha256"]
        self.pages = data["pages"]
        self.root = Path(source_dir)
        self._ocr = {}
        self._lines = {}
        self.count = len(self.pages)
        self.start = 1
        self.first = self.lines(1)
        self.w, self.h = self.pages[0]["w"], self.pages[0]["h"]
        self.profile = None
        self.absences = {}
        self.changes = {}
        self.flags = {}
        self.evidence = {}
        self.byline_rows = []
        self.section_credits = []
        self.title_rows = []
        self.terms = {}

    def rows(self, page):
        source = self.pages[page - 1]
        extras = source.get("superscripts")
        if not extras:
            return [Line(page, *r) for r in source["lines"]]
        return [Line(page, *r, *extras.get(str(i), ())) for i, r in enumerate(source["lines"])]

    def lines(self, page):
        if page not in self._lines:
            self._lines[page] = aligned(self.rows(page))
        return self._lines[page]

    def ocr(self, page):
        if page not in self._ocr:
            path = self.root / "unified" / ("page_%d.json" % (page - 1))
            self._ocr[page] = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        return self._ocr[page]

    def ocr_lines(self, page):
        j = self.ocr(page)
        w, h = self.pages[page - 1]["w"], self.pages[page - 1]["h"]
        lines = []
        for index, b in enumerate(j.get("unified", [])):
            if not b.get("box") or not b.get("main_text"):
                continue
            x, y, right, bottom = b["box"]
            text = clean(re.sub(r"</?[^>]+>|\*\*|^#+\s*", "", b["main_text"]))
            lines.append(
                Line(
                    page,
                    x * w / j["w"],
                    y * h / j["h"],
                    right * w / j["w"],
                    bottom * h / j["h"],
                    0,
                    0,
                    -index - 1,
                    text,
                )
            )
        return sorted(lines, key=lambda l: (l.y, l.x))

    @cached_property
    def full(self):
        return "\n".join(" ".join(l[-1] for l in page["lines"]) for page in self.pages)

    @cached_property
    def word_forms(self):
        # Spaces at row boundaries keep a line-end hyphen from being its own proof.
        text = self.full.casefold()
        words = set(re.findall(r"\w+", text))
        words.update(re.findall(r"(?=\b(\w+-\w+)\b)", text))
        return words

    @cached_property
    def text_views(self):
        """Independent article text and recognition layers for missing-label checks."""
        pdf = self.full.split("\n")[self.start - 1 :]
        unified = [" ".join(l.text for l in self.ocr_lines(p)) for p in range(self.start, self.count + 1)]
        return "\n".join(pdf), "\n".join(unified)

    def has_text(self, pattern):
        return any(re.search(pattern, layer, re.I) for layer in self.text_views)

    @cached_property
    def readable_front(self):
        return any(len(re.findall(r"[а-яёА-ЯЁ]", layer.split("\n", 1)[0])) >= 65 for layer in self.text_views)

    def location(self, lines):
        if isinstance(lines, Line):
            lines = [lines]
        p = lines[0].page
        rows = [l for l in lines if l.page == p]
        info = self.pages[p - 1]
        raw = [
            min(l.x for l in rows),
            min(l.y for l in rows),
            max(l.end for l in rows),
            max(l.bottom for l in rows),
        ]
        j = self.ocr(p)
        sx, sy = (j.get("w") or info["w"]) / info["w"], (j.get("h") or info["h"]) / info["h"]
        box = [round(a * b, 1) for a, b in zip(raw, [sx, sy, sx, sy])]

        def overlap(block):
            left, top, right, bot = block["box"]
            ix = max(0, min(right, box[2]) - max(left, box[0]))
            iy = max(0, min(bot, box[3]) - max(top, box[1]))
            return (
                ix
                * iy
                / max(1, (right - left) * (bot - top) + (box[2] - box[0]) * (box[3] - box[1]) - ix * iy)
            )

        choices = [b for b in j.get("unified", []) if b.get("box")]
        closest = max(choices, key=overlap, default=None)
        uid = closest.get("uid") if closest and overlap(closest) > 0.04 else None
        return {"page": p, "box": box, "uid": uid}

    def set(self, meta, field, value, lines, rule):
        if not value or not lines:
            return
        loc = self.location(lines)
        old = meta.get(field)
        if isinstance(old, dict):
            old = old.get("value")
        if value != old:
            self.changes[field] = rule
        rows = [lines] if isinstance(lines, Line) else lines
        # The first row anchors the field. Corroboration may come from a
        # later folio and then the cover, so input order is not a page range.
        pages = sorted({r.page for r in rows})
        self.evidence[field] = dict(
            loc, rule=rule, quote=" ".join(l.text for l in rows)[:350], page_end=pages[-1]
        )
        if pages[0] != loc["page"] or pages[-1] != rows[-1].page:
            self.evidence[field]["source_pages"] = pages
        if isinstance(value, list):
            meta[field] = value
        else:
            meta[field] = dict(
                loc,
                value=value,
                confidence={"level": "high", "source": rule},
                evidence=dict(loc, source="unified" if rows[0].block < 0 else "pdf"),
            )
        self.absences.pop(field, None)
        self.flags.pop(field, None)

    def clear(self, meta, field, rule):
        empty = (
            []
            if isinstance(meta.get(field), list)
            or field
            in {
                "authors",
                "affiliations",
                "keywords",
                "keywords_en",
                "references",
                "citation_spans",
                "footnote_refs",
            }
            else {"value": None, "uid": None, "confidence": {"level": "low", "source": rule}}
        )
        if meta.get(field) != empty:
            self.changes[field] = rule
        meta[field] = empty
        self.evidence.pop(field, None)

    def absent(self, meta, field, reason, rule, pages=None):
        """Reserve 'not printed' for a documented negative check, never a parse failure."""
        if field == "citations_or_footnotes":
            if meta.get("citation_spans") or meta.get("footnote_refs"):
                return
        else:
            self.clear(meta, field, rule)
        self.absences[field] = {"reason": reason, "rule": rule, "pages": pages or [1, self.count]}
        self.flags.pop(field, None)
