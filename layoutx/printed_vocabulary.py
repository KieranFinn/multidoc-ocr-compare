"""Reconstruct bounded vocabulary bands without moving bilingual terms between lists."""

import itertools
import re
import unicodedata
from collections import defaultdict

VERSION = "printed_vocabulary_v1"
RULES = (
    "local_term_band",
    "bilingual_term_bands",
    "term_transcription",
    "english_term_band",
    "continued_subject_terms",
)
_LABEL = re.compile(
    r"(?i)(?P<open>\[|【|〈|<|■)?[ \t]*(?P<label>주[ \t]*제[ \t]*어|주요[ \t]*(?:어|용어)|"
    r"핵심[ \t]*(?:어|용어)|키워드|중심[ \t]*(?:어|단어)|key[ \t]*words?)\b"
    r"(?P<post>[ \t]*(?:[〉>]|[:：])[ \t]*|[ \t]+|$)"
)
_BOUNDARY = re.compile(
    r"(?i)^(?:[*†‡※]|https?://|www\.|copyright\b|[©ⓒ]|[ⅠⅡI1]\.\s*|[-–]\s*\d+\s*[-–]$|"
    r"\d{1,4}$|(?:접수|논문|게재|수정|투고)\s*(?:투고|신청|제출|접수|일)|introduction$|"
    r"received\b|corresponding\s+author)"
)
_NOISE = re.compile(
    r"[\x00-\x1F\ue000-\uf8ff\U000f0000-\U0010ffff\ufffd@#{}]|https?:|www\.|<[/!]|\.\s+[가-힣A-Z]"
)
_KOREAN = re.compile("[가-힣]")
_CONTAMINATED = re.compile(
    r"(?i)original work is properly cited|"
    r"주제어\s*[:：]|^(?:키워드|keywords?)\s*[:：]|중심\s*단어\s*[:：]|\bkeywords?\s*[:：]"
)


def compact(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s or "").casefold() if c.isalnum())


def split_list(text):
    if not 8 <= len(text) <= 435 or _NOISE.search(text) or text.endswith((",", ";")):
        return
    stack = []
    commas = []
    semis = []
    pairs = {"(": ")", "[": "]", "（": "）", "〈": "〉", "<": ">"}
    for i, c in enumerate(text):
        if c in pairs:
            stack.append(pairs[c])
        elif c in pairs.values():
            if not stack or c != stack.pop():
                return
        elif not stack and c == ",":
            commas.append(i)
        elif not stack and c == ";":
            semis.append(i)
    if stack:
        return
    delimiters = [-1, *(semis or commas), len(text)]
    items = [text[a + 1 : b].strip() for a, b in itertools.pairwise(delimiters)]
    if (
        not 3 <= len(items) <= 14
        or len({compact(s) for s in items}) != len(items)
        or not all(1 <= len(s) <= 105 and compact(s) for s in items)
    ):
        return
    return items


def support(rows, label, text):
    """Allow split label cells only when the complete cell has independent support."""
    target, head = compact(text), compact(label)
    by_channel = defaultdict(list)
    for unit in rows:
        for reading in unit.get("readings") or []:
            if reading.get("ch") and reading.get("text"):
                by_channel[reading["ch"]].append((unit.get("uid"), compact(reading["text"])))
    result = {}
    for ch, entries in by_channel.items():
        joined = "".join(s for _, s in entries)
        if head + target in joined or (
            any(s == head for _, s in entries) and any(s == target for _, s in entries)
        ):
            result[ch] = [uid for uid, s in entries if head in s or target[:12] in s or target[-12:] in s]
    return result


