"""Use page geometry and original OCR to distinguish prose and editorial dates.

The region of a bibliography is not necessarily a full page. A title and a
year can also occur inside a sentence in the preceding column.
"""
from __future__ import annotations

import re
import unicodedata

_LABEL = re.compile(r"(?:참고문헌|참고논저|참고자료|인용문헌|인용자료|참고서적|references?|bibliography|참고문헌references)$", re.I)
_KOREAN = re.compile(r"[가-힣]")
_SENTENCE = re.compile(r"다\s*(?:\[[0-9, \-–~]+\]|\([^()\n]{1,100}\))?\s*[.!?。](?=\s|$|[가-힣])")
_INLINE = re.compile(r"(?:19|20)\d\d[a-z]?(?:\s*[~–-]\s*\d{2,4})?\s*[)）]\s*(?:은|는|이|가|의|과|와|에|을|를|로|등)")
_CREDIT = re.compile(
    r"(?im)^\s*(?:\[\s*\d{1,4}\s*\]|\d{1,3}\.\s+[가-힣A-Za-z]|[—―_]{2,}\s*[,，]|"
    r"(?:[가-힣]{2,6}(?:\s*[,·ㆍ，&]\s*[가-힣]{2,6}){0,8}|[A-Za-z-]+,\s*[A-Z].{0,42})"
    r"\s*[,.，]?\s*(?:[『「〈“]|[(（](?:19|20)\d{2}[a-z]?[)）]\s*[.．]))"
)
_LINK = re.compile(r"(?i)https?://|\bdoi\s*:|10\.\d{4,9}/|orcid\.org")
_DATE = r"(?:19|20)\d{2}(?:년|[./-])\d{1,2}(?:월|[./-])\d{1,2}일?"
_STAMP = re.compile(
    r"(?:(?:\d{1,2}차)?(?:수정|최종|최초)?(?:논문|원고)?(?:투고|접수|심사|게재)(?:완료|결정|확정)?일?"
    r"[:：]?" + _DATE + r"[.,，、/·]*)+"
)
_SCHEDULE = re.compile(
    r"(?:(?:이|본)논문은)?" + _DATE +
    r"(?:에|부터|까지)?(?:\d{1,2}월\d{1,2}일까지)?(?:투고(?:가)?(?:완료|되)|심사위원|편집위원|게재(?:가|를))"
)
_NOTICE = re.compile(r"(?:게재|투고|접수|심사|편집위원|채택)")
_MARK = re.compile(r"[\W_]+", re.UNICODE)
_TAIL = re.compile(r"(?m)(?:^|\s)(?=[<〈＜]\s*투고\s*(?:19|20)\d\d|최종\s*게재\s*결정\s*[:：]\s*(?:19|20)\d\d)")


def compact(text):
    return _MARK.sub("", unicodedata.normalize("NFKC", text).casefold())


def heading(text):
    return bool(text and len(text) < 80 and _LABEL.fullmatch(compact(text)))


def before(box, label, width, height):
    """Return a role only for physically separated blocks in reading order."""
    if not box or not label or not width or not height:
        return ""
    x, y, right, bottom = box
    a, top, b, end = label
    if not (0 <= x < right <= width and 0 <= y < bottom <= height
            and 0 <= a < b <= width and 0 <= top < end <= height):
        return ""
    if a >= width * .48 and x < width * .4 and right <= min(a + width * .002, width * .515):
        return "previous_column"
    if bottom <= top + height * .003 and x < b and right > a:
        return "above_heading"
    return ""


def prose(text):
    """Recognize connected sentences, not bibliography lines or numbered notes."""
    text = text.replace("\x00", " ").strip()
    if (len(text) < 60 or _LINK.search(text) or len(_KOREAN.findall(text)) < 24
            or re.match(r"^(?:주\s*\d+|\[?\d{1,3}[.)\]]\s|[*†‡])", text)):
        return False
    if _CREDIT.search(text) or re.search(r"(?im)\b(?:issn|isbn|pp\.\s*\d+[-~–])\s*\d", text):
        return False
    stops = len(_SENTENCE.findall(text))
    return (stops >= 2 or (stops >= 1 and (len(text) >= 100 or bool(_INLINE.search(text))))
            or (len(text) >= 100 and len(_INLINE.findall(text)) >= 2))


def notice(text):
    """Require a complete date notice. A title mentioning peer review is insufficient."""
    if not text or len(text) > 520 or not _NOTICE.search(text) or _LINK.search(text):
        return False
    s = re.sub(r"[\s\x00]+", "", text).strip("*#-·•■□▌◆〈〉《》「」『』【】<>＜＞[]()“”.,，。")
    if _STAMP.fullmatch(s):
        return True
    if _SCHEDULE.match(s) and not re.search(r"[『「“《〈]|학회지|출판사|제\d+권", s):
        rest = re.sub(_DATE, "", s)
        return not re.search(r"(?:19|20)\d\d", rest) and bool(re.fullmatch(
            r"(?:(?:이|본)논문은)?(?:에|부터|까지|에서|를|가|및|하고|하여|통해|이|은|는|된|"
            r"\d{1,2}월\d{1,2}일|투고|심사|위원회?|편집|회의|게재|결정|확정|완료|되어|되었음|"
            r"되었으며|하였음|논문임|논문이다|,|，|\.)+", rest))
    return False


_RECEIVED = re.compile(r"(?i)(?<!\w)received\s*[:：]\s*\d{1,2}\s*[A-Za-z]+")
_HISTORY = re.compile(r"(?i)(?:received|revised|accepted|reviewed|[0-9]+(?:st|nd|rd|th)?|"
                      r"january|february|march|april|may|june|july|august|september|october|"
                      r"november|december|인익명|심사필|[\s.,:：()/-])")


