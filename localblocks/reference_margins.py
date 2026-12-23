"""Prove a repeated printed footer or a repeated run of reference rows."""
from __future__ import annotations

import re
from collections import Counter
from .fieldgate.apply import key, plain

_RUN = re.compile(
    r"(?P<left>\d{1,4})?(?P<title>[가-힣a-z][가-힣a-z0-9]{2,42}제\d{1,3}권제\d{1,3}호"
    r"(?:19|20)\d\d년(?:1[0-2]|0?[1-9])월)(?P<right>\d{1,4})?")


def _margin(pg):
    if pg.rotation or not pg.rect.height:
        return set()
    h = pg.rect.height
    bands = []
    for x, y, r, b, text, _, kind in pg.get_text("blocks"):
        if not kind and (y >= h * .87 or b <= h * .1) and text.strip():
            bands.append((y/h, x, key(text)))
    lines = {s for _, _, s in bands}
    for y, _, _ in bands:
        lines.add("".join(s for v, _, s in sorted(bands, key=lambda u: u[1]) if abs(v-y) < .009))
    return lines


def _contains(margin, title, number):
    folio = str(number)
    return title + folio in margin or folio + title in margin


def _folio(text, pg, pdf, margins):
    """Require a second printed occurrence and a matching physical page step."""
    match = _RUN.fullmatch(key(text))
    if not match or bool(match["left"]) == bool(match["right"]):
        return
    number = int(match["left"] or match["right"])
    title = match["title"]

    def verified(p):
        if not 1 <= p <= len(pdf):
            return False
        if p not in margins:
            margins[p] = _margin(pdf[p-1])
        return _contains(margins[p], title, number + p - pg)

    if verified(pg):
        for other in (pg-1, pg+1, pg-2, pg+2):
            if verified(other):
                return dict(peer_page=other, folio=number, peer_folio=number + other - pg)


def _repeated_prefix(rows, i, page, pdf):
    """Keep only a printed head when the entire remaining text is already present."""
    item = rows[i]
    if len(item["raw"]) < 600 or i + 3 >= len(rows):
        return
    p = item["page"]
    following = rows[i+1]
    if (following["page"], following["uid"]) != (p, item["uid"]):
        return
    token = key(following["raw"])
    if len(token) < 22:
        return
    text = plain(item["raw"])
    value = key(text)
    if value.count(token) != 1:
        return
    at = value.index(token)
    if not 18 <= at <= 440:
        return
    repeated = value[at:]
    run = ""
    end = i
    for j in range(i + 1, len(rows)):
        row = rows[j]
        if (row["page"], row["uid"]) != (p, item["uid"]):
            break
        run += key(row["raw"])
        end = j
        if len(run) >= len(repeated):
            break
    if not run.startswith(repeated) or end < i + 3:
        return
    u = next((b for b in page(p)["unified"] if b["uid"] == item["uid"]), None)
    if not u:
        return
    head = value[:at]
    # A digit can be the last page number of the preceding newspaper citation.
    # Omit it only if the previous row owns it and both PDF and OCR show a clean head.
    serial = str(item.get("num") or "")
    clear = bool(serial and head.startswith(serial) and i and key(rows[i-1]["raw"]).endswith(serial))
    if clear:
        head = head[len(serial):]
    printed = key(pdf[p-1].get_text("text", flags=0))
    if head + token[:18] not in printed:
        return
    if clear and key(rows[i-1]["raw"])[-14:] + head not in printed:
        return
    candidates = []
    votes = set()
    for reading in u.get("readings") or []:
        body = reading.get("text") or ""
        for line in body.splitlines():
            if key(line) == head and re.search(r"(?:19|20)\d{2}", line):
                candidates.append(line.strip())
                votes.add(reading.get("ch"))
    if len(votes) < 2:
        return
    return dict(action="trim", reason="repeated_rows", after=Counter(candidates).most_common(1)[0][0],
                clear_number=clear, through=end)


def changes(rows, page, pdf):
    margins = {}
    for i, row in enumerate(rows):
        raw = row.get("raw") or ""
        p = row.get("page")
        if not p or not 1 <= p <= len(pdf) or row.get("style") == "footnote":
            continue
        event = None
        if "권" in raw and "호" in raw and "월" in raw and len(raw) <= 130:
            data = _folio(raw, p, pdf, margins)
            if data:
                event = dict(action="drop", reason="running_folio", **data)
        if not event and len(raw) >= 600:
            event = _repeated_prefix(rows, i, page, pdf)
        if event:
            yield dict(event, index=i, page=p, uid=row.get("uid"), before=raw)
