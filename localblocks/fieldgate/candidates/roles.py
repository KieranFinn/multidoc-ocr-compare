"""Boundary cues shared by fields. No corpus names, publication lists or external inputs."""

from __future__ import annotations

import re
import unicodedata

_ALNUM = re.compile(r"[\W_]+")
_SEASON = re.compile(
    r"(?i)\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|spring|summer|autumn|fall|winter)[ .,-]*$"
)
_STAMP = re.compile(
    r"(?i)^(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|spring|summer|autumn|fall|winter)[\s.,-]+(?:19|20)\d\d\b"
)
_SEQ = re.compile(
    r"(?i)(?:\bvol(?:ume)?[\s.]*\d|\bno\s*[.]\s*\d|\b(?:e-?)?issn\b|제\s*\d+\s*[권호집]|\b(?:19|20)\d\d\s*[년.]\s*\d+\s*월)"
)
_SECTION = re.compile(
    r"(?i)^(?:참고(?:문헌|자료)|references|bibliography|목차|국문초록|영문초록|abstract|서론|머리말|결론|부록|key\s*words?|주제어|색인어|요약|contents)$"
)
_TITLE = re.compile(
    r"(?im)^(?:#{1,6}\s+|(?:[<【\[]?\s*(?:초록|요약|요지|국문초록|abstract|key\s*words?|주제어|주제어휘|색인어)\s*[>】\]:：]))"
)
_NOTICE = re.compile(
    r"(?i)(?:\b(?:received|accepted|revised|submitted)\s*[:：,]?\s*(?:\d|[a-z]{3,9}\s+\d)|논문\s*(?:투고|접수|심사|게재)|(?:원고)?(?:접수|심사|채택|게재확정)\s*일(?:자)?\s*[:：\d]|(?:key\s*words?|주제어|주요어|핵심어|색인어)\s*[:：])"
)
_CONTACT = re.compile(
    r"(?i)(?:[\w.-]+@[\w.-]+|https?://|\borcid\b|\be-?mail\b|\bcorrespond(?:ing|ence)\b|교신저자|제\s*1\s*저자|공동저자|주저자|연락처)"
)
_RANK = re.compile(
    r"(?i)(?:교수|강사|원장|회장|학장|관장|소장|팀장|연구위원|연구교수|교사|대학원생|학위|재학|박사|석사|과정생|수료|졸업|ph[.]?\s*d[.]?|[a-z]*professor|student|fellow|lecturer|학사)\s*[\s),.*†\d]*$"
)
_ORG = re.compile(
    r"(?i)(?:대학교|대학원|연구소|학과|부교수|교수|강사|국립|센터|대학병원|univ(?:ersity)?\b|professor|college|department|institute|academy|graduate\s+school)"
)
_END = re.compile(r"(?:[†‡*]+|(?<!\d)\d{1,2}[)]?)\s*$")
_NUM = re.compile(r"\d+")
_MARKUP = re.compile(r"(?i)</?(?:sub|sup|table|tbody|td|tr)\b|[\ufffd\x00-\x08\x0e-\x1f]")
_SIGN = re.compile(r"(?<!\d)([+-]?)(\d{1,3}\.\d{2,6})(?!\d)")


def key(s):
    return _ALNUM.sub("", unicodedata.normalize("NFKC", s).casefold())


def date_carry(t, first):
    """Is the last token actually the beginning of the next issue or date line?"""
    m = _SEASON.search(t)
    if not m or len(key(t[: m.start()])) < 4:
        return False
    stem = key(t[: m.start()])
    # Match only an independent line-end plus the next line's dated imprint.
    rows = first.get("rows", ())
    for i, line in enumerate(rows[:36]):
        if key(line.get("text", "")) != stem or i + 1 >= len(rows):
            continue
        next_line = rows[i + 1].get("text", "").strip()
        stamp = _STAMP.match(next_line)
        if stamp and _SEQ.search(next_line) and key(stamp[0]).startswith(key(m[0])):
            return True
    return False


# Numeric subject codes occupy a separate labelled line next to keywords.
# A code alone is ambiguous. Require its current article's explicit
# classification marker or a sequence in the separately marked list.
_TAXONOMY = re.compile(
    r"(?i)(?<![a-z])(?:JEL|MSC|PACS|UDC|KDC|DDC|ACM\s+CCS)\s*"
    r"(?:(?:classification|classifications?|numbers?|codes?|분류(?:기호|번호|코드)?|기호|번호|코드)\s*){0,3}"
    r"[:：.=\-]?\s*(?=[a-z]?\d{1,3})"
)
_SUBJECT_CODE = re.compile(r"(?i)^(?:[a-z]?\d{2,3}(?:[a-z]\d{1,3}|\.\d{1,3})?|[a-z]\d{1,2}[a-z]?)$")


