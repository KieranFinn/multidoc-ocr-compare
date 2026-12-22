"""Pure value, evidence and grouping primitives. No corpora, disk or model inputs."""

from __future__ import annotations

import re
import unicodedata as ud
from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter_ns

FIELDS = tuple(
    "JOURNAL JOURNAL_EN YEAR VOLUME ISSUE PAGES TITLE TITLE_EN AUTHOR AUTHOR_EN AFFILIATION ABSTRACT ABSTRACT_EN KEYWORD KEYWORD_EN REFERENCE".split()
)
NUM = frozenset(FIELDS[2:6])
LISTS = frozenset("AUTHOR AUTHOR_EN AFFILIATION KEYWORD KEYWORD_EN REFERENCE".split())
CHANNELS = ("mineru", "dots", "paddle")
_TAG = re.compile(r"</?(?:sup|sub|b|i|em|strong)>", re.I)
_NAL = re.compile(r"[\W_]+")
_HAN = re.compile(r"[\u3400-\u9fff]")
_KO = re.compile("[가-힣]")
_EN = re.compile("[a-zA-Z]")
_LETTERS = re.compile(r"[^\w'’]+|_+")
_article_cache = ContextVar("article_cache", default=None)
# Fast ASCII path preserves the Unicode comparison contract.
_ASCII = {i: (chr(i).lower() if chr(i).isalnum() else None) for i in range(128)}


def norm(s):
    if not s:
        return ""
    memo = _article_cache.get()
    if memo is not None and (known := memo.get(s)) is not None:
        return known
    if s.isascii():
        v = s.translate(_ASCII)
    else:
        # A space is always discarded. Remove it after NFKC so it still blocks composition.
        v = ud.normalize("NFKC", s).casefold().replace(" ", "")
        if not v.isalnum():
            v = _NAL.sub("", v)
    if memo is not None and (len(s) >= 24 or len(memo) < 1024) and len(memo) < 8192:
        memo[s] = v
    return v


def plain(s):
    if "<" not in s and "\x02" not in s and "\x03" not in s:
        return s.strip()
    return _TAG.sub("", s).strip().replace("\x02", "『").replace("\x03", "』")


def flat(x):
    if isinstance(x, dict):
        x = x.get("value") or x.get("text") or x.get("name") or x.get("raw")
    return str(x or "").strip()


def project(meta):
    """Preserve the 86 value and ordered-list convention, including missing values."""
    out = {}
    for f in FIELDS:
        if f in ("AUTHOR", "AUTHOR_EN"):
            values = (
                flat(a.get("name" if f == "AUTHOR" else "roman"))
                for a in meta.get("authors") or ()
                if isinstance(a, dict)
            )
        elif f in LISTS:
            key = {
                "AFFILIATION": "affiliations",
                "KEYWORD": "keywords",
                "KEYWORD_EN": "keywords_en",
                "REFERENCE": "references",
            }[f]
            values = (
                flat(v.get("raw") if f == "REFERENCE" and isinstance(v, dict) else v)
                for v in meta.get(key) or ()
            )
        else:
            out[f] = flat(meta.get(f.lower())) or None
            continue
        out[f] = [v for v in values if v]
    return out


def distinct(values):
    result = {}
    for v in values:
        if key := norm(v):
            result.setdefault(key, v)
    return list(result.values())


def seq(v):
    return v if isinstance(v, (tuple, list)) else (v,) if v else ()


def signature(f, v):
    # Keep intraword transliteration marks on English terms. Formatting alone
    # (whitespace, case, outside punctuation) cannot occupy a second slot.
    if f in NUM:
        return (v,)
    if f == "KEYWORD_EN":
        return tuple(
            _LETTERS.sub("", ud.normalize("NFKC", s).casefold()).replace("’", "'").strip("'")
            for s in seq(v)
        )
    return tuple(norm(t) for t in seq(v))


def confidence(record):
    x = record.get("confidence") if isinstance(record, dict) else None
    if isinstance(x, dict):
        x = x.get("level")
    return (
        x
        if isinstance(x, (float, int))
        else {"high": 0.9, "mid": 0.6, "medium": 0.6, "low": 0.3}.get(x, -1)
    )


def page_of(x):
    if isinstance(x, dict):
        p = x.get("page")
        if isinstance(p, int) and p > 0:
            return p
        m = re.match(r"u(\d+)_", str(x.get("uid", "")))
        if m:
            return int(m[1]) + 1


@dataclass(slots=True, eq=False)
class Source:
    """An existing reading, not a copy of a page. Box is normalized to the page."""

    page: int
    uid: str
    channel: str
    text: str
    box: tuple
    role: str = ""
    size: float = 0
    font: str = ""
    part: int = -1
    before: str = ""
    after: str = ""
    votes: int = 0
    _key: str | None = None

    @property
    def key(self):
        if self._key is None:
            self._key = norm(self.text)
        return self._key

    @property
    def x(self):
        return self.box[0]

    @property
    def y(self):
        return self.box[1]

    def span(self, lo=0, hi=None):
        return Span(self, lo, len(self.text) if hi is None else hi)

    def find(self, needle):
        """Retain exact offsets when possible, never invent offsets for a rewrite."""
        i = self.text.find(needle)
        if i >= 0 and needle:
            return self.span(i, i + len(needle))
        return self.span()


