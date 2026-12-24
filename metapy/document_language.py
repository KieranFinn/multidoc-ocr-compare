"""Per-paper language routing for the workbench. No document IDs, shared state or web calls.

Page-level extraction heuristics in langid retain their own (looser) thresholds.
Only the article's main language is allowed to select a review profile.
"""
from collections import Counter
import re
import unicodedata

from . import langid

LABELS = {**langid.LABELS, "mixed": "混合", "unknown": "未知"}
CODES = {label: code for code, label in LABELS.items()}
MINERU_PACKS = {"ko": "korean", "ru": "east_slavic", "fr": "latin", "pt": "latin",
                "en": "en", "zh": "ch"}

# Frequent shared words such as "de" and "entre" cannot separate French and Portuguese.
_WORDS = {
    "fr": (langid.FR_WORDS - langid.PT_WORDS - {"la", "en", "que"}) |
          {"et", "sont", "cette", "ces", "qui", "leur", "nous", "mais", "cet", "aussi", "leurs", "études"},
    "pt": (langid.PT_WORDS - langid.FR_WORDS) | {"os", "as", "na", "no", "também", "como"},
    "en": {"an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "in", "is",
           "it", "of", "on", "or", "that", "the", "this", "to", "was", "were", "which", "with"},
}
_SHARED = _WORDS["en"] & (_WORDS["fr"] | _WORDS["pt"])
_LATIN = re.compile("[a-zA-ZÀ-ÖØ-öø-ÿĀ-ſ]")
# A Cyrillic alphabet alone cannot identify every Slavic language.
_OTHER = re.compile("[іїєґўІЇЄҐЎђћљњџјЂЋЉЊЏЈ\u3040-\u30ff]")


class BodyLanguage:
    """Count scripts over all supplied text. Bound the cost of Latin word voting per page."""

    def __init__(self):
        self.letters = 0
        self.scripts = Counter()
        self.words = Counter()
        self.hits = {code: set() for code in _WORDS}
        self.other = 0

    def add(self, text):
        if not text:
            return
        text = unicodedata.normalize("NFC", text)
        self.letters += sum(map(str.isalpha, text))
        self.other += len(_OTHER.findall(text))
        self.scripts["ko"] += len(langid.HANGUL_RE.findall(text))
        self.scripts["ru"] += len(langid.CYR_RE.findall(text))
        self.scripts["zh"] += len(langid.CJK_RE.findall(text))
        latin = len(_LATIN.findall(text))
        self.scripts["latin"] += latin
        if latin:
            sample = text[:6000].casefold()
            tokens = Counter(langid.LAT_WORD_RE.findall(sample))
            for code, words in _WORDS.items():
                matches = (words - _SHARED).intersection(tokens)
                self.hits[code].update(matches)
                self.words[code] += sum(tokens[w] for w in matches)
            for code, chars in (("pt", langid.PT_CHARS), ("fr", langid.FR_CHARS)):
                self.hits[code].update(c for c in chars if c in sample)
                self.words[code] += sum(sample.count(c) for c in chars)
            self.words["fr"] += len(re.findall(r"\b[ld]['’][a-zàâéèêîôû]", sample))

    def code(self, minimum=20):
        if self.letters < minimum:
            return "unknown"
        script, count = self.scripts.most_common(1)[0]
        if count < .6 * self.letters:
            return "mixed" if sum(self.scripts.values()) >= .6 * self.letters else "unknown"
        if script in ("ru", "zh") and self.other > .01 * self.letters:
            return "unknown"
        if script != "latin":
            return script
        (first, score), (_, next_score) = self.words.most_common(2)
        if score < 3 or len(self.hits[first]) < 2:
            return "unknown"
        if score < 1.5 * next_score or score - next_score < 2:
            return "mixed"
        return first


def pdf_language(path):
    """Sample at most five native text pages, including the body beyond the cover."""
    try:
        import fitz

        body = BodyLanguage()
        with fitz.open(path) as pdf:
            n = len(pdf)
            if not n or pdf.needs_pass:
                return "unknown"
            body_letters = 0
            for index in sorted({0, 1, 2, n // 2, 2 * n // 3}):
                if index >= n:
                    continue
                text = pdf[index].get_text("text")[:4000]
                if text.count("\ufffd") < max(1, len(text) * .05):
                    previous = body.letters
                    body.add(text)
                    if index:
                        body_letters += body.letters - previous
            if n > 1 and body_letters < 20:
                return "unknown"  # e.g. an English cover attached to a scanned article
        return body.code(minimum=60)
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, IndexError):
        # A scan, unreadable text layer or missing optional reader must not block OCR.
        return "unknown"


def mineru_language(path, configured):
    """Return an API pack (None means omit the optional field) and a safe log label."""
    choice = str(configured or "").strip()
    if choice and choice.lower() != "auto":
        return choice, "手动指定"
    code = pdf_language(path)
    return MINERU_PACKS.get(code), "PDF 预检 · " + LABELS[code]