def classification_tail(items, resident):
    raw = " ".join(items)
    if _TAXONOMY.search(raw):
        return True
    if not _SUBJECT_CODE.fullmatch(items[-1].strip()):
        return False
    trailing = []
    for term in reversed(items):
        if not _SUBJECT_CODE.fullmatch(term.strip()):
            break
        trailing.append(key(term))
    # Only an exact suffix in the printed classification list is probative.
    target = "".join(reversed(trailing))
    for pg in resident.values():
        for r in pg.get("rows", ()):
            line = r.get("text", "").strip()
            if len(line) > 220:
                continue
            m = _TAXONOMY.search(line)
            if (
                m
                and key(line[m.end() :]).endswith(target)
                and (len(trailing) > 1 or trailing[0][0].isalpha())
            ):
                return True
    return False


# A second role can be explicitly marked in a byline, a term list, or a title.
# These flags neither propose replacement text nor change routing on their own.
_KW_LEAD = re.compile(
    r"(?i)(?:\bkey[\s-]*(?:words?|terms?)|색인어|주제어|핵심(?:주제)?어|주요어|키워드|주제사)\s*[\])>：:•·.=-]*\s*"
)
_INTRUSION = re.compile(
    r"(?i)(?:creative\s+commons\s+(?:license|attribution)|open\s+access\s+article|distributed\s+under|all\s+rights\s+reserved|"
    r"무단전재|접수일|게재확정일|게재승인일|논문투고일|저자소개|corresponding\s+author|"
    r"(?:\b(?:e-?)?issn|orcid)\s*[:\d]|[A-Za-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,4}\b)"
)
_HANGUL_RE = re.compile("[가-힣]")
_SEP_LIST = re.compile("[;；]")


def keyword_zones(resident):
    # Physical lines are kept in reading order. No concatenation across page edges.
    for page in resident.values():
        lines = page.get("rows", ())
        for i, r in enumerate(lines):
            t = r.get("text", "")
            if len(t) > 320:
                continue
            lead = t[:65]
            if not (
                "어" in lead
                or "주제사" in lead
                or "키워드" in lead
                or "k" in lead
                or "K" in lead
                or "K" in lead
            ):
                continue
            if not (mark := _KW_LEAD.search(lead)):
                continue
            english = mark[0][:3].lower() == "key"
            tail = t[mark.end() :]
            if len(lines) > i + 1:
                tail += " " + lines[i + 1].get("text", "")[:260]
            yield english, tail


def term_integrity(f, items, original, resident, zones=None):
    if classification_tail(items, resident) or _INTRUSION.search(" ".join(items)):
        return True
    if len(items) < 2:
        return False
    peer = original["KEYWORD" if f.endswith("_EN") else "KEYWORD_EN"]
    same = peer and list(map(key, peer)) == list(map(key, items))
    is_en = f.endswith("_EN")
    wrong_script = bool(same and is_en and _HANGUL_RE.search(" ".join(items)))
    joined = "".join(map(key, items))
    if len(joined) < 9:
        return False
    if not is_en:
        return False
    for english, tail in zones if zones is not None else keyword_zones(resident):
        if english != is_en:
            continue
        if wrong_script and len(re.findall("[a-zA-Z]{3,}", tail)) >= 3 and not _HANGUL_RE.search(tail):
            return True
        # Keep a comma within a semicolon-delimited term intact. Require
        # exact text agreement to avoid penalising legitimately separate terms.
        if len(items) < 4 or not _SEP_LIST.search(tail) or not key(tail).startswith(joined):
            continue
        if not english:
            continue
        parts = _SEP_LIST.split(tail)
        # A receipt date with semicolons below a comma-separated list
        # cannot determine the grouping of the keywords above.
        prefix = ""
        boundaries = set()
        for value in items[:-1]:
            prefix += key(value)
            boundaries.add(len(prefix))
        pos = explicit = 0
        split = False
        for value in parts:
            before = pos
            for sub in value.split(",")[:-1]:
                pos += len(key(sub))
                if pos in boundaries and pos < len(joined):
                    split = True
            pos = before + len(key(value))
            if pos >= len(joined):
                break
            if pos not in boundaries:
                explicit = 0
                break
            explicit += 1
        if split and explicit >= 2:
            return True
    return False