@dataclass(slots=True, eq=False)
class Span:
    src: Source
    lo: int
    hi: int

    def text(self):
        return self.src.text[self.lo : self.hi]

    def context(self, mode="hybrid", window=50):
        s = self.src
        l, r = s.text[max(0, self.lo - window) : self.lo], s.text[self.hi : self.hi + window]
        if mode == "fixed":
            return l, r
        if mode == "blocks":
            return s.before[-window:], s.after[:window]
        if mode != "hybrid":
            raise ValueError("context must be fixed, blocks or hybrid")
        return (
            (s.before[-window:] + "\n" + l)[-window:] if len(l) < window else l,
            (r + "\n" + s.after[:window])[:window] if len(r) < window else r,
        )

    def export(self):
        s = self.src
        l, r = self.context()
        return dict(
            page=s.page,
            uid=s.uid,
            channel=s.channel,
            part=s.part,
            box=s.box,
            role=s.role,
            font=s.font,
            pt=s.size,
            lo=self.lo,
            hi=self.hi,
            left=l,
            right=r,
            prev=s.before[-70:],
            next=s.after[:70:],
            sample=s.text[self.lo : min(self.lo + 140, self.hi)],
        )


@dataclass(slots=True)
class Reading:
    """For long text keep a span list. Only materialize a competing value on demand."""

    pieces: tuple
    joiner: str = " "
    _text: str | None = field(default=None, repr=False)

    def render(self):
        if self._text is not None:
            return self._text
        return self.joiner.join(p.text().strip() for p in self.pieces).strip()


@dataclass(slots=True)
class Candidate:
    raw: object
    methods: list
    spans: list
    features: dict
    score: float

    def value(self):
        return self.raw.render() if isinstance(self.raw, Reading) else self.raw

    def export(self):
        return dict(
            value=self.value(),
            methods=self.methods,
            features=self.features,
            evidence=[s.export() for s in self.spans],
        )


