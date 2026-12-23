"""Find the English abstract in the current article's resident OCR window.

The classifier can see a valid middle paragraph and still miss an opening in
a title block or a continuation in another column. Use only document-local
evidence to nominate a review. Never use a comparison value or target length.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .apply import key, require
from .context import page_view, requests
from .candidates.core import plain

FIELD = "ABSTRACT_EN"
HEAD = re.compile(r"(?i)(?<![a-z])(?:abstract|summary)(?![a-z])")
TERMS = re.compile(r"(?i)(?<![a-z])key[\s-]*(?:words|terms|(?:word|term)(?=\s*[:：|】\]]))(?![a-z])")
CREDIT = re.compile(
    r"(?i)university|graduate school|professor|department of|corresponding author|first author|"
    r"was supported by|research (?:grant|foundation|fund)|doctoral (?:course|student)|"
    r"graduate student|@|www\.|http|journal of|institute (?:of|for)|copyright|issn|vol\s*\.\s*\d"
)
WORD = re.compile(r"[A-Za-z]+")
PROSE = re.compile(
    r"\b(?:the|to|are|was|is|and|have|be|were|by|for|as|of|which|these|has|this|a|on|our|that|from|an|in|we|at)\b",
    re.I,
)
CITE = re.compile(r"(?i)https?://|doi\s*[:.]|\bet al\b|\(\s*(?:19|20)\d{2}[abc]?\s*\)")
INTRO = re.compile(r"(?i)^\s*(?:(?:I\.|1\.?)\s*)?(?:introduction\b|서론|머리말|들어가며)")
OPEN = re.compile(r"(?i)\b(?:This (?:study|paper|article|research|essay|thesis)|The (?:aim|purpose|goal) of|"
                  r"(?:In|For) this (?:paper|study)|We (?:study|analyze|examine|investigate))\b")
KOREAN = re.compile("[가-힣]")
NOTICE = re.compile(
    r"(?i)(?:(?:research|work|article|study|paper|project) (?:was|is|has been) (?:partly )?"
    r"(?:supported|funded|financed|revised|modified|presented|based on|an abridged)|"
    r"creative commons|license|attribution|copyright|corr(?:esponding|espondence) author|"
    r"received.{1,24}\d|(?:revised|accepted|published).{1,20}\d|^.{0,6}keyword\b(?!\s+(?:trend|analysis))|"
    r"^.{0,8}(?:this |the )?(?:article|research|paper) (?:was |is )?part of|"
    r"<table\b|^\s*\W*(?:pp\.|vol\.|tel\.?|e-?mail|fax)\b)"
)


def prose(text):
    """Exclude citations, URLs, tables of contents and short credits."""
    if not 54 <= len(text) <= 12500:
        return False
    if len(KOREAN.findall(text)) > max(30, len(text) * .13):
        return False
    if len(CITE.findall(text)) >= max(2, len(text) // 450):
        return False
    return len(PROSE.findall(text)) >= 2 and len(WORD.findall(text)) >= 10


def wrong_role(current, title=""):
    if not current or len(key(current)) < 90:
        return True
    if len(KOREAN.findall(current)) > len(current) * .15:
        return True
    if re.match(r"^\s*(?:19|20)\d{2}\.\s*\d{1,2}\.\s*\d{1,2}\..{1,12}(?:AM|PM)\b", current, re.I):
        return True
    if TERMS.search(current[:24]) or re.match(r"(?i)^\s*(?:\[?Fig\.?\b|Step\s*\d|Table\s+\d|Input:)", current):
        return True
    if title and len(key(title)) > 12:
        k, t = key(current), key(title)
        if k in t or (len(k) >= 50 and k[:len(k) * 4 // 5] in t):
            return True
    return len(current) < 380 and (
        not prose(current) or bool(re.search(
            r"(?i)university|faculty|financial support|was supported by|department of|graduate school|"
            r"professor|@|copyright", current
        ))
    )


@dataclass(frozen=True)
class Window:
    pages: tuple[int, ...]
    reason: str
    anchor: int | None = None


def _summary(view, current, title):
    marker = terms = titled = False
    hits = volume = 0
    pieces = []
    for b in view["blocks"]:
        if not b["readings"]:
            continue
        texts = list(b["readings"].values())
        if any(HEAD.search(s[:110]) or HEAD.search(s[-80:]) for s in texts):
            marker = True
        if any(TERMS.search(s[:85]) or TERMS.search(s[-300:]) for s in texts):
            terms = True
        for s in texts:
            text = key(s)
            if len(title) >= 17 and title[:25] in text:
                titled = True
            if current and any(t in text for t in current):
                hits += 1
                break
        best = max(texts, key=len)
        if prose(best):
            volume += min(4600, len(best))
            pieces.append(b)
    return dict(head=marker, terms=terms, title=titled, hits=hits, volume=volume, pieces=pieces)


def body_line(line):
    """Require a sentence or its continuation, not a list of names or terms."""
    if not prose(line) or INTRO.match(line) or NOTICE.search(line):
        return False
    if CREDIT.search(line) and (len(line) < 300 or len(PROSE.findall(line)) < 9):
        return False
    if re.search(r"(?i)^\W*(?:[\d*]+\W+)?(?:this |the )?(?:work|research|article|study|paper) "
                 r"(?:was |has been |is )(?:a[n]? |partially )?(?:revision|revised|prepared|supported|conducted)", line):
        return False
    if re.match(r"^\s*(?:[0-9]+\)|\*+|\$\s*\^|†|‡)", line) and len(line) < 420:
        return False
    if (not re.search(r"[.?!](?:\W|$)", line) and (line.count(",") > 3 or len(line) < 120)
            and not OPEN.search(line)):
        return False
    return len(PROSE.findall(line)) >= 3 and len(re.findall(r"\b[a-z]{3,}\b", line)) >= 5


def _novel(b, old, title):
    # Titles, authors and subtitles may precede a body in the very same block.
    # Require a prose interval absent from the existing text in two channels.
    votes = set()
    for text in b["readings"].values():
        text = TERMS.split(plain(text), maxsplit=1)[0]
        if b["role"] in ("Footnote", "Page-footer") and NOTICE.search(text[:180]) and len(text) < 450:
            continue
        for line in text.splitlines():
            if not body_line(line):
                continue
            k = key(line)
            if len(k) < 64 or k in old or k in title:
                continue
            for j in range(0, len(k) - 63, 16):
                sample = k[j:j + 64]
                if all(sample[i:i + 16] not in old and sample[i:i + 16] not in title for i in (0, 16, 32, 48)):
                    if sample in votes:
                        return True
                    votes.add(sample)
                    break
    if not votes:
        return False
    readings = [key(s) for s in b["readings"].values()]
    return any(sum(v[:26] in s and v[-26:] in s for s in readings) >= 2 for v in votes)


def find(meta, document, pages, available, prior=()):
    """Rank heading pages, then follow the clear text up to the local keyword boundary."""
    old = (meta.get("abstract_en") or {}).get("value") or ""
    title = (meta.get("title_en") or {}).get("value") or ""
    current = key(old)
    title_key = key(title)
    seeds = {p for p in prior if p in available}
    stated = (meta.get("abstract_en") or {}).get("page")
    parallel = (meta.get("title_en") or {}).get("page")
    seeds.update(p for p in (stated, parallel) if p in available)
    suspect = wrong_role(old, title)
    if not seeds and not title and not old:
        # Articles without any English fields should not trigger a blind search of the body.
        seeds = {p for p in available if p <= 3 or p >= document["count"] - 2}
    if not seeds:
        return Window((), "")
    anchors = (current[:23], current[-23:]) if len(current) >= 23 else ()
    index = {}

    def summary(p):
        if p not in index:
            index[p] = _summary(page_view(p, document, pages), anchors, title_key)
        return index[p]

    pool = set(seeds)
    if suspect:
        pool.update(p for p in available if p <= 3 or p >= document["count"] - 2)
    for p in seeds:
        if p - 1 in available and (suspect or summary(p)["terms"] or not summary(p)["head"]):
            pool.add(p - 1)
    def score(p):
        v = summary(p)
        return (5 * v["head"] + 3 * v["title"] + 2 * v["terms"] +
                min(v["volume"], 1000) / 250 + 3 * (p == stated) + 1 * (p == parallel)
                + (0 if suspect else 6 * bool(v["hits"])), -p)

    start = max(pool, key=score)
    a = summary(start)
    if not a["volume"] and not a["head"] and not a["hits"]:
        return Window(tuple(sorted(set(prior) & set(available))), "")
    chosen = [start]
    for p in (start + 1, start + 2):
        if p not in available:
            break
        nxt = summary(p)
        last = summary(p - 1)
        if last["terms"] and not (nxt["hits"] or (nxt["terms"] and not nxt["head"] and nxt["volume"])):
            break
        if nxt["head"] and not nxt["hits"] and not nxt["terms"]:
            break
        if not (nxt["terms"] or nxt["hits"] or (nxt["volume"] and (
                p in seeds or start > document["count"] - 4 or
                (p + 1 in available and summary(p + 1)["terms"])))):
            break
        chosen.append(p)
    reason = ""
    group = [summary(p) for p in chosen]
    rich = sum(v["volume"] for v in group) >= 255
    closed = any(v["terms"] for v in group)
    if rich and (a["head"] or (a["title"] and closed)):
        if suspect and (closed or a["title"] or any(
            OPEN.search(s[:250]) for v in group for b in v["pieces"] for s in b["readings"].values()
        )):
            reason = "english_abstract_role" if current else "english_abstract_missing"
        elif current and any(v["hits"] for v in group) and (closed or start > document["count"] - 3):
            if any(_novel(b, current, title_key) for v in group for b in v["pieces"]):
                reason = "english_abstract_gap"
    return Window(tuple(chosen), reason, start)


def nominate(meta, document, pages, bundle, decisions, known, cap, limits):
    """Do not remove an existing task or change the classifier score."""
    row = decisions[FIELD]
    if bundle.info.get("missing") or bundle.info.get("upstream_abstain") or not limits.check_boundaries:
        return
    full = sum(d["send"] for d in decisions.values()) >= cap + limits.bonus
    if not row["send"] and not row["eligible"] and not (meta.get("title_en") or meta.get("keywords_en")):
        return
    window = find(meta, document, pages, bundle.info["observed"], row["pages"])
    if not window.pages or not (window.reason or row["send"]):
        return
    used = {p for d in decisions.values() if d["send"] for p in d["pages"]}
    schedule(window, row, used, known, full, limits)


def schedule(window, row, used, known, full, limits):
    """Keep the classifier's pages and reserve only a bounded resident summary window."""
    keep = set(row["pages"]) if row["send"] else set()
    additional = set(window.pages) - used
    # All summary pages are resident. A confirmed gap may have its own
    # ticket without displacing an earlier title, name or bibliography task.
    separate = (window.reason and limits.bonus and limits.page_budget > 0
                and len(window.pages) <= min(limits.abstract_pages, limits.page_budget + 1))
    if full and not row["send"] and not (separate and not additional):
        return
    over = len((used | additional) - known) > limits.page_budget
    if over and not separate:
        if not row["send"] or not keep:
            return
        additional = set()
    selected = set(window.pages) & (used | additional)
    if not selected:
        return
    if separate and (over or (full and not row["send"])):
        row["independent_abstract"] = True
    if not row["send"]:
        row.update(send=True, eligible=True, review_reason=window.reason)
    elif window.reason:
        row["evidence_reason"] = window.reason
    row.update(pages=sorted(keep | selected), summary_pages=sorted(selected))


