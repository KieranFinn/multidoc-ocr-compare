"""Propose reversible, evidence-bound actions for a reference review.

This module has no access to reports or previous model outputs. The checks
in fieldgate.apply still have the final say, including the peer and URL guards.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from difflib import SequenceMatcher
import re

from .apply import key, plain, single_change
from .risk import ordinal

CAREER = re.compile(r"(?:19|20)\d\d년\s*\d{1,2}월(?:[~～]\s*현재)?\s*[:：]")
SECOND = re.compile(r"https?://\S+\s+(?P<start>[A-Z][\w’'-]+,\s*[A-Z]\..{0,35}?\((?:19|20)\d\d[a-z]?\))")
WEB_ROW = re.compile(r"\n[^\n]{1,45}\s+https?://", re.I)
OPEN_TAIL = re.compile(r"(?:\d\)?\s*[:：]|\b(?:the|journal of|review of)\*?)\s*$", re.I)
_YEAR = re.compile(r"(?:19|20)\d\d")
_DEGREE = re.compile(r"학사|석사|박사|교수|재직|학과")
_LINK = re.compile(r"https?://\S+", re.I)


def _replacement(raw, candidate):
    """Change the differing letters only. Preserve the original spaces and punctuation."""
    old, new = key(raw), key(candidate)
    if min(len(old), len(new)) < 15 or max(len(old), len(new)) > 700 or old == new:
        return
    if re.findall(r"\d+", old) != re.findall(r"\d+", new):
        return
    # An OCR alternative can contain a neighbouring entry. Never accept that as spelling.
    changes = [s[1:] for s in SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
               if s[0] != "equal"]
    if len(changes) > 2 or sum(max(b - a, d - c) for a, b, c, d in changes) > 5:
        return
    positions = [i for i, ch in enumerate(raw) if ch.isalnum()]
    if "".join(raw[i] for i in positions).casefold() != old:
        return
    value = raw
    for a, b, c, d in reversed(changes):
        if (not a and not b) or a == len(old):
            return
        left = positions[a]
        right = positions[b-1]+1 if b > a else left
        letters = new[c:d]
        if (not re.fullmatch(r"[가-힣一-鿿]*", letters)
                or not re.fullmatch(r"[a-zA-Z가-힣一-鿿]*", raw[left:right])
                or not re.search(r"[가-힣一-鿿]", value[max(0, left-1):right+1] + letters)
                or any(u.start() <= left <= u.end() for u in _LINK.finditer(raw))):
            return
        value = value[:left] + letters + value[right:]
    if key(value) == new:
        return value


def _spelling(text, group, sources):
    if not group or len(group.choices) < 2 or len(text) > 700:
        return
    old = key(text)
    if sum(weight for _, _, weight, s in sources if old in s) > 1:
        return
    options = {}
    for choice in group.choices:
        if "entry_reading" not in choice.methods:
            continue
        new = _replacement(text, choice.value())
        if not new:
            continue
        token = key(new)
        support = {k: w for k, _, w, s in sources if token in s}
        if sum(support.values()) < 2:
            # A distant typo elsewhere in the same line need not suppress a
            # locally corroborated change. Keep one exact full-length witness.
            if not support or len(old) != len(token) or not single_change(old, token):
                continue
            i = next(j for j in range(len(old)) if old[j] != token[j])
            window = token[max(i - 8, 0):i + 9]
            support.update({k: w for k, _, w, s in sources if window in s})
        if sum(support.values()) >= 2:
            options[new] = list(support)
    if len(options) == 1:
        value, via = next(iter(options.items()))
        return dict(op="set", value=value, via=via, reason="两路异读")


def _interior(text, sources):
    """Recover a short missing phrase only between two matching text anchors."""
    text = plain(text)
    hole = re.search(r"\b(?:the|of|and|an|for|with)\s+(?=\.\s)", text, re.I)
    if not hole:
        return
    head, tail = text[:hole.end()].rstrip(), text[hole.end():]
    left = re.findall(r"[A-Za-z]+", head)[-4:]
    right = re.findall(r"[A-Za-z]+", tail)[:3]
    if len(left) < 4 or len(right) < 3:
        return
    pattern = re.compile(r"\b" + r"\s+".join(left) + r"\s+([A-Za-z][A-Za-z &'-]{1,65})"
                         + r"\.\s+" + r"\s+".join(right) + r"\b", re.I)
    offers = defaultdict(dict)
    for k, body, weight, norm in sources:
        matches = pattern.findall(plain(body).replace("*", ""))
        if len(matches) == 1:
            value = head + " " + " ".join(matches[0].split()) + tail
            offers[value][k] = (weight, key(value) in norm)
    strong = [(s, ids) for s, ids in offers.items() if sum(w for w, _ in ids.values()) >= 2
              and any(exact for _, exact in ids.values())]
    if len(strong) == 1:
        value, ids = strong[0]
        return dict(op="set", value=value, via=list(ids), reason="两路支持的句中缺词")


def _continued(row, following, sources, next_sources):
    """Read through a page break only up to the next previously anchored entry."""
    raw = row["text"]
    if (not following or not OPEN_TAIL.search(raw)
            or following["page"] != row["page"] + 1 or len(key(following["text"])) < 18):
        return
    left = next((k for k, _, _, s in sources if s.endswith(key(raw))), None)
    if not left:
        return
    start = key(following["text"])[:18]
    proposals = defaultdict(list)
    for k, body, w, _ in next_sources:
        lines = body.strip().splitlines()
        pos = next((i for i, line in enumerate(lines) if key(line).startswith(start)), None)
        if not pos or pos > 4:
            continue
        tail = " ".join(lines[:pos]).strip()
        if (4 <= len(key(tail)) <= 130 and re.search(r"\d\s*[-–‐]\s*\d", tail)
                and not re.search(r"(?i)https?://|received|accepted|심사일|게재일", tail)):
            proposals[key(tail)].append((k, tail, w))
    choices = [opts for opts in proposals.values() if sum(it[2] for it in opts) >= 2]
    if len(choices) == 1:
        group = choices[0]
        return dict(op="set", value=raw.rstrip() + " " + group[0][1], via=[left, group[0][0]],
                    reason="跨页续至下一条之前")


def _joined(text, all_keys, sources):
    """Split two independently dated entries, unless the second is already present."""
    match = SECOND.search(text)
    web = WEB_ROW.search(text) if text.count("http") == 2 else None
    if not match and not web:
        return
    cut = match.start("start") if match else web.start()
    first, last = text[:cut].strip(), text[cut:].strip()
    if (len(text) > 700 or not _YEAR.search(first) or not _YEAR.search(last) or min(len(key(first)), len(key(last))) < 20
            or key(first) in all_keys):
        return
    if web and not match and not re.match(r"^[가-힣a-zA-Z]", last):
        return
    ids = [i for i, _, w, s in sources if key(text) in s]
    if not ids:
        return
    if key(last) in all_keys:
        return dict(op="set", value=first, via=ids, reason="去掉书目中已有的后半条")
    if not any(key(last) in k for k in all_keys if k != key(text)):
        return dict(op="split", value=[first, last], via=ids, reason="核实两条独立出处")


def career_prefix(text):
    marks = list(CAREER.finditer(text))
    if len(marks) < 2:
        return
    prefix, tail = text[:marks[0].start()].rstrip(), text[marks[0].start():]
    if (len(prefix) > 28 and _YEAR.search(prefix) and len(_DEGREE.findall(tail)) >= 2
            and not _LINK.search(tail)):
        return prefix


def _career(text, sources):
    prefix = career_prefix(text)
    if prefix:
        ids = [i for i, _, _, s in sources if key(prefix) in s]
        if ids:
            return dict(op="set", value=prefix, via=ids, reason="保留书目，去掉末尾履历")


def _peer_option(i, visible, keys, peers, source):
    term = keys[i]
    if ordinal(visible[i]["text"]) is not None or len(term) < 18:
        return
    # A giant OCR block may contain many separate complete rows. It cannot
    # stand in for any of them. Require a unique prefix and its continuation.
    fragments = [j for j, v in keys.items() if j != i and v.startswith(term)
                 and len(term) + 12 <= len(v) <= 600 and abs(i-j) == 1]
    peer = peers.get(i)
    if peer is None and len(fragments) == 1:
        peer = fragments[0]
    if peer is None:
        peer = next((j for j, v in keys.items() if v == term and j < i), None)
    if peer is None and i-1 in visible and visible[i-1]["uid"] == visible[i]["uid"]:
        if (len(term) >= 50 and single_change(keys[i-1], term)
                and re.findall(r"\d+", keys[i-1]) == re.findall(r"\d+", term)):
            peer = i-1
    if peer not in visible or ordinal(visible[peer]["text"]) is not None:
        return
    left = next((k for k, _, _, s in source(visible[i]) if term in s), None)
    if not left:
        return
    right = next((k for k, _, _, s in source(visible[peer]) if keys[peer] in s), None)
    if not right and peer in fragments:
        other = visible.get(max(i, peer) + 1)
        if other and visible[peer]["uid"] == visible[i]["uid"]:
            continuation = keys[peer][len(term):]
            right = next((k for k, _, _, s in source(other) if s.startswith(continuation)), None)
    if right:
        op = "fragment" if peer in fragments else "duplicate"
        return dict(op=op, peer=peer, via=list(dict.fromkeys([left, right])),
                    reason="核实保留项是否已包含本条")


def suggestions(bundle, rows, targets, readings, peers):
    """Build at most one local option per checked index. Never select it here."""
    visible = {r["index"]: r for r in rows}
    entries = {g.at: g for g in bundle.local if g.kind == "entry" and g.at in visible}
    all_keys = Counter(key(s) for s in bundle.original["REFERENCE"])
    keys = {i: key(r["text"]) for i, r in visible.items()}
    cache = {}

    def source(r):
        if not r:
            return []
        ref = r["page"], r["uid"]
        if ref not in cache:
            cache[ref] = [(tag, text, len(ch.split("+")), key(text)) for tag, ch, text in readings.get(ref, [])]
        return cache[ref]

    options = []
    for i in targets:
        r = visible[i]
        text, src = r["text"], source(r)
        if not src:
            continue
        option = _peer_option(i, visible, keys, peers, source)
        following = visible.get(i + 1)
        option = (option or _career(text, src) or _continued(r, following, src, source(following))
                  or _joined(text, all_keys, src) or _spelling(text, entries.get(i), src)
                  or _interior(text, src))
        if option:
            options.append(dict(index=i, **option))
    return options
