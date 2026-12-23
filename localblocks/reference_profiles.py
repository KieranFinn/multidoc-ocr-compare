"""Verify the printed boundary between the last numbered sources and author profiles."""
from __future__ import annotations

from collections import defaultdict
import re

from .fieldgate.apply import key, single_change


_HEADING = re.compile(r"(?m)^[ \t]*저\s*자\s*(?:소\s*개|약\s*력)[ \t]*$")
_MEMBER = re.compile(r"(?m)^[ \t]*[가-힣][가-힣 \t]{1,9}\s*\([^()\n]{2,50}\)[ \t]*\[\s*(?:종신|정|준)회원\s*\]")
_NAME = re.compile(r"(?<!\S)[가-힣](?:[ \t]*[가-힣]){1,4}[ \t]*\([A-Za-z][A-Za-z, .'-]{2,48}\)\s*$")
_DATE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?=\s*(?:년|[.~-]|[∼～]))")
_TRAIL = re.compile(r"(?i)https?://|www\.|doi\.org|학위\s*논문|학술\s*대회|(?:^|\s)\[\d+\]|『|「|\bpp?\.\s*\d")
_NUMBER = re.compile(r"(?m)^\s*\[(\d{1,3})\]\s*")
_BULLETS = "-·•⋅ㆍ▪☑∙･"
_DATE_OR_NAME = re.compile(r"(?:19|20)\d\d(?:년|[.~∼～-])|회원|관심\s*분야|[가-힣]\s*\([A-Za-z]")
_ROLE = re.compile(r"대학교|대학원|대학|학과|교수|연구원|이사|회장|전공|센터장|선임|소장|관심분야|연구소|교사")


def _key(text):
    return key(text).replace("\u119e", "")


def _section(text):
    cut = _HEADING.search(text) or _MEMBER.search(text)
    if cut and "관심분야" in _key(text[cut.start():]):
        return cut.start()


class _Profile:
    """Only a native PDF section, confirmed by the OCR page, can prove a role."""

    def __init__(self, p, page, pdf):
        self.p = p
        self.tokens = ""
        self.blocks = []
        self.columns = {}
        text = pdf[p - 1].get_text("text", flags=0)
        self.books = text
        self.before = _key(text)
        boundary = _section(text)
        if boundary is None and "관심분야" in self.before:
            if (p <= 1 or _NUMBER.search(text) or len(_DATE.findall(text)) < 2
                    or _section(pdf[p - 2].get_text("text", flags=0)) is None):
                return
            boundary = 0
        view = page(p)
        page_width = view.get("w")
        for block in view["unified"]:
            if block.get("box") and page_width:
                self.columns[block["uid"]] = block["box"][0] > .47 * page_width
            for r in block.get("readings") or ():
                if r.get("ch") and r.get("text"):
                    self.blocks.append((r["ch"], block["uid"], r["text"], _key(r["text"])))
        if boundary is None or not any("관심분야" in t for _, _, _, t in self.blocks):
            return
        self.books = text[:boundary]
        self.before = _key(self.books)
        profile = text[boundary:]
        if _NUMBER.search(profile):
            return
        self.tokens = _key(profile)

    def sources(self, value):
        """Do not trust a mislocated reference UID as evidence of a biography."""
        votes = defaultdict(set)
        prev = {}
        for ch, uid, _, token in self.blocks:
            if not token:
                continue
            stream = (ch, self.columns.get(uid))
            if value in token:
                votes[ch].add(uid)
            elif stream in prev:
                other, prefix = prev[stream]
                if value not in prefix and value in prefix + token:
                    votes[ch].update((other, uid))
            prev[stream] = uid, token
        return votes

    def printed_match(self, value):
        # A name or degree may have a single OCR variant. Require the complete
        # date and an unambiguous native reading in the profile before voting.
        if value and value in self.tokens:
            return value
        if len(value) < 13 or not re.match(r"(?:19|20)\d\d", value):
            return
        matches = {self.tokens[m.start():m.start()+len(value)]
                   for m in re.finditer(re.escape(value[:5]), self.tokens)}
        matches = {v for v in matches if len(value) == len(v) and single_change(value, v)
                   and re.findall(r"\d+", value) == re.findall(r"\d+", v)}
        if len(matches) == 1:
            return matches.pop()

    def evidence(self, value):
        if not self.tokens or (len(value) < 6 and value != "관심분야") or value in self.before:
            return
        printed = self.printed_match(value)
        if not printed or printed in self.before:
            return
        votes = self.sources(printed)
        if len(votes) < 2 and len(printed) >= 16 and votes:
            # A second OCR may miss one letter in an English word.
            for ch, uid, _, text in self.blocks:
                i = text.find(printed[:8])
                if i < 0:
                    continue
                if single_change(printed, text[i:i+len(printed)]):
                    votes[ch].add(uid)
        if len(votes) >= 2:
            return dict(voices=sorted(votes), profile_uids=sorted(set.union(*votes.values())),
                        profile_page=self.p, profile_reading=printed)