def band(lines, i, match, previous=()):
    opener = match["open"]
    right = {"[": "]", "【": "】"}.get(opener)
    tail = lines[i][match.end() :].strip()
    if not (
        opener
        or match["post"].strip()
        or match["label"].lower().startswith("key")
        or compact(match["label"]) == "주제어"
    ):
        return
    if lines[i][: match.start()].strip() and not lines[i][: match.start()].strip().endswith((".", "다.", "다")):
        return
    if tail.startswith(("키워드:", "키워드 :")):
        tail = tail.split(":", 1)[1].strip()
    parts = [tail] if tail else []
    stop = None
    for nxt in [*lines[i + 1 : i + 5], ""]:
        if right and parts and parts[-1].endswith(right):
            parts[-1] = parts[-1][:-1]
            stop = right
            break
        if not nxt:
            if i + 5 <= len(lines) or right:
                return
            stop = "page_end"
            break
        if (
            not right
            and (
                _BOUNDARY.search(nxt)
                or _LABEL.match(nxt)
                or (
                    compact(match["label"]) == "중심단어"
                    and re.match(r"^(?:[A-Z][a-z-]+ ){1,3}[A-Z][a-z-]+, [A-Z]", nxt)
                )
            )
        ) or (
            opener == "■"
            and parts
            and _KOREAN.search(parts[0])
            and re.match(r"^[A-Z][a-z]+ ", nxt)
            and "," not in nxt
            and len(nxt) > 30
        ):
            stop = nxt[:55]
            break
        if right and parts and right in parts[-1]:
            return
        parts.append(nxt)
    if not stop or not parts or len(parts) > 4 or (right and stop != right):
        return
    body = " ".join(parts).strip()
    if re.search(r"[\U000f0000-\U0010ffff]", body) and previous:
        raw_items = body.split(",")
        if len(raw_items) != len(previous):
            return
        # Keep the verified, already decoded title brackets. Never guess a
        # private glyph, or carry different lexical data into the cell.
        for j, (s, prior) in enumerate(zip(raw_items, previous)):
            if (
                re.fullmatch(r"\s*[\U000f0000-\U0010ffff].+[\U000f0000-\U0010ffff]\s*", s)
                and re.fullmatch(r"『[^『』]+』", prior)
                and compact(s) == compact(prior)
            ):
                raw_items[j] = prior
        body = ",".join(raw_items)
    items = split_list(body)
    if items:
        return items, body, stop


def _column_terms(lines, rows):
    # A left column ends after a qualifier comma. The right column starts
    # with the rest of that term, beyond the intervening contact footnote.
    for i, line in enumerate(lines):
        m = re.match(r"(?i)^Key\s*words:\s*(.+,)$", line)
        if not m or m[1].count(";") < 2:
            continue
        left = m[1]
        rest = lines[i + 1 :]
        if len(rest) < 6 or not any(s.startswith("Received:") for s in rest):
            continue
        contacts = [j for j, s in enumerate(rest) if re.match(r"(?i)^E-?mail:\s*\S+@\S+", s)]
        if len(contacts) != 1:
            continue
        right = rest[contacts[0] + 1 :]
        if (
            not 1 <= len(right) <= 3
            or not re.match(r"^[A-Z][a-z-]+;", right[0])
            or not all(s.endswith((";", ",")) for s in right[:-1])
        ):
            continue
        rtext = " ".join(right)
        body = left + " " + rtext
        items = split_list(body)
        if not items or len(items) < 5 or _KOREAN.search(body) or len(re.findall(r";", rtext)) < 2:
            continue
        channels = support(rows, "keywords", left)
        other = support(rows, "", rtext)
        if len(channels.keys() & other.keys()) >= 2 and any(
            compact(u.get("main_text")) == compact(rtext) for u in rows
        ):
            yield (
                items,
                {
                    "label": "Key words",
                    "source": body,
                    "parts": [left, rtext],
                    "channels": channels,
                    "continuation": other,
                    "end": "page_end",
                },
            )


