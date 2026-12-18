"""Use both sides of a page break to recognize the remainder of a printed abstract."""

from copy import deepcopy
from statistics import median

from .paragraphs import END, KEY, bands, compact
from .regions import JUNK, UNREADABLE, language, letters, page_view


def complete_tail(doc, m):
    """Follow only an established terminal abstract into a single adjacent body block.
    A running heading must name this article. Reject new sections, addresses and lists.
    """
    old = m.get("abstract_en") or {}
    content = old.get("value") or ""
    if len(content) < 280:
        return
    n = doc["count"]
    if n < 4 or not n - 2 <= int(old.get("page") or 0) < n:
        return
    if not {str(n - 1), str(n)}.issubset(doc["pages"]):
        return
    before, final = page_view(doc, n - 1), page_view(doc, n)
    if before.rotation or final.rotation:
        return
    title = letters((m.get("title") or {}).get("value"))
    if len(title) < 7:
        return
    earlier = bands(before)
    ending = [
        i
        for i, b in enumerate(earlier)
        if len(b.key) >= 14 and b.supported and letters(content).endswith(b.key)
    ]
    if len(ending) != 1:
        return
    k = ending[0]
    if k < 3 or earlier[k].y < before.height * 0.64:
        return
    last = earlier[k - 2 : k + 1]
    if not letters(content).endswith("".join(t.key for t in last)):
        return
    if any(KEY.match(b.text) or not b.margin and b.pt > 0.92 * last[-1].pt for b in earlier[k + 1 :]):
        return
    if not any(b.key in ("abstract", "summary") for b in earlier[: k - 2]):
        return
    stream = bands(final)
    if not stream or title not in stream[0].key or stream[0].y > 0.14 * final.height:
        return
    body = [b for b in stream[1:] if not b.margin]
    if not 4 <= len(body) <= 45 or body[0].y > 0.27 * final.height or not END.search(body[-1].text):
        return
    if any(
        (
            not b.supported
            or any(x.head for x in b.rows)
            or len(b.rows) != 1
            or not 0.95 <= b.pt / last[-1].pt <= 1.05
            or KEY.match(b.text)
            or b.text.startswith(("*", "†", "[", "("))
        )
        for b in body
    ):
        return
    if not all(b.narrative() for b in body[:2]):
        return
    step = median([v.y - u.y for u, v in zip(last, last[1:])])
    if step <= 0 or any(not 0.83 * step <= v.y - u.y <= 1.6 * step for u, v in zip(body, body[1:])):
        return
    left = min(t.rows[0].x for t in last)
    if any(abs(b.rows[0].x - left) > 1.5 * last[-1].pt for b in body):
        return
    text = compact(" ".join(b.text for b in body))
    if (
        language(text) != "lat"
        or letters(text)[:30] in letters(content)
        or JUNK.search(text)
        or UNREADABLE.search(text)
    ):
        return
    # Independent OCR channels must contain the entire block, including the last word.
    votes = {
        ch: u["uid"]
        for u in final.blocks.values()
        if u["kind"] == "Text"
        for ch, t in u["votes"]
        if letters(t) == letters(text)
    }
    if len(votes) < 2:
        return
    following = [r for b in body for r in b.rows]
    ev = dict(
        page=n,
        boundary="continued_body",
        prior=[x.evidence() for x in last],
        running=stream[0].evidence(),
        votes=votes,
        rows=[r.evidence() for r in following],
        edge=[last[-1].evidence(), body[0].evidence()],
    )
    after = deepcopy(old)
    after["value"] = compact(content + " " + text)
    after.setdefault("evidence", {})["continuation"] = dict(
        page=n,
        rows=[x.id for x in following],
        box=final.coordinate(following),
        channels=sorted(votes),
    )
    return dict(
        before=old, after=after, evidence=ev, switch="body_continuation", reason="continued_body"
    )