def _separate(text, profile):
    """A year or a degree by itself is never sufficient."""
    token = _key(text)
    proof = profile.evidence(token)
    if proof or not re.match(r"(?:19|20)\d\d년", token):
        return proof
    # Some channels replace the last few Hangul characters with a Latin word.
    # Require the same source block to carry the full dated line and the variant.
    stem = re.fullmatch(r"([\d가-힣]{20,})[a-z]{2,6}", token)
    if stem:
        proof = profile.evidence(stem[1])
        if proof and set(proof["profile_uids"]) & set().union(*profile.sources(token).values()):
            return proof


def _prove_suffix(rest, zone):
    proof = None
    for line in rest.splitlines():
        for part in re.split(r"(?<=\s)(?=(?:19|20)\d\d년\s*[:：])", line):
            value = _key(part)
            if not value:
                continue
            half = len(value) // 2
            if half > 8 and value[:half] == value[half:]:
                value = value[:half]
            if not zone.printed_match(value):
                return
            if proof is None:
                proof = zone.evidence(value)
    return proof


def _keep_prefix(head, printed, profile, proof):
    """A URL can wrap at the very end of the last reference before the biography."""
    result = dict(after=head, **proof)
    m = re.search(r"https?://[^\s<>]+(?:\s+[^\s<>]+)+$", head)
    if m:
        url = re.sub(r"\s+", "", m[0])
        if re.sub(r"[ \t]*\r?\n[ \t]*", "", printed).endswith(url):
            exact = re.compile(r"(?<!\w)" + re.escape(url) + r"(?=\s|$)")
            votes = {ch for ch, _, text, _ in profile.blocks if exact.search(text)}
            if len(votes) >= 2:
                result.update(after=head[:m.start()] + url, url_voices=sorted(votes))
    return result


def _attached(row, profile, after):
    """Keep the exact existing citation, including URL punctuation."""
    raw = row["raw"]
    if len(raw) > 4000:
        return
    numbers = list(_NUMBER.finditer(profile.books))
    hits = [j for j, m in enumerate(numbers) if int(m[1]) == row["num"]]
    if len(hits) != 1:
        return
    j = hits[0]
    stop = len(profile.books) if j + 1 == len(numbers) else numbers[j+1].start()
    printed = profile.books[numbers[j].start():stop].strip()
    whole = _key(printed)
    if len(whole) < 15 or _key(raw) == whole:
        return
    for sep in re.finditer(r"\s+", raw):
        rest = raw[sep.end():].lstrip(_BULLETS + " ")
        if rest.startswith("www.kci.go.kr "):
            rest = rest[len("www.kci.go.kr "):].strip()
        if not rest or not (_DATE.match(rest) or _NAME.match(rest.splitlines()[0])
                            or re.match(r"\[?(?:종신|정|준)회원", rest)):
            continue
        if _TRAIL.search(rest):
            continue
        head = raw[:sep.start()].rstrip(_BULLETS[1:] + " \n\t")
        value = _key(head)
        if len(value) < 15:
            continue
        if not whole.startswith(value):
            if not (len(value) >= 40 and _NAME.fullmatch(rest) and single_change(whole, value)):
                continue
        printed_tail = whole[len(value):] if whole.startswith(value) else ""
        sources = profile.sources(value)
        if not sources:
            continue
        if len(sources) < 2 and (not single_change(whole, value) or len(profile.sources(whole)) < 2):
            continue
        zone = profile
        proof = _prove_suffix(rest, zone) if zone.tokens else None
        if not proof:
            zone = after()
            proof = _prove_suffix(rest, zone) if zone and zone.tokens else None
        if proof:
            if not printed_tail:
                return _keep_prefix(head, printed, profile, proof)
            # Never lose a continuation which belongs to the numbered item.
            candidates = defaultdict(set)
            for ch, uid, reading, _ in profile.blocks:
                part = ""
                for line in reading.splitlines()[:12]:
                    part = (part + " " + line.strip()).strip()
                    if _key(part) == printed_tail:
                        candidates[uid, part].add(ch)
                        break
                    if not printed_tail.startswith(_key(part)):
                        break
            for (uid, t), channels in candidates.items():
                if len(channels) >= 2 and _key(head + " " + t) == whole:
                    return dict(after=head + " " + t, continuation_uid=uid, continuation=t,
                                continuation_voices=sorted(channels), **proof)