def find_bands(pages, units, previous=()):
    found = defaultdict(list)
    for p, t in sorted(pages.items()):
        lines = [s.strip() for s in t.splitlines() if s.strip()]
        for i, line in enumerate(lines):
            m = _LABEL.search(line)
            if not m:
                continue
            parsed = band(lines, i, m, previous)
            if not parsed:
                continue
            items, body, stop = parsed
            if _LABEL.search(body):
                continue
            local = sum(bool(_KOREAN.search(s)) for s in items)
            if local >= max(2, len(items) // 2):
                field = "keywords"
            elif local == 0 and m["label"][0].lower() == "k" and all(re.search("[A-Za-z]", s) for s in items):
                field = "keywords_en"
            else:
                continue
            records = units(p)
            printed = m["label"]
            if re.match(r"키워드\s*:", line[m.end() :]):
                printed += "키워드"
            proof = support(records, printed, body)
            # Separated labels and spelling disputes require a full PDF cell,
            # one complete OCR reading and a separate reading of the context.
            partial = {}
            if len(proof) < 2 and field == "keywords":
                keys = [compact(x) for x in items]
                for ix, u in enumerate(records):
                    for r in u.get("readings") or []:
                        ch = r.get("ch")
                        if not ch or ch in proof:
                            continue
                        value = compact(r.get("text"))
                        if compact(body) in value:
                            proof[ch] = [u.get("uid")]
                            partial.pop(ch, None)
                        elif compact(printed) in value and sum(k in value for k in keys) >= max(
                            2, len(keys) - 1 - int(len(keys) >= 7)
                        ):
                            partial[ch] = [u.get("uid")]
                        elif value == compact(printed) and len(keys) >= 4:
                            near = [
                                x
                                for x in records[max(0, ix - 1) : ix + 2]
                                if any(
                                    y.get("ch") == ch
                                    and (
                                        "".join(keys[1:]) in compact(y.get("text"))
                                        or "".join(keys[:-1]) in compact(y.get("text"))
                                    )
                                    for y in x.get("readings") or []
                                )
                            ]
                            if len(near) == 1:
                                partial[ch] = [u.get("uid"), near[0].get("uid")]
            if len(proof) >= 2 or (proof and partial and len(items) >= 3):
                for j, s in enumerate(items):
                    # Preserve a word continuing over a line break when two
                    # readings show the entire term without that space.
                    if re.search(r"[가-힣] [가-힣]", s) and len(s.split(" ")[0]) == 1:
                        joined = s.replace(" ", "", 1)
                        if (
                            len(
                                {
                                    r.get("ch")
                                    for u in records
                                    for r in u.get("readings") or []
                                    if joined in (r.get("text") or "")
                                }
                            )
                            >= 2
                        ):
                            items[j] = joined
                found[field].append(
                    (
                        items,
                        p,
                        {
                            "label": m[0].strip(),
                            "source": body,
                            "end": stop,
                            "channels": proof,
                            "adjacent": partial,
                        },
                    )
                )
    return {k: values[0] for k, values in found.items() if len(values) == 1}


def near_transcription(old, new):
    if len(old) != len(new) or len(old) < 3:
        return False
    changed = [(compact(a), compact(b)) for a, b in zip(old, new) if compact(a) != compact(b)]
    return (
        len(changed) == 1
        and len(changed[0][0]) == len(changed[0][1])
        and (sum(a != b for a, b in zip(*changed[0])) == 1 or (len(old) >= 5 and len(changed[0][0]) == 2))
    )


def reconcile(meta, pages, units, offer, disabled):
    if not units or all(r in disabled for r in RULES):
        return
    primary = meta.get("keywords") or []
    english = meta.get("keywords_en") or []
    if not all(isinstance(s, str) for s in [*primary, *english]):
        return
    bands = find_bands(pages, units, primary)
    if "continued_subject_terms" not in disabled and english and primary == english and pages.get(1):
        parts = list(_column_terms([s.strip() for s in pages[1].splitlines() if s.strip()], units(1)))
        if len(parts) == 1:
            items, detail = parts[0]
            if items[:2] == english[:2] and len(english) >= 4 and english[-1].endswith("-"):
                for field in ("keywords_en", "keywords"):
                    offer("continued_subject_terms", field, list(items), 1, detail)
    for field, (items, p, detail) in bands.items():
        old = primary if field == "keywords" else english
        if old == items:
            continue
        source = " ".join(old)
        oldkey = compact(source)
        newkey = compact(detail["source"])
        paired = len(bands) == 2
        contaminated = bool(_CONTAMINATED.search(source))
        rule = None
        if field == "keywords":
            duplicate = bool(old and old == english and not _KOREAN.search(source))
            mixed = (
                paired
                and len(old) > len(items)
                and oldkey.startswith(newkey)
                and oldkey.endswith(compact(bands["keywords_en"][2]["source"]))
            )
            if not old or duplicate:
                rule = "local_term_band"
            elif (
                mixed
                or contaminated
                or (
                    old == english
                    and paired
                    and len(source) > 100
                    and len(items) >= 4
                    and len(detail["channels"]) >= 2
                )
                or (
                    len(old) <= 2
                    and len(source) > 20
                    and oldkey not in newkey
                    and len(items) >= 4
                    and paired
                    and len(detail["channels"]) >= 2
                    and all(compact(term) not in newkey for term in old)
                )
            ):
                rule = "bilingual_term_bands"
            elif near_transcription(old, items) or (
                oldkey == newkey
                and (
                    source.endswith("]")
                    or (
                        len(old) == len(items) + 1
                        and any(a + " " + b in items for a, b in itertools.pairwise(old))
                    )
                )
            ):
                rule = "term_transcription"
        elif (
            not old
            or (paired and (_KOREAN.search(source) or contaminated))
            or (oldkey == newkey and source.endswith("】"))
        ):
            rule = "english_term_band"
        if rule and rule not in disabled:
            if (
                rule in ("term_transcription", "english_term_band")
                and oldkey == newkey
                and len(items) == len(old)
                and source.endswith(("]", "】"))
            ):
                items = [*old[:-1], old[-1][:-1].rstrip()]
            offer(rule, field, items, p, detail)