def retry(prepared, meta, document, pages):
    """Isolate one English abstract on the caller's immutable article snapshot."""
    return retry_field(prepared, meta, document, pages, FIELD, find)


def retry_field(prepared, meta, document, pages, field, finder):
    """Reseal only the explicitly requested abstract against this article."""
    from .candidates.core import project

    require(not prepared.bundle.info.get("missing") and not prepared.bundle.info.get("upstream_abstain"),
            "upstream_abstain")
    require(prepared.article is None or meta.get("doc") == prepared.article, "different_document")
    if prepared.printed is not document and prepared.printed is not None:
        require(document.get("source") and document["source"] == prepared.printed.get("source"), "different_document")
    bundle = replace(prepared.bundle, original=project(meta))
    decisions = {f: dict(r, send=False) for f, r in prepared.decisions.items()}
    row = decisions[field]
    window = finder(meta, document, pages, bundle.info["observed"], row["pages"])
    keep = list(window.pages)
    if not keep and document["count"] <= 4:
        # An explicit retry of a short item may legitimately find no English
        # summary. The ordinary routing path never schedules a blind review.
        keep = sorted(bundle.info["observed"])
    require(keep, "no_english_page" if field == FIELD else "no_korean_page")
    sizes = dict(prepared.sizes)
    for p in keep:
        native = document["pages"].get(str(p))
        sizes[p] = (native.get("frame") or (native["width"], native["height"])) if native else (
            pages[p]["w"], pages[p]["h"]
        )
    row.update(send=True, pages=keep, summary_pages=keep, retry=True,
               previously_sent=prepared.decisions[field]["send"])
    return replace(prepared, bundle=bundle, decisions=decisions,
                   request=requests(bundle, decisions, document, pages), sizes=sizes, printed=document)
