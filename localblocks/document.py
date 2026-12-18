"""Input adapter. It never receives previous metadata, article IDs or reference values."""

import hashlib
import re

from .observation import observe

VERSION = "source-window/8"
_CAPTION = re.compile(
    r"(?m)^[^\w\n]{0,5}(?:abstract|summary|zusammenfassung|fazit|초록|국문초록|영문초록|요약|주제어|key[ \t-]*words?)\b",
    re.I,
)


def window(i, n, ocr):
    if i <= 2:
        return "opening"
    if i > n - 3:
        return "closing"
    if i > 4 and i <= n // 2:
        return ""
    texts = [u.get("main_text") or "" for u in ocr["unified"]]
    if i <= 4 and any(
        _CAPTION.search(t)
        or re.fullmatch(r"\W*(?:[국영한]\s*문\s*)?(?:요\s*약|초\s*록|주\s*제\s*어)\W*", t)
        for t in texts[:14]
    ):
        return "parallel_summary"
    if i > n // 2 and any(_CAPTION.search(t) for t in texts):
        return "label"
    return ""


def observe_document(pdf, source, ocr_page):
    n = len(pdf)
    if n < 1:
        raise ValueError("empty PDF")
    pages = {}
    picked = {}
    for i in range(1, n + 1):
        if i > 4 and i <= n // 2 and i <= n - 3:
            continue
        ocr = ocr_page(i)
        if ocr.get("page") != i or min(ocr["w"], ocr["h"]) <= 0:
            raise ValueError("wrong OCR page")
        reason = window(i, n, ocr)
        # A closing summary may be followed by another paragraph, a separate
        # term box, or an appendix. Observe one neighbour without chaining.
        if not reason and picked.get(str(i - 1)) == "label":
            reason = "neighbour"
        if not reason:
            continue
        picked[str(i)] = reason
        pages[str(i)] = observe(pdf[i - 1], source, ocr, i)
    return dict(schema=VERSION, source=source, count=n, pages=pages, locations=picked)


def read_source(pdf_bytes, ocr_page):
    """ocr_page(physical_page) returns a decoded unified OCR page. Pages start at one."""
    import fitz

    source = hashlib.sha256(pdf_bytes).hexdigest()
    with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf:
        return observe_document(pdf, source, ocr_page)