def _history(text):
    if len(text) > 360 or "심사필" not in text:
        return False
    return (len(re.findall(r"(?:19|20)\d\d", text)) >= 2
            and re.search(r"(?i)accepted\s*[:：]\s*\d{1,2}\s*[a-z]+", text)
            and not _HISTORY.sub("", text))


def editorial_cut(text):
    """A dated submission suffix may follow a genuine citation on the same line."""
    if not _NOTICE.search(text):
        return None
    if "심사필" in text:
        s = text.replace("\x00", " ")
        for mark in _RECEIVED.finditer(s):
            prefix = text[:mark.start()].rstrip()
            if len(prefix) >= 16 and _history(s[mark.start():]):
                return prefix
    for marker in _TAIL.finditer(text):
        prefix, suffix = text[:marker.start()].rstrip(), text[marker.start():].strip()
        if (len(prefix) >= 26 and re.search(r"(?:19|20)\d\d", prefix)
                and notice(suffix) and (re.search(r"[.。]$", prefix) or _LINK.search(prefix)
                or re.match(r"[<〈＜]\s*투고", suffix))):
            return prefix
    return None


_ROUND = re.compile(r"[\s■▪•·-]*\d{1,2}\s*차\s*")
_CAREER = re.compile(r"(?:19|20)\d{2}년\s*\d{1,2}월")
_PROFILE = re.compile(r"^[가-힣]{2,5}\s*\([^\d()]{2,28}\)\s*[:：]")
_FUNDING = re.compile(r"(?:본|이)\s*(?:연구|논문)[는은].{1,110}(?:연구비|연구과제비|지원금).{0,22}지원.{0,38}[.。]$")


def review_round(text):
    return bool(_ROUND.fullmatch(text))


def _round_in_notice(text, reading):
    if compact(text) not in compact(reading):
        return False
    if notice(reading):
        return True
    lines = [line for line in reading.splitlines() if notice(line)]
    return any(compact(line).startswith(compact(text)) for line in lines)


def biography(text, reading):
    """A degree narrative or a short continuation of a dated profile, not a university imprint."""
    if _LINK.search(text) or ("회원" not in reading and not _PROFILE.match(text)):
        return False
    if compact(text) not in compact(reading):
        return False
    if _PROFILE.match(text) and len(text) >= 70:
        return bool(re.search(r"학위|교수|강사|재직|연구원", text)
                    and re.search(r"취득하|현재|재직하|관심\s*분야|연구\s*분야", text)
                    and _SENTENCE.search(text))
    if len(text) > 75 or re.search(r"\d|[『「,.:]", text):
        return False
    if (not re.search(r"(?:정회원|준회원|종신회원|우수회원)", reading)
            or len(_CAREER.findall(reading)) < 2):
        return False
    return any(_CAREER.search(line) and ":" in line
               and compact(line.rsplit(":", 1)[1]) == compact(text)
               for line in reading.splitlines())


def block_reason(text, box, label, width, height):
    zone = before(box, label, width, height)
    return zone if zone and prose(text) else ""


def reason(text, number, readings, box, label, width, height):
    """Verify the actual row in its own block. A block may contain many rows."""
    if number is not None or not text:
        return ""
    if notice(text):
        return "editorial_dates"
    if re.fullmatch(r"[-■▪•\s]*최초\s*점수일\s*[:：]\s*20\d\d년\s*\d\d?월\s*\d\d?일[. ]*", text):
        if any(notice(line) and compact(line) == compact(text).replace("최초점수일", "최초접수일")
               for s in readings for line in s.splitlines()):
            return "editorial_dates"
    if re.match(r"(?i)^\s*(?:\d{1,2}\)\s*)?this (?:work|research|study) was (?:supported|funded) by\b", text):
        if (re.search(r"(?i)\b(?:program|grant|foundation|ministry|project)\b", text)
                and any(compact(text) in compact(s) for s in readings)):
            return "funding_notice"
    if re.fullmatch(r"(?i)\s*\d\d?[\s\x00]+[a-z]{3,9},?[\s\x00]+(?:19|20)\d\d\s*\(\d+(?:st|nd|rd|th)\)\s*", text):
        if any(compact(text) in compact(s) and re.search(r"(?is)received\s*:.*revised\s*:.*accepted\s*:", s)
               for s in readings):
            return "editorial_round"
    if review_round(text):
        if any(_round_in_notice(text, s) for s in readings):
            return "editorial_round"
        return ""
    if (_PROFILE.match(text) or len(text) <= 75 and re.search(r"[가-힣]", text)):
        if any(biography(text, s) for s in readings):
            return "author_biography"
    relation = before(box, label, width, height)
    if relation and _FUNDING.fullmatch(text) and any(compact(text) in compact(s) for s in readings):
        return "funding_notice"
    if relation and re.match(r"^주\s*\d{1,2}\s*\.", text) and re.search(r"[가-힣]{2}", text):
        if any(len(re.findall(r"(?m)^\s*주\s*\d{1,2}\s*\.", s)) >= 2 and compact(text) in compact(s)
               for s in readings):
            return "body_note"
    if not relation or _LINK.search(text) or _CREDIT.match(text):
        return ""
    k = compact(text)
    if len(k) < 12:
        return ""
    for candidate in readings:
        if prose(candidate) and k in compact(candidate):
            return relation
    return ""



def inspect_entry(entry, readings, box, label, width, height):
    """One decision for a grammar candidate or a previously published row."""
    text = entry.get("raw") or entry.get("text") or ""
    why = reason(text, entry.get("num"), readings, box, label, width, height)
    if why:
        return {"action": "drop", "reason": why}
    prefix = editorial_cut(text)
    if prefix:
        return {"action": "trim", "reason": "editorial_suffix", "after": prefix}
    return None