@dataclass(slots=True)
class Group:
    field: str
    kind: str = "value"
    at: object = None
    choices: list = field(default_factory=list)
    _keys: list = field(default_factory=list, repr=False)
    meta: dict = field(default_factory=dict)

    def offer(self, value, method, score, spans=(), *, features=None, key=None):
        v = value.render() if isinstance(value, Reading) else value
        if not v:
            return
        k = (
            (v,)
            if self.kind in ("boundary", "item_edge", "edge", "order", "region", "recipe")
            else signature(self.field, v)
            if key is None
            else key
        )
        if not all(k) and method != "keep":
            return
        if k in self._keys:
            c = self.choices[self._keys.index(k)]
            if method not in c.methods:
                c.methods.append(method)
            # Keep additional witnesses, never displace the original value.
            for s in spans:
                if len(c.spans) >= 8:
                    break
                if not any(
                    (z.src.uid, z.src.channel, z.src.part, z.lo, z.hi)
                    == (s.src.uid, s.src.channel, s.src.part, s.lo, s.hi)
                    for z in c.spans
                ):
                    c.spans.append(s)
            if features:
                for name, val in features.items():
                    c.features.setdefault(name, val)
            if score > c.score:
                c.score = score
                i = self.choices.index(c)
                if i and self.choices[i - 1].score < score:
                    self.choices.pop(i)
                    self._keys.pop(i)
                    i = next((j for j, u in enumerate(self.choices) if score > u.score), len(self.choices))
                    self.choices.insert(i, c)
                    self._keys.insert(i, k)
            return c
        if len(self.choices) >= 3 and score <= self.choices[-1].score:
            return
        if method == "keep":
            score = 10000
        i = len(self.choices)
        while i and score > self.choices[i - 1].score:
            i -= 1
        c = Candidate(value, [method], list(spans), features.copy() if features else {}, score)
        self.choices.insert(i, c)
        self._keys.insert(i, k)
        if len(self.choices) > 3:
            self.choices.pop()
            self._keys.pop()
        return c

    def finish(self, n, mode="hybrid"):
        first = self.choices[0].value() if self.choices and "keep" in self.choices[0].methods else None
        baseline = self.choices[0].features.get("confidence", -1) if first else -1
        for c in self.choices:
            f = c.features
            s = c.spans[0].src if c.spans else None
            v = c.value()
            if self.kind == "value":
                f.update(
                    baseline_confidence=baseline,
                    had_value=int(bool(first)),
                    via_initial=int("initial" in c.methods),
                )
                if first:
                    f["prefix_equal"] = int(seq(v)[0][:12] == seq(first)[0][:12])
                    f["suffix_equal"] = int(seq(v)[-1][-12:] == seq(first)[-1][-12:])
            if len(c.spans) > 1:
                channels = {z.src.channel for z in c.spans}
                ocr = len(channels.intersection(CHANNELS))
                native = int("pdf" in channels)
            else:
                ocr = int(bool(s and s.channel in CHANNELS))
                native = int(bool(s and s.channel == "pdf"))
            f.update(
                method=c.methods[0],
                keep=int("keep" in c.methods),
                witnesses=len(c.spans),
                ocr_count=ocr,
                native=native,
            )
            if self.kind in ("value", "glyph", "entry", "relation", "insert"):
                views = channels if len(c.spans) > 1 else (s.channel,) if s else ()
                f.update(
                    mineru=int("mineru" in views), dots=int("dots" in views), paddle=int("paddle" in views)
                )
            if s:
                left, right = c.spans[0].context(mode)
                f.update(
                    channel=s.channel,
                    role=s.role,
                    x=s.x,
                    y=s.y,
                    width=s.box[2] - s.x,
                    height=s.box[3] - s.y,
                    pt=s.size,
                    page=s.page,
                    from_end=n - s.page,
                    aligned=s.votes,
                    prev_stop=int(bool(stop_signal(left))),
                    next_stop=int(bool(stop_signal(right))),
                    prev_terminal=int(left.rstrip().endswith((".", ")", "。", "」", "』"))),
                )
            if self.kind in ("boundary", "region", "order", "item_edge", "edge", "recipe"):
                f["action"] = v
            else:
                items = seq(v)
                t = " ".join(items)
                f.update(
                    length=len(t),
                    items=len(items),
                    delta=len(t) - sum(map(len, seq(first))) - max(0, len(seq(first)) - 1),
                    hangul=len(_KO.findall(t)),
                    latin=len(_EN.findall(t)),
                    han=len(_HAN.findall(t)),
                    dirty=int("\ufffd" in t or "<sup>" in t),
                    punct=t.count(",") + t.count(";") + t.count("'"),
                    digits=sum(map(str.isdigit, t)) if len(t) < 200 else len(re.findall(r"\d", t)),
                    unmatched=abs(t.count("(") - t.count(")")),
                    terminal=int(t.endswith((".", "。", "!", "?"))),
                )
        self._keys.clear()
        if self.kind == "value":
            for c in self.choices:
                if isinstance(c.raw, Reading):
                    c.raw._text = None
            path = {
                "AUTHOR": "authors[].name",
                "AUTHOR_EN": "authors[].roman",
                "KEYWORD": "keywords",
                "KEYWORD_EN": "keywords_en",
                "AFFILIATION": "affiliations",
            }.get(self.field, self.field.lower() + ".value")
            self.meta["origins"] = [
                (
                    "initial_meta." + path
                    if c.methods[0] == "initial"
                    else "audit.issue." + self.field.lower() + "_candidates"
                    if c.methods[0] == "rule_band"
                    else "audit.issue.layout_page_series"
                    if c.methods[0] == "rule_folios"
                    else "decision.offers"
                    if c.methods[0] == "title_offer"
                    else "meta." + path
                    if c.methods[0] == "keep" or not c.spans
                    else "source_window"
                )
                for c in self.choices
            ]

    def resolve(self, decision="keep"):
        """Missing default is distinct from rank 1. This never edits the input."""
        if decision in ("reject", "unknown", "abstain"):
            return (decision, None)
        if decision == "keep":
            for c in self.choices:
                if "keep" in c.methods:
                    return ("keep", c.value())
            return ("unknown", None)
        if type(decision) is not int or decision < 1 or decision > len(self.choices):
            raise ValueError("invalid choice")
        return ("choose", self.choices[decision - 1].value())

    def export(self):
        return dict(
            field=self.field,
            kind=self.kind,
            at=self.at,
            meta=self.meta,
            choices=[c.export() for c in self.choices],
        )


def stop_signal(t):
    if not t or len(t) < 2:
        return False
    return _STOP_START.search(t) and _STOP.search(t)


_STOP_START = re.compile(
    r"접수|심사|투고|게재|키워드|초록|서|주제어|핵심어|참고문헌|[Aa][bBcC]|[Rr][Ee]|[KkK][Ee]"
)


_STOP = re.compile(
    r"접수|심사|투고|게재|키워드|초록|서\s*론|주제어|핵심어|abstract|received|accepted|key\s*words?|참고문헌|references",
    re.I,
)


@dataclass(slots=True)
class Bundle:
    original: dict
    prior: dict
    groups: dict
    local: list = field(default_factory=list)
    info: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)
    page_signals: dict = field(default_factory=dict, repr=False, compare=False)

    def all_groups(self):
        yield from self.groups.values()
        yield from self.local

    def export(self):
        return dict(
            schema="kci-local/1",
            original=self.original,
            info=self.info,
            fields={f: g.export() for f, g in self.groups.items()},
            local=[g.export() for g in self.local],
        )

    def counts(self):
        counts = Counter({f: 0 for f in FIELDS})
        for g in self.all_groups():
            counts[g.field] += len(g.choices)
        return counts


def elapsed(t):
    return (perf_counter_ns() - t) / 1e6