def changes(rows, page, pdf):
    from .reference_numbers import _number
    if not all(r.get("page") and r.get("raw") and r.get("uid") for r in rows):
        return []
    last = max((i for i, r in enumerate(rows) if r.get("num") and r.get("style") != "footnote"
                and _number(r["raw"]) == r["num"]), default=-1)
    if last < 0:
        return []

    def event(i, action, reason, **details):
        r = rows[i]
        return dict(index=i, page=r["page"], uid=r["uid"], action=action, reason=reason,
                    before=r["raw"], **details)

    updates = {}
    inspect(rows, last, page, pdf, updates, event)
    if updates:
        printed = _printed_order(rows, updates, pdf)
        if printed:
            updates[min(updates)]["printed_order"] = printed
    return [updates[i] for i in sorted(updates)]


def _printed_order(rows, updates, pdf):
    """After removing profile fragments, reorder a complete permutation only."""
    kept = [r for j, r in enumerate(rows) if updates.get(j, {}).get("action") != "drop"]
    order = [r.get("num") for r in kept]
    expected = list(range(1, len(kept) + 1))
    if not all(order) or order == expected or sorted(order) != expected:
        return
    for r in kept:
        m = _NUMBER.match(r["raw"])
        if (not m or int(m[1]) != r["num"] or r.get("style") == "footnote"
                or not 1 <= r["page"] <= len(pdf)):
            return
    pages = sorted({r["page"] for r in kept})
    if pages[-1] - pages[0] + 1 != len(pages):
        return
    printed = [(int(m[1]), p) for p in pages
               for m in _NUMBER.finditer(pdf[p-1].get_text("text", flags=0))]
    if printed == sorted((r["num"], r["page"]) for r in kept):
        return [n for n, _ in printed]


def inspect(rows, last, page, pdf, updates, event):
    """Exclude verified profile rows only after the numbered bibliography."""
    cache = {}

    def get(p):
        if not 1 <= p <= len(pdf):
            return None
        if p not in cache:
            cache[p] = _Profile(p, page, pdf)
        return cache[p]

    for i in range(last, len(rows)):
        r = rows[i]
        if i in updates or r.get("style") == "footnote" or r["page"] < rows[last]["page"]:
            continue
        p, raw = r["page"], r["raw"]
        if i == last:
            if (not re.match(r"^\s*\[\d+\]", raw) or not re.search("[가-힣]", raw)
                    or not _DATE_OR_NAME.search(raw) or not get(p)):
                continue
            change = _attached(r, get(p), lambda: get(p + 1))
            if change:
                if p != change["profile_page"]:
                    change["pages"] = [p, change["profile_page"]]
                operation = "replace" if "continuation" in change or "url_voices" in change else "trim"
                updates[i] = event(i, operation, "profile_suffix", **change)
                if "continuation" in change:
                    tail = _key(change["continuation"])
                    copies = [j for j, a in enumerate(rows) if a.get("num") is None
                              and a.get("style") != "footnote" and a["page"] == p
                              and a["uid"] == change["continuation_uid"] and _key(a["raw"]) == tail]
                    if len(tail) >= 15 and len(copies) == 1 and get(p).before.count(tail) == 1:
                        updates[copies[0]] = event(copies[0], "drop", "profile_continuation",
                                                   peer=i, voices=change["continuation_voices"])
        elif r.get("num") is None and 4 <= len(raw) <= 230 and not _TRAIL.search(raw):
            token = _key(raw)
            if not (re.match(r"(?:19|20)\d\d", token) or _ROLE.search(token) or _NAME.fullmatch(raw)):
                continue
            if not get(p):
                continue
            proof = _separate(raw, get(p))
            if proof:
                updates[i] = event(i, "drop", "profile_row", **proof)