def role_features(original, info, resident):
    out = {f: {} for f in original}
    initial = resident.get(1, {})
    zones = None
    titles = [key(original.get(k) or "") for k in ("TITLE", "TITLE_EN")]
    for f, v in original.items():
        if f == "REFERENCE" or not v:
            continue
        items = v if isinstance(v, list) else [v]
        raw = " ".join(items)
        # Inspect short fields completely, and both ends of longer fields.
        sample = raw if len(raw) < 550 else raw[:190] + "\n" + raw[-350:]
        contamination = section = clipped = conflict = role_error = False
        mismatch = False
        imbalance = 0
        if f.startswith("JOURNAL"):
            compact = key(raw)
            section = bool(_SECTION.fullmatch(compact) or _TITLE.search(raw))
            contamination = bool(_SEQ.search(raw) or _CONTACT.search(raw) or _NOTICE.search(raw))
            role_error = bool(len(compact) > 8 and compact in titles)
            clipped = date_carry(raw, initial)
            mismatch = clipped or role_error or section
        elif f.startswith("TITLE"):
            section = bool(_SECTION.fullmatch(key(raw)) or _TITLE.search(sample))
            contamination = bool(_NOTICE.search(sample) or _CONTACT.search(sample))
            clipped = bool(_END.search(raw))
            if raw.rstrip().endswith(("†", "*", "‡")):
                role_error = True
        elif f.startswith("AUTHOR") or f == "AFFILIATION":
            contamination = bool(_CONTACT.search(sample) or _SEQ.search(sample))
            role_error = any(_RANK.search(t) for t in items)
            if f != "AFFILIATION":
                role_error = role_error or bool(_ORG.search(sample))
                peers = original["AUTHOR" if f == "AUTHOR_EN" else "AUTHOR_EN"]
                imbalance = abs(len(items) - len(peers)) if peers else 0
                clipped = any(_END.search(t) for t in items)
            else:
                conflict = bool(len(items) != len(set(map(key, items))))
        elif f.startswith("ABSTRACT"):
            contamination = bool(_NOTICE.search(sample) or _CONTACT.search(sample))
            section = bool(_TITLE.search(sample))
            counterpart = original["ABSTRACT" if f == "ABSTRACT_EN" else "ABSTRACT_EN"]
            if counterpart and len(raw) > 70 and abs(len(counterpart) - len(raw)) < 60:
                conflict = key(raw) == key(counterpart)
            role_error = bool(len(raw) < 65 and (_ORG.search(raw) or _SECTION.fullmatch(key(raw))))
            # A missing minus changes the meaning even if letters and digits agree.
            if _SIGN.search(raw):
                for line in initial.get("rows", ()):
                    line = line.get("text", "").replace("−", "-")
                    if "-" not in line:
                        continue
                    for sign, num in _SIGN.findall(line):
                        if sign == "-" and num in raw and "-" + num not in raw and "−" + num not in raw:
                            if len(num) >= 5 and raw.count(num) == 1:
                                clipped = True
        elif f.startswith("KEYWORD"):
            if f == "KEYWORD_EN" and len(items) >= 2:
                zones = keyword_zones(resident)
            mismatch = term_integrity(f, items, original, resident, zones)
            contamination = bool(mismatch or _NOTICE.search(sample) or _CONTACT.search(sample))
            clipped = mismatch
            section = bool(_TITLE.search(sample) or any(_SECTION.fullmatch(key(t)) for t in items))
            peer = original["KEYWORD" if f.endswith("_EN") else "KEYWORD_EN"]
            if peer:
                imbalance = abs(len(items) - len(peer))
                conflict = [key(x) for x in items] == [key(x) for x in peer]
            role_error = bool(any(len(t) > 115 for t in items))
        elif f == "PAGES":
            nums = _NUM.findall(raw)
            if len(nums) == 2 and all(len(x) <= 7 for x in nums):
                lo, hi = map(int, nums)
                conflict = hi - lo + 1 != info.get("page_count")
                role_error = hi < lo
        mismatch = (
            mismatch
            or bool(_INTRUSION.search(sample))
            or (f.startswith("AUTHOR") and bool(_ORG.search(sample)))
        )
        row = dict(
            misplaced=mismatch,
            role=role_error,
            foreign=contamination,
            header=section,
            boundary=clipped,
            peer=conflict,
            peer_gap=imbalance,
            noise=bool(_MARKUP.search(sample)),
            intruder=bool(section or contamination or role_error or clipped),
            conflict=bool(section or contamination or role_error or clipped or conflict),
            signals=sum(
                bool(q) for q in (section, contamination, role_error, clipped, conflict, imbalance)
            ),
        )
        out[f] = {"rx_" + k: int(x) for k, x in row.items() if x}
    return out
