"""Recognize independently supported bibliography forms and parse their fields.

An existing compound citation may be partitioned only with evidence of
two complete entries. Inserting an entirely absent work also requires
an independently attested boundary or a coherent sequence of publications.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import replace
from difflib import SequenceMatcher

from . import reference_inventory as source
from .reference_inventory import BULLET, LINK, YEAR, key

_CODE = re.compile(
    r"^[『《「〈][一-鿿豈-﫿가-힣\s·]{2,90}[』》」〉]\s*[(（][A-Z]{1,4}\s*\d{1,5}[a-zA-Z]?[)）]\.?$"
)
_OLD_BOOK = re.compile(r"『[^『』]{1,76}』(?:外)?")
_START_YEAR = re.compile(
    r"^(?:[A-ZÀ-ÖØ-Þ가-힣一-鿿豈-﫿][^。！?？\n]{0,110}?|_{2,})(?:\s*[,.:・·]\s*|\s+|\s*[(（])"
    r"(?:1[89]|20)\d{2}[a-z]?\s*[).）,:;．，년]",
    re.IGNORECASE,
)
_URL_START = re.compile(r"^(?:(?:[\[(（]?\d{1,3}[\].)）])\s*)?[<(（]?(?:https?://|www\.)", re.IGNORECASE)
SITE = re.compile(
    r"(?i)(?:https?://|www\.)(?:[a-z0-9-]+\.)+[a-z]{2,}(?::[0-9]{1,5})?(?:[/:?#,，]|$|[>()（）\s]|\.$)"
)
_LEGAL = re.compile(
    r"\bv\.\s+.{1,122}(?:Application\s+nos?\.|Commission decision|Series A|judg[e]?ment)", re.IGNORECASE
)
_BAD = re.compile(
    r"(?:^https?://(?:dx\.)?doi\.org/|www\.kci\.go\.kr|(?:논문|원고)?"
    r"(?:접수일|심사일|채택일|게재\s*(?:결정|확정)|투고일|수정일)|이메일|교신저자|(?:@|[＠])\w+\."
    r"|orcid\.org|doi\.org/|(?:^|\s)doi\s*:|(?:^|\s)url\s*:|(?:접수|투고|게재)\s*(?:확정|결정|완료|일자)"
    r"|(?:received|accepted|revised)\s*[:：]\s*\d|[�\ue000-\uf8ff])",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})[.)]|〔(\d{1,3})〕)\s*")
_BOOK_TITLE = re.compile(r"^[『《「〈]([^』》」〉]+)[』》」〉]")
COMPLETE = re.compile(r"[.!?。』”’」)）〉》\]\d]$")


_ARCHIVE = re.compile(
    r"^(?:[一-鿿豈-﫿]{2,32}(?:[(（][가-힣一-鿿豈-﫿\d -]{1,20}[)）])?|"
    r"[가-힣一-鿿豈-﫿 ·]{3,36}(?:법|관보|신문|일보|연보|등록|일기|기록|"
    r"연감|백서|실록|문헌|사전|대전|집|전집|원문검색서비스)|제\d+회\s*국회.+회의록)[.。]?$"
)
_UNSAFE_START = re.compile(
    r"^(?:[a-z]|[^( ]*(?:%[0-9A-Fa-f]{2}|[&=/#])|(?:Results?|Conclusions?|Background|Discussion|Purpose|Methods?|Objectives?|"
    r"Manuscript|Revised|Abstract|Received|Submitted)\b|(?:연구결과|본연구|본고|게재|원고))"
)
_ACCESS = re.compile(r"[(（]\s*(?:19|20)\d\d[./]\s*\d{1,2}(?:\s*[./]\s*\d{1,2})?\s*\.?[)）]\s*\.?$")


_ORDINARY = re.compile(
    r"^(?:[가-힣]{2,9}(?:학교|부|청|처|관|관련|센터)|법령|법률|"
    r"제\d+회|대한민국|헌법재판소|대법원|서울고등법원)"
)
_LEGAL_DOC = re.compile(r"(?:법률|시행령|국회|제\d+조|법원|판례|제\d+회|헌법재판소|선고|판결|규칙)")
_SOURCE_LABEL = re.compile(
    r"(?:기본자료|원전|사료|고문헌|사전|홈페이지|인터넷|기타자료|자료집|판례|법령|신문)"
)
_MEDIA = re.compile(
    r"^([가-힣][가-힣0-9A-Za-z· \-]{2,61})[.。]\s+([A-Za-z가-힣][A-Za-z가-힣0-9 &\-·]{1,50}),\s*https?://\S+[.。]$"
)
_NAMED = re.compile(
    r"^([가-힣][가-힣0-9A-Za-z· \-]{2,61})\s*[,]?\s*[(（]\s*https?://[^\s()（）]+[)）][.。]?$"
)
_LABEL_URL = re.compile(r"^(?:[^\s/]{1,9}\s+)?https?://\S+\s*/\s*[가-힣]{2,}")


PRIMARY = re.compile(
    r"(?:기본자료|(?:^|\d)원전|사료|고문헌|사전|인터넷|기타자료|판례|법령|신문|자료집|법률)"
)
_HOLDING = re.compile(
    r"^[一-鿿豈-﫿가-힣 ·]{2,56}[(（][가-힣一-鿿豈-﫿]{1,10}\d+[-.\dvV가-힣 ]*[)）][.。]?$"
)
_REGULATION = re.compile(
    r"^[가-힣ㆍ·\s\d()『』「」]{2,88}(?:에 관한 법률|법률|법|법 시행령|시행규칙|"
    r"규정|시행령|령|법률 및 시행령[,\s]*시행규칙)(?:\s*제\s*\d+조(?:\s*제\d+항)?)?[.。]?$"
)
_PUBLICATION_END = re.compile(
    r"(?:(?:18|19|20)\d\d[a-z]?[)）.。,]\.?(?:\s*\d+[-–]\d+\.?)?|"
    r"\d+\s*[-–]\s*\d+[.]?)\s*$"
)
_PRESS = re.compile(r"^[<『〈《][a-zA-Z가-힣一-鿿豈-﫿· \d]{2,42}[〉>』》][.。]?$")
_FULL_CASE = re.compile(
    r"^(?:[A-Z][a-zA-Z' .]{2,65}\s+v\.\s.{1,76}(?:No\. |WL\s*\d+|[0-9] F\.)|"
    r"(?:BGH|BVerfG|OLG|LG|AG|BAG|BVerwG|BayObLG)\s+[A-Z][A-Za-z-]+ \d{4}, \d+"
    r"|(?:平成|昭和|令和)\d+年[（(][^()）]{1,8}[)）]第\d+号)"
)
_LAW_ID = re.compile(
    r"^(?:\[\d{5,8}\]|제?\d{1,4}(?:대|회)\s*국회).{2,100}(?:법|청원|조례|개정|회의록|의안)"
)


def sequence_number(raw):
    match = _NUMBER.match(raw)
    if match:
        return int(match[1] or match[2] or match[3])


_WESTERN_AUTHOR = re.compile(
    r"^(?:[A-ZÀ-Þ][a-zA-ZÀ-ž ’'\-]+|[A-Z][a-z]+,\s*[^()]{1,205})\s*\((?:19|20)\d\d[a-z]?\)"
)
_FULL_DOI = re.compile(r"(?i)(?:(?:https?://(?:dx\.)?)?doi\.org/|doi\s*:?\s*)10[.]\d{4,9}/\S+")
_KOREAN_SOURCE = re.compile(
    r"^[가-힣]{2,8}(?:[·, ][^<〉\n]{1,60})?\.\s*.{0,90}[<〈『][^〉>』]{3,88}[>〉』][.,]?\s*(?:서울|평양|제\d+|[가-힣]+:)"
)
_UNPREFIXED_SITE = re.compile(
    r"^([가-힣][^,@]{2,80}),?\s+((?:[a-zA-Z0-9-]+\.)+(?:ac\.kr|co\.kr|or\.kr|org|gov|com|net|edu)"
    r"(?:/[^ ]*)?)\s*[.]?$"
)
_DIRECTIVE = re.compile(
    r"^[A-Z][A-Za-z .-]{0,80}(?:Directive|Regulation)\s+(?:[()A-Z]{2,7}\s*)?\d{2,4}/\d{1,5}/[A-Z]{2,6}[.]?$"
)
_LAW_TITLE = re.compile(
    r"^[「『〈<][^『「<>』」]{2,68}(?:법|시행령|규칙|명령|조례)[」』〉>]"
    r"\s*(?:[,，]?\s*(?:19|20)\d\d[.]?|[(（].{1,85}[)）][.]?)?$"
)
_CLASSIC = re.compile(r"^[「『〈<《][一-鿿豈-﫿가-힣 ·]{2,48}[」』〉>》]\s*[(（][^()（）]{2,100}[)）][.]?$")


def classify(e):
    """A reading by itself is not enough. Require a recognizable entry start."""
    s = _NUMBER.sub("", source.MARK.sub("", e.raw)).strip()
    if source.CANON_ROW.fullmatch(s) and e.printed and len(e.standalone) >= 2:
        return "catalogue"
    if re.match(
        r"(?i)^(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z.]*\s+"
        r"\d{1,2},?\s+(?:19|20)\d\d|(?:검색|접속|열람)일?\s*[:：])",
        s,
    ):
        return ""
    if re.search(
        r"(?i)(?:\((?:last\s+)?(?:visited|accessed|retrieved|열람|접속|검색)[^)]{0,40}$|"
        r"[:：]\s*(?:대법원|헌법재판소)\s*(?:19|20)\d\d[.]$)",
        s,
    ) or re.match(r"(?i)^(?:report by the|(?:이|본)\s*(?:논문|연구|글)(?:은|는|에서))\s", s):
        return ""
    if LINK.search(s) and len(re.findall(r"https?://", s, re.IGNORECASE)) > 1:
        return ""
    doi = _FULL_DOI.search(s)
    body = s[: doi.start()] if doi else s
    if (
        e.printed
        and len(e.standalone) >= 2
        and re.fullmatch(
            r"[가-힣]{2,14}(?:부|은행|청|처|공사|부처|원),\s*[^.!?\n]{1,45}(?:[.，,]\s*각\s*연도|자료)[.]?",
            s,
        )
    ):
        return "record"
    if (
        e.printed
        and len(e.standalone) >= 2
        and re.fullmatch(
            r"[가-힣 ·ㆍ]{2,65}(?:법|시행령|시행규칙|법률)[.]\s*(?:[가-힣]{1,16}령|법률)\s*제\s*\d+호[.,]?",
            s,
        )
    ):
        return "statute"
    if (
        e.printed
        and len(e.standalone) >= 2
        and len(body) > 25
        and SITE.search(s)
        and re.search(r"(?i)[,，.]\s*URL\s*:\s*https?://", body)
    ):
        body = re.sub(r"(?i)\bURL\s*:\s*", "", body)
    if (
        not body.strip()
        or source.profile(e.raw)
        or _BAD.search(body)
        or source.NOTICE.match(e.token[:60])
        or source.STOP.fullmatch(e.token)
        or len(e.token) > 850
    ):
        return ""
    if _UNSAFE_START.search(s) and re.match(
        r"(?i)^(?:results?|conclusions?|background|discussion|purpose|methods?|"
        r"objectives?|manuscript|received|revised|abstract|submitted)\s*[:：]",
        s,
    ):
        return ""
    if re.search(
        r"(?:판결|결정)(?:은|는|에서|에서는)\s|(?:있다|판시하였다|판단하였다|생각된다|것이다)[.]$", s
    ):
        return ""
    if re.match(
        r"^(?:법률및표준|기타자료|법령및판례|판례|법령자료|인터넷자료|참고자료|약어|보고서|단행본|논문류)$",
        e.token,
    ):
        return ""
    if e.printed and e.standalone:
        if re.search(r"신문|언론|보도|뉴스", e.tag) and re.fullmatch(
            r"[가-힣A-Z· ]{2,18}\s+(?:19|20)\d\d[/.-]\d{1,2}[/.-]\d{1,2}[.]?", s
        ):
            return "press_date"
        if len(e.standalone) >= 2:
            if re.match(r"^\d{2,3}(?:st|nd|rd|th) Congress\s*[(]\d{4}-\d{4}[)]", s) and COMPLETE.search(s):
                return "statute"
            if re.fullmatch(r"[가-힣· ]{1,76}법(?:률)?\.\s*법률\s*제\s*\d{1,6}\s*호[.]?", s):
                return "statute"
            if (
                re.fullmatch(r".{2,80}法律」?\s*[(（](?:平成|令和|昭和).{2,30}法律第.+号[)）][.]?", s)
                or re.match(r"^Nghị quyết số \d{1,3}-NQ/[A-Z]{2,}", s)
                and COMPLETE.search(s)
                or re.match(r"^[가-힣]{2,18}\((?:U\.S\. Code|CFR)\)\s+.*(?:Chapter|Part) \d+", s)
            ):
                return "statute"
            if re.match(
                r"^[가-힣 ·]{2,45}[(（](?:19|20)\d\d[-~–](?:19|20)\d\d[)）][.]", s
            ) and COMPLETE.search(s):
                return "publication"
            if re.fullmatch(
                r"[가-힣A-Za-z ·]{2,30}(?:통계지표|지표|증언|인터뷰|방송연구)(?:,\s*[가-힣]+)?[.]?", s
            ) or re.fullmatch(
                r"[가-힣 ]{2,46}(?:홈페이지\s*[(（][^()（）]{2,50}[)）]|보도자료,\s*.+참고[.]|"
                r"제\d+차.{1,7}차\s*.+기본계획)[.]?",
                s,
            ):
                return "record"
            if re.fullmatch(
                r"([A-Za-z가-힣][\w가-힣. -]{1,49}),\s*from\s+(?:[\w-]+\.){1,5}[A-Za-z]{2,6}/\S+,\s*\1[.]?",
                s,
            ):
                return "directory"
            if re.match(
                r"^\.?\s*(?:19|20)\d\d[a-z]?[.]\s+.{6,200}[.]\s*[A-Z][\w., -]{2,34}:\s*[^:]{2,69}[.]$", s
            ):
                return "ditto"
    if re.fullmatch(r"[가-힣 ·0-9]{2,48}(?:선거공보|선거공약집)[.。]?", s):
        return "record"
    if re.match(
        r"^[가-힣]{2,10}(?:지방|고등)법원(?:\s+[가-힣]+지원)?\s+(?:19|20)\d\d[.년].{0,20}선고\s+\d{2,4}[가-힣]+\d+",
        s,
    ):
        return "judgment"
    if re.match(r"^(?:헌재|대법원|헌법재판소)\s*(?:19|20)\d\d[.년]", s):
        return "judgment"
    if (
        BULLET.match(e.raw)
        and len(e.standalone) >= 2
        and re.search(r"외교문서|아카이브|사료", e.tag)
        and len(e.token) >= 14
        and re.search(r"\d", s)
    ):
        return "record"
    if (
        e.printed
        and e.standalone
        and re.search(r"경전|전적|원전|문헌|고전", e.tag)
        and re.fullmatch(
            r"(?:[一-鿿]{2,10}\s*\d+\s*[,，]\s*)?『[^『』]{2,48}』\s*(?:\d+\s*권|권\s*\d+)[.]?", s
        )
    ):
        return "catalogue"
    if e.printed and len(e.standalone) >= 2:
        if (
            re.match(r"(?:Council\s+)?(?:Directive|Regulation)\s+(?:\(?EU\)?\s+)?\d{2,4}/\d{1,5}\b", s)
            and YEAR.search(s)
            and COMPLETE.search(s)
        ):
            return "statute"
        if (
            re.search(r"법률|법령|판례", e.tag)
            and re.search(r"(?:법|法|시행령|시행규칙|조례|条例)", s)
            and re.search(r"\((?:[\w-]+\.)+(?:kr|cn|gov|org)\)$", s)
        ):
            return "statute"
        if re.fullmatch(r"(?:국가통계\s*포털|통계청|국가통계포털)[,，]\s*.{5,85}[.。]", s):
            return "record"
        if re.match(r"^[A-Z](?:[.]\s*[A-Z]){0,3}[.]\s+[A-Z][A-Za-z]+,\s*[“\"]", s) and re.search(
            r"Vol[.]?\s*\d+,\s*No[.]?\s*\d+[.]?$", s, re.IGNORECASE
        ):
            return "publication"
        if re.search(r"신문|자료|사료", e.tag) and re.fullmatch(
            r"(?:(?:[A-Z][a-zA-Z]*\s+){1,4}(?:News|Times|Chronicle|Post|Herald|Gazette)|"
            r"[A-Z][a-zA-Z]+\s*\([A-Z][a-zA-Z]+\),\s*.+\bVol[.]\s*[\d, ]+)",
            s,
        ):
            return "record"
        if re.match(r"^[_─—―]{2,}\s*[.,(（]?\s*(?:19|20)\d\d", s) and COMPLETE.search(s):
            return "publication"
    if e.printed and len(e.channels) >= 2:
        if (not doi or not e.standalone) and journal_fields(s):
            return "doi_publication" if doi else "publication"
        if (
            doi
            and len(key(body)) >= 26
            and (
                _WESTERN_AUTHOR.match(body)
                or source.AUTHOR_YEAR.match(body)
                or re.match(r"^[가-힣][^()]{1,120}\((?:19|20)\d\d\)", body)
            )
        ):
            return "doi_publication"
        if _UNPREFIXED_SITE.match(s):
            return "site"
        if _DIRECTIVE.fullmatch(s) or _LAW_TITLE.fullmatch(s):
            return "statute"
        if _CLASSIC.fullmatch(s):
            return "catalogue"
        if re.match(r"^(?:BGHSt|BVerfGE|BVerwGE|BGHZ)\s+\d+,\s*\d+", s):
            return "judgment"
        if len(e.standalone) >= 2:
            if _KOREAN_SOURCE.match(s) and COMPLETE.search(s):
                return "publication"
            if re.match(
                r"^[A-ZÀ-Þ][a-zA-ZÀ-ž/-]{2,76},\s+.{5,280}(?:[A-Z][A-Za-z-]{1,15}\s+)?"
                r"(?:19|20)\d\d,\s*\d+(?:\s+ff?)?\.?$",
                s,
            ):
                return "publication"
            if re.match(
                r"^[A-ZÀ-Þ][^,]{1,42}, .{15,450}(?:Vol\.?|No\.?|\d+\(\d+\))"
                r".{0,26}\d+\s*[-–]\s*\d+\.?$",
                s,
                re.IGNORECASE,
            ):
                return "publication"
    if (
        _HOLDING.fullmatch(s)
        or _CODE.fullmatch(s)
        or re.fullmatch(r"[『「〈《][^『」』]{2,72}[』」〉》]\s*T\d{1,3}[ab]?[.]?", s)
    ):
        return "catalogue"
    if (
        _LAW_ID.match(s)
        or _REGULATION.fullmatch(s)
        or re.match(r"^[가-힣\s]{3,56}(?:규칙|규정)\s*\[별표", s)
    ):
        return "statute"
    if _FULL_CASE.search(s):
        return "judgment"
    if _PRESS.fullmatch(s) or re.fullmatch(
        r"[一-鿿豈-﫿]{1,12}[，,]\s*[<『〈《][^>』〉》]+[〉>』》][.。]?", s
    ):
        return "archive"
    if LINK.search(s) and not SITE.search(s):
        return ""
    if LINK.search(s) and (
        re.search(r"[(（](?:검색|열람|접속)[^()）]{0,25}$", s)
        or re.search(r"\d{4}/\d{0,2}$", s)
        or s.endswith(("=", "&", "%", "?", "_"))
    ):
        return ""
    if (
        re.fullmatch(r"<https?://[^\s<>]+>[.]?", s, flags=re.IGNORECASE)
        and e.printed
        and len(e.standalone) >= 2
        and not re.search(r"doi\.org/", s, re.IGNORECASE)
    ):
        return "link"
    if _URL_START.match(s):
        if not SITE.search(s) or len(e.token) < 12 or s.endswith(("-", "=", "&", "%", "?", "_")):
            return ""
        if re.match(r"^[<(（]", s) or re.search(r"(?i)doi\.org/|doi:\s*10\.", s):
            return ""
        if _LABEL_URL.match(s) or re.fullmatch(r"https?://\S+\s+/\s+[A-Za-z][A-Za-z0-9 .-]{1,48}", s):
            return "directory"
        return "link"
    if re.fullmatch(r"[「『<〈《][一-鿿豈-﫿⺀-⿿]{2,45}[〉>』」》][.。]?", s) or re.fullmatch(
        r"[가-힣一-鿿豈-﫿 ]{2,40}(?:훈령|규칙|령|실록|인터뷰자료|사료|관보|연보|"
        r"회보|일지|통계|공보|증언|인터뷰|통신)(?:\d+)?[.。]?",
        s,
    ):
        return "archive"
    if re.search(r"(?:[「『].+?[」』]\s*제\d+조|[가-힣]+법\s*제\d+조)", s):
        return "statute"
    if _ARCHIVE.fullmatch(s) and not YEAR.search(s):
        return "archive"
    if len(e.token) < 4:
        return ""
    if (
        not LINK.search(s)
        and len(s) < 145
        and _LEGAL_DOC.search(s)
        and (_ORDINARY.match(s) or re.search(r"법\s*제\d+조", s))
    ):
        return "statute"
    if _LEGAL.search(s):
        return "case"
    link = LINK.search(s)
    if (
        link
        and len(key(s[: link.start()])) >= 3
        and not re.match(
            r"^(?:검색일?|접속일?|검색날짜|열람일?|retrieved|available|출처|참조)\s*[:(：\d\s]",
            s,
            re.IGNORECASE,
        )
    ):
        return "web"
    if BULLET.match(e.raw) and YEAR.search(s) and _PUBLICATION_END.search(s) and "," in s:
        return "bullet"
    if BULLET.match(e.raw) and any(mark in s for mark in ("『", "「", "《", "〈", "“", '"')):
        return "bullet"
    if _BOOK_TITLE.match(s) and s.endswith(("』", "》")):
        return "book"
    if len(e.standalone) >= 2 and re.search(r"[(（](?:n\.d\.?|무연도|연도미상)[)）]", s, re.IGNORECASE):
        return "undated"
    if (
        len(e.standalone) >= 2
        and re.search(r"약호|원전|원자료|사료|고문헌", key(e.tag))
        and re.search(r"(?:[A-Z]\w*[: ]|[一-鿿]{2,})", s)
        and not LINK.search(s)
    ):
        return "record"
    if (
        not LINK.search(s)
        and len(e.standalone) >= 2
        and len(e.token) >= 22
        and YEAR.search(s)
        and (
            re.match(r"^[가-힣一-鿿A-ZÀ-Þ][^.?!]*?[,，]\s*.*?[,，]\s*(?:19|20)\d\d\.?$", s)
            or re.match(r"^[가-힣一-鿿A-ZÀ-Þ][^!?\n]{1,60}[(（](?:19|20)\d\d[a-z]?[)）]", s)
        )
    ):
        return "publication"
    if (
        not LINK.search(s)
        and YEAR.search(s)
        and len(e.standalone) >= 2
        and _PUBLICATION_END.search(s)
        and re.match(r"^(?:[A-ZÀ-Þ]|(?:von|van|de)\s|[<〈『《][一-鿿豈-﫿])", s)
        and len(e.token) >= 19
        and (s.count(",") >= 2 or bool(re.match(r"[<〈『《]", s)))
    ):
        return "publication"
    if not YEAR.search(s) or len(e.token) < 11 or _UNSAFE_START.search(s) or _ACCESS.search(s):
        return ""
    if (
        len(e.standalone) >= 2
        and e.printed
        and 18 <= len(e.token) <= 320
        and re.match(r"^[A-ZÀ-Þ가-힣一-鿿][A-Za-zÀ-ž가-힣一-鿿.,'\-·/ &]{1,62}[,，.:]\s*", s)
        and re.search(r"(?i)(?:vol[. ]|no[. ]|pp[. ]|press\b|journal\b|논문|출판|출판사|학회|학보)", s)
        and _PUBLICATION_END.search(s)
    ):
        return "publication"
    if _START_YEAR.match(s) and (
        re.search(r"[(（]\s*(?:19|20)\d\d", s) or re.search(r"[,，.:;･·ㆍ]", s[: YEAR.search(s).start()])
    ):
        return "dated"
    if re.search(r"^(?:[가-힣一-鿿豈-﫿\w .·ㆍ,–&·\-]{1,54})[,，.]\s*[『「〈《“\"]", s):
        return "quoted"
    if BULLET.match(e.raw) and re.search(r"[,.:，]", s):
        return "bullet"
    if re.search(r"^[가-힣一-鿿A-Z][^()]{1,52}[(（]\s*(?:19|20)\d\d[.)）]", s):
        return "dated"
    return ""


def separable(e, j, runs):
    """Boundary proof for an existing row. Do not suppress a valid work
    just because its full citation includes a DOI or publication URL.
    """
    if sufficient(e, j, runs):
        return True
    if (
        e.printed
        and len(e.channels) >= 2
        and len(e.lines) >= 2
        and e.lines[-1].p == e.page + 1
        and re.match(r"^[A-Z][a-zA-Z-]+,\s*[A-Z]\.", e.raw)
        and re.fullmatch(r"\d{1,4}\(\d+\),\s*(?:19|20)\d\d[.]?", e.lines[-1].text)
    ):
        return True
    if (
        not e.printed
        or not e.channels
        or source.profile(e.raw)
        or source.NOTICE.match(e.token)
        or source.STOP.fullmatch(e.token)
        or _NUMBER.match(e.raw)
        or len(e.token) < 9
    ):
        return False
    s = source.MARK.sub("", e.raw)
    if re.match(
        r"(?i)^(?:retrieved|available|https?://(?:dx\.)?doi\.org|doi\s*[:.]|검색일|접속|열람|"
        r"vol[.]|no[.]|pp?[.]|[(/<]?www\.|[(/<]?https?://)",
        s,
    ):
        return False
    if not re.match(r"^(?:[가-힣一-鿿豈-﫿A-ZÀ-Þ_『「〈《“]|[(（](?:재|사|주|19|20)|[.]\s*(?:19|20))", s):
        return False
    if not (e.standalone or len(e.lines) >= 2 and len(e.channels) >= 2):
        return False
    if LINK.search(s) and not re.search(r"(?i)doi\.org/", s):
        return False
    core = re.split(r"(?i)(?:https?://(?:dx\.)?doi\.org/|doi\s*:|https?://)", s)[0]
    if not YEAR.search(core):
        return bool(
            len(e.standalone) >= 2
            and re.match(r"^[A-ZÀ-Þ가-힣][^,]{1,48},", s)
            and re.search(r"(?i)\b(?:vol|no|pp)\s*\.?\s*\d", s)
            and re.search(r"\d+\s*[-~–]\s*\d+\.?$", s)
        )
    if len(key(core[: YEAR.search(core).start()])) < 2 and not re.match(r"^[_.,(（]", core):
        return False
    if not re.search(
        r"(?:[(（]\s*(?:19|20)\d\d[a-zA-Z]?[)）]|[,.\s]\s*(?:19|20)\d\d|(?:19|20)\d\d[.년])", core
    ):
        return False
    return bool(
        YEAR.search(s)
        and len(e.token) >= 11
        and (COMPLETE.search(s) or len(e.standalone) >= 2)
        and (re.search(r"[,.:·『「(（“]", s) or len(e.standalone) >= 2)
    )


def independently_printed(group, entries, text):
    """Lossless split of an existing list with complete independent starts.

    Never use these weaker formats for adding a new source. A publication
    year in a journal fragment, a DOI, or a translated title cannot by itself
    establish the start of a new work.
    """
    if len(group) < 2 or group[-1] - group[0] + 1 != len(group):
        return False
    parts = [entries[j] for j in group]
    if "".join(e.token for e in parts) != text:
        return False
    if any(
        not e.printed
        or len(e.channels) < 2
        or not e.standalone
        or sequence_number(e.raw)
        or len(e.token) < 10
        or re.match(
            r"(?i)^(?:[(（]?translate|translation|doi|retrieved|available|accessed|from\s|source:|in:|https?://|www[.]|검색일|원문|출처|참고자료)",
            e.raw,
        )
        or re.search(r"(?i)(?:\bthe|\bof|\band|\bfor|\bin|\bto|\bat|\bor|\bon|[-:])$", e.raw)
        or source.NOTICE.match(e.token)
        or source.profile(e.raw)
        for e in parts
    ):
        return False
    if (
        len(parts) >= 3
        and sum(e.kind == "record" for e in parts) >= max(2, len(parts) - 2)
        and all(
            len(e.standalone) >= 2
            and COMPLETE.search(e.raw)
            and (
                e.kind == "record"
                or re.fullmatch(r"[가-힣 ]{2,42}(?:자료|시스템|보도자료|공고|보고서)[.]", e.raw)
                or re.fullmatch(
                    r"[가-힣 ]{2,42}.{0,120}[(（](?:19|20)\d\d[./]\s*\d\d?[./]\s*\d\d?[.]?[)）][.]?", e.raw
                )
            )
            for e in parts
        )
    ):
        return True
    for i, e in enumerate(parts):
        s = source.MARK.sub("", e.raw).strip()
        before = LINK.split(s, maxsplit=1)[0].strip("(<（〈 [")
        label = key(before)
        y = YEAR.search(before)
        website = (
            LINK.search(s)
            and SITE.search(s)
            and len(label) >= 4
            and not re.match(
                r"(?i)^(?:url|vol|pp|no|access|available|online|retrieved|출처|접속|검색|열람|doi)\b",
                before,
            )
            and not re.search(r"(?i)doi[.]org/|[?=&%-]$", s)
            and (
                len(e.standalone) >= 2
                or y
                and len(label) >= 15
                or len(e.channels) >= 2
                and e.kind == "web"
                and bool(re.match(r"^[≪『〈]", s))
            )
        )
        agency = (
            len(e.standalone) >= 2
            and re.match(
                r"^[가-힣 ]{2,24}(?:위원회|관리원|연구원|정보원|개발원|교육원)[(（](?:19|20)\d\d[)）]", s
            )
            and re.search(r"(?:공사|정보원|연구소|교육원|통계|발표|보고서|연구원|개발원)$", s)
        )
        if not website and not y:
            return False
        if not website and (
            len(key(before[: y.start()])) < 2
            and not re.match(r"^_{2,}", before)
            or not re.match(r"^[A-ZÀ-ÞА-Я가-힣一-鿿『≪〈‘「_]", before)
            or re.match(
                r"(?i)^(?:pp|vol|no|issue|pages?|journal of|proceedings of|editor|press|publisher)\b",
                before,
            )
            or not re.search(r'[,，.「『“"〈<:(（]', before)
            or len(label) < 14
            or not (
                agency
                or COMPLETE.search(s)
                or re.search(r"[.。』」”〉]$", s)
                or len(e.standalone) >= 2
                and re.search(r"(?:통계|연구원|연구소|교육원|대학교|출판사|개발원)$", s)
            )
        ):
            return False
        if (
            i
            and not boundary(parts[i - 1], e)
            and not (
                len(parts[i - 1].standalone) >= 2
                and len(e.standalone) >= 2
                and bool(website)
                and re.search(
                    r"(?:연구원|연구소|공사|정보원|개발원|대학교|보도자료|현황 발표|학회지|출판사)$",
                    parts[i - 1].raw,
                )
            )
        ):
            return False
    return True


def boundary(left, right):
    """A new OCR line alone is not a complete new bibliographic work."""
    a = left.raw
    if right.kind == "link" and not LINK.search(a):
        return False
    if (
        left.kind in {"publication", "dated"}
        and right.kind == "web"
        and YEAR.search(a)
        and len(left.standalone) >= 2
        and len(right.standalone) >= 2
        and re.match(r"^[가-힣A-Z][^/]{2,55}[(（](?:www\.|https?://)", right.raw)
        and left.uid != right.uid
    ):
        return True
    if not LINK.search(a) and re.search(r"(?i)(?:\b(?:the|in|of|or|for|and|to|a|an|with|by)|[-/,])$", a):
        return False
    if (
        re.match(r"(?i)^(?:i\d{3}[-.]ecn[-.]|issn\b|isbn\b|doi\b|검색일|열람일)", right.raw)
        or re.match(r"^[a-z]", right.raw)
        and right.kind not in {"link", "directory", "web"}
    ):
        return False
    if COMPLETE.search(a) or left.kind in {
        "book",
        "record",
        "archive",
        "catalogue",
        "statute",
        "judgment",
        "case",
    }:
        return True
    if LINK.search(a) and left.kind in {"web", "directory", "link"}:
        return True
    return (
        len(left.standalone) >= 2
        and len(right.standalone) >= 2
        and bool(re.search(r"^\S.{0,52}(?:[(（](?:19|20)\d\d|[,，.]\s*(?:19|20)\d\d)", right.raw))
    )


def clusters(entries):
    """A run of self-contained URLs or titles is distinct from an isolated continuation."""
    runs = Counter()
    for family in (
        {"link", "web", "directory"},
        {"catalogue", "book", "bullet", "archive"},
        {"case"},
        {"press_date"},
    ):
        chain = []
        for j, e in enumerate(entries):
            if e.kind not in family or not e.channels or chain and e.page > entries[chain[-1]].page + 1:
                for k in chain:
                    runs[k] = len(chain)
                chain = []
            if e.kind in family and e.channels:
                chain.append(j)
        for k in chain:
            runs[k] = len(chain)
    return runs


def sufficient(e, j, runs):
    if not e.kind or not e.channels:
        return False
    s = e.raw.strip()
    if _NUMBER.match(s):
        return False
    if e.kind == "bullet" and not COMPLETE.search(s) and not YEAR.search(s):
        return False
    if (
        source.AUTHOR_YEAR.match(s)
        and len(e.channels) >= 2
        and len(e.token) > 15
        and (COMPLETE.search(s) or re.search(r"대학교|학위논문|대학원", s))
        and (e.standalone or len(e.lines) >= 2)
        and not LINK.search(s)
    ):
        return True
    if not e.printed:
        if e.kind == "web":
            return bool((_MEDIA.fullmatch(s) and _SOURCE_LABEL.search(key(e.tag))) or _NAMED.fullmatch(s))
        if e.kind not in ("catalogue", "archive", "book", "bullet"):
            return bool(
                len(e.channels) >= 2
                and _START_YEAR.match(s)
                and COMPLETE.search(s)
                and re.match(r"^[가-힣一-鿿A-Z]", s)
                and len(e.token) >= 20
                and re.search(r"논문|연구|출판|[A-Za-z ]+,\s*\d+|[0-9]\s*[-–~]\s*[0-9]", s)
            )
    if (
        e.printed
        and len(e.standalone) >= 2
        and e.kind in {"publication", "dated"}
        and YEAR.search(s)
        and not LINK.search(s)
        and _START_YEAR.match(s)
        and re.search(
            r"(?:[.]\s*(?:[A-Z][\w-]+\s+){1,5}(?:Education|Press|Publisher|University)|"
            r"[,.:]\s*[가-힣]{1,8}(?:출판사|출판부|학술원|문화사|현재|연구원|연구소|서원|사))$",
            s,
        )
    ):
        return True
    if (
        e.printed
        and len(e.standalone) >= 2
        and e.kind in {"publication", "dated"}
        and len(e.token) >= 18
        and YEAR.search(s)
        and not LINK.search(s)
        and (
            re.search(r"(?:연구원|학위논문|대학원\s*(?:박사|석사)논문|출판부|연구소|\d+\s*[-–]\s*\d+,)$", s)
            or re.match(r"^[A-Z][^,]{2,60},\s*(?:18|19|20)\d\d,\s*.+,\s*[A-Z][\w ]+:\s*[A-Z][\w ]+$", s)
        )
    ):
        return True
    if e.kind == "press_date":
        return bool(e.standalone and (len(e.channels) >= 2 or runs[j] >= 3))
    if (
        e.kind in {"archive", "book", "bullet"}
        and BULLET.match(s)
        and e.standalone
        and e.printed
        and re.search(r"사료|고전|원전", e.tag)
        and re.fullmatch(r"(?:[一-鿿豈-﫿]{1,10}[\s,，]+)?『[^『』]{2,50}』[.]?", source.MARK.sub("", s))
    ):
        return True
    if e.kind == "ditto":
        return False
    if e.kind == "doi_publication":
        return bool(e.printed and len(e.channels) >= 2 and (e.standalone or len(e.lines) > 1))
    if e.kind == "site":
        return len(e.standalone) >= 2 or len(e.lines) > 1 and len(e.channels) >= 2
    if e.kind == "judgment":
        return bool(
            e.printed and len(e.channels) >= 2 and (e.standalone or _SOURCE_LABEL.search(key(e.tag)))
        )
    if e.kind == "directory" and e.printed and runs[j] >= 3 and len(e.channels) >= 2 and e.standalone:
        return True
    if e.kind in {"directory", "statute", "undated", "record"}:
        return len(e.standalone) >= 2
    if e.kind == "link":
        if s.startswith("<") and re.search(r"기타|자료|인터넷", e.tag) and len(e.standalone) >= 2:
            return True
        if re.search(
            r"(?i)(?:riss\.kr/|kstudy\.com/|dbpia\.co\.kr/|accesson\.kr/|kci\.go\.kr/|scholar\.kyobo)", s
        ):
            return False
        return (
            runs[j] >= 3
            or (runs[j] >= 2 and len(e.standalone) >= 2)
            or _SOURCE_LABEL.search(key(e.tag))
            and len(e.standalone) >= 2
        )
    if e.kind == "archive":
        if len(e.standalone) >= 2 and re.fullmatch(
            r"[一-鿿豈-﫿]{2,12}[\s,，]+[『「<〈《][^『「>』」]{2,45}[』」>〉》][.]?", s
        ):
            return True
        return bool(
            (runs[j] >= 3 or PRIMARY.search(key(e.tag)))
            and len(e.channels) >= 2
            and (e.standalone or BULLET.match(s))
        )
    if e.kind == "catalogue":
        return len(e.channels) >= 2
    if e.kind == "bullet" and _PUBLICATION_END.search(s) and len(e.channels) >= 2 and YEAR.search(s):
        return True
    if e.kind in {"bullet", "book"}:
        return runs[j] >= 2 and (len(e.channels) >= 2 or len(e.token) >= 14)
    if e.kind == "case":
        return (
            runs[j] >= 2
            or e.printed
            and len(e.standalone) >= 2
            and re.search(r"(?i)\bApplication\s+no[s]?\.\s*\d+/\d+", s)
        ) and bool(COMPLETE.search(s))
    if e.kind == "web":
        if (
            e.printed
            and len(e.standalone) >= 2
            and SITE.search(s)
            and not _NUMBER.match(s)
            and (
                re.match(
                    r"^[『「〈《≪][^」』〉》≫]{2,90}[」』〉》≫][. ,，]*[〈<(（]?https?://", s, re.IGNORECASE
                )
                or re.match(r"^[ぁ-ヿ一-鿿⺀-⿿][^/]{2,82}[(（ ,.]https?://", s, re.IGNORECASE)
                or re.match(r"^[a-z\d][^/]{1,46}(?:홈페이지|\s+)[(（]https?://", s)
            )
            and not re.search(r"(?i)(?:retrieved|출처|accessed|[?&=%_-]$)", s)
        ):
            return True
        if (
            len(e.lines) == 2
            and e.printed
            and len(e.channels) >= 2
            and not LINK.search(e.start.text)
            and _URL_START.match(e.lines[-1].text)
            and not YEAR.search(e.start.text)
        ):
            return True
        if (
            e.printed
            and len(e.standalone) >= 2
            and len(e.token) > 12
            and re.match(r"^[가-힣A-Z一-鿿]", source.MARK.sub("", s))
        ):
            return True
        if len(e.standalone) >= 2 and re.match(r"^[가-힣A-Z一-鿿0-9]", source.MARK.sub("", s)):
            label = s[: LINK.search(s).start()].strip("[(（ ,．.<>")
            if 3 <= len(key(label)) <= 62 and not re.search(
                r"(?:접속|검색|페이지|참고|이용일|^Available|^Retrieved)", label
            ):
                return True
        return (
            len(e.channels) >= 2
            and bool(COMPLETE.search(s))
            and bool(e.standalone or BULLET.match(s) or len(e.lines) > 1)
            and bool(re.search(r"검색|접속|열람|[『」』‘’“”]|인터넷|발행", s) or BULLET.match(s))
        )
    return (
        bool(COMPLETE.search(s))
        and (len(e.channels) >= 2 or len(e.token) >= 26)
        and (e.standalone or BULLET.match(s) or len(e.lines) > 1 and len(e.channels) >= 2)
    )


def bounded(entries, j, anchored):
    """A short author-year entry between two printed anchors can be
    genuine even if the other channels used variant Han characters.
    """
    e = entries[j]
    if (
        not e.printed
        or j - 1 not in anchored
        or j + 1 not in anchored
        or not e.channels
        or not e.standalone
        or sequence_number(e.raw)
        or not COMPLETE.search(e.raw)
        or e.kind not in {"publication", "dated", "quoted", "archive", "catalogue"}
    ):
        return False
    if entries[j - 1].tag != e.tag or entries[j + 1].tag != e.tag:
        return False
    if e.kind in {"archive", "catalogue"}:
        if e.kind == "catalogue" and "경전" in e.tag and re.match(r"^[一-鿿]{2,6}\s*\d{1,4}\s*,", e.raw):
            prefix = re.match(r"^[一-鿿]+", e.raw)[0]
            return entries[j - 1].raw.startswith(prefix) and entries[j + 1].raw.startswith(prefix)
        return len(e.channels) >= 2 and entries[j - 1].kind == e.kind == entries[j + 1].kind
    return bool(
        re.match(r"^[一-鿿豈-﫿가-힣][^,，(（]{1,36}[,，(（]\s*(?:19|20)\d\d", e.raw) and len(e.token) >= 12
    )


def _web_fields(r, entry, content):
    """Keep site names as titles and access dates out of publication data."""
    r["layout"] = "url"
    available = re.fullmatch(
        r"(?i)(.{10,230}?)\s+Available:\s*(?:https?://)?[\w.-]+\.[a-z]{2,}/\S+", content
    )
    if available and sequence_number(entry.raw) and not YEAR.search(available[1]):
        r.update(title=available[1].rstrip("."), authors=[], authors_raw=None, year=None)
        return
    before = LINK.split(content, maxsplit=1)[0].strip()
    # An embedded quotation in a dated news headline is part of the
    # title. The full date and the publication after it belong elsewhere.
    press = re.fullmatch(
        r"([가-힣]{2,5}(?:,\s*[가-힣]{2,5})*)[.]\s*\(((?:19|20)\d\d)[.]\s*\d{1,2}[.]\s*"
        r"\d{1,2}[.]?\)[.]?\s*(.{6,190}?[.?!…])\s+([가-힣A-Za-z][가-힣 A-Za-z0-9]{1,20})[.]",
        before,
    )
    if press and re.search(r"[가-힣]", press[4]):
        r.update(
            authors=re.split(r",\s*", press[1]),
            authors_raw=press[1],
            year=press[2],
            title=press[3].removesuffix("."),
            source=press[4],
        )
        return
    quoted = re.search(r"[“\"「『]([^”\"」』]+)[”\"」』]", before)
    if quoted:
        r["title"] = quoted[1]
        if not before[: quoted.start()].strip():
            r.update(authors=[], authors_raw=None)
    media = _MEDIA.fullmatch(content)
    site = _NAMED.fullmatch(content)
    if media or site:
        r.update(
            authors=[],
            authors_raw=None,
            title=(media or site)[1],
            source=media[2] if media else None,
            year=None,
        )
    elif entry.kind in {"link", "directory"}:
        label = None
        if entry.kind == "directory":
            tail = re.match(r"(?i)^(?:https?://|www\.)\S+\s+(?:/\s*)?([^()]+)$", content)
            if (match := _DIRECTORY_LABEL.fullmatch(content)) and not YEAR.search(match[2]):
                label = match[2].strip(" .。")
            elif tail and not YEAR.search(tail[1]):
                label = tail[1].strip(" .。")
        # A year embedded in a URL path is not a publication date.
        r.update(authors=[], authors_raw=None, title=label, year=None)
    elif not quoted and not YEAR.search(before):
        label = before.rstrip(" \t,，.。:：(<（")
        if 2 <= len(key(label)) <= 65 and not re.search(
            r"[,，。]|[.]\s|검색|열람|접속|인출|retrieved|available", label, re.IGNORECASE
        ):
            r.update(authors=[], authors_raw=None, title=label, source=None, year=None)
    retrieved = re.search(
        r"((?:19|20)\d{2})\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일\s*(?:접속|검색|열람)", content
    )
    if retrieved and not YEAR.search(content[: retrieved.start()]):
        r["year"] = None


def convert(entry, parse, style, original=None, previous=None):
    number = sequence_number(entry.raw)
    if number:
        style = "bracketed" if entry.raw.startswith(("[", "〔")) else "numbered"
    seed = {"page": entry.page, "box": entry.box, "uid": entry.uid, "num": number, "style": style}
    r = parse(seed, entry.raw)
    content = _NUMBER.sub("", source.MARK.sub("", entry.raw)).strip()
    if entry.kind in {"archive", "record"} and not YEAR.search(content):
        r.update(title=content.strip("『』「」〈〉《》<>。."), authors=[], authors_raw=None, year=None)
    if (
        entry.kind == "publication"
        and (book := _UNDATED_BOOK.fullmatch(content))
        and not YEAR.search(content)
    ):
        r.update(
            authors=re.split(r"(?:[:;&]| and)\s*", book[1]),
            authors_raw=book[1],
            title=book[2],
            source=book[3],
            publisher=book[3],
            year=None,
        )
    if entry.kind == "publication" and len(entry.lines) == 2 and entry.start.p != entry.lines[-1].p:
        imprint = re.fullmatch(
            r"([가-힣]{2,4}),\s*([^,]{8,90})[.]\s*서\s*울:\s*([가-힣]{2,20}),\s*((?:19|20)\d\d)[.]?",
            content,
        )
        if imprint:
            r.update(title=imprint[2], publisher=imprint[3], source=imprint[3], year=imprint[4])
    if entry.kind == "archive":
        work = re.fullmatch(
            r"([一-鿿豈-﫿]{2,12})\s*[,，]\s*[<〈『]([一-鿿豈-﫿 ]{2,35})[>〉』][.]?", content
        )
        if work:
            r.update(authors=[work[1]], authors_raw=work[1], title=work[2], year=None)
    if entry.kind == "site":
        r.update(
            title=_UNPREFIXED_SITE.match(content)[1], layout="url", authors=[], authors_raw=None, year=None
        )
    if entry.kind == "press_date":
        title = re.split(r"\s+(?=(?:19|20)\d\d[-./])", content, maxsplit=1)[0].strip("『』")
        r.update(title=title, source=title, authors=[], authors_raw=None, year=YEAR.search(content)[0])
    if entry.kind in {"case", "judgment", "statute"}:
        r.update(title=content.rstrip(".。"), authors=[], authors_raw=None)
    if entry.kind in {"book", "catalogue"}:
        title = _BOOK_TITLE.match(content.replace("<", "〈").replace(">", "〉"))
        r.update(
            title=title[1] if title else re.split(r"\s*[(（]", content)[0],
            authors=[],
            authors_raw=None,
            year=None,
        )
    if canon := source.CANON_ROW.fullmatch(content):
        r.update(title=canon[1], year=None)
    if entry.kind in {"web", "link", "directory"}:
        _web_fields(r, entry, content)
    if original and key(content).startswith(key(_NUMBER.sub("", original["raw"]))):
        # Restoring the journal at the end of a clipped publication must not
        # turn that journal into part of the already verified article title.
        for name in ("title", "source", "volume", "issue", "pages", "year"):
            old = original.get(name)
            if old and key(str(old)) and key(str(old)) in entry.token:
                r[name] = source.clean(old) if isinstance(old, str) else old
    early = re.fullmatch(
        r"([A-ZÀ-Þ][\w-]+),\s*([A-Z][.]),\s*((?:17|18)\d\d),\s*(.{8,240}),\s*([A-Z][\w &.'-]{2,48})[.]?",
        content,
    )
    if early and not r.get("year") and not r.get("title"):
        r.update(
            authors=[early[1] + " " + early[2].rstrip(".")],
            authors_raw=content[: early.start(3)].rstrip(" ,"),
            year=early[3],
            title=early[4],
            source=early[5],
            publisher=early[5],
        )
    monograph = re.fullmatch(
        r"([A-ZÀ-Þ][a-zA-ZÀ-ž\-]+),\s*((?:[A-Z][.]\s*){1,3}):\s*(.{8,180})[.]\s*"
        r"([A-ZÀ-Þ][a-zA-ZÀ-ž/ -]{2,40}):\s*([^:]+?)\s+((?:19|20)\d\d)[.]?",
        content,
    )
    if monograph:
        r.update(
            authors=[monograph[1] + ", " + monograph[2].strip()],
            authors_raw=monograph[1] + ", " + monograph[2].strip(),
            title=monograph[3],
            source=monograph[4] + ": " + monograph[5],
            publisher=monograph[5],
            year=monograph[6],
        )
    presentation = re.match(
        r"^.{1,150}?\((?:19|20)\d\d\)[.]?\s+(.+?)\s+\[Paper presentation\]", content, re.IGNORECASE
    )
    if presentation:
        r["title"] = presentation[1].strip()
        r["source"] = content[presentation.end() :].lstrip(" .").rstrip(".") or None
    thesis = re.match(
        r"^.{1,145}?\((?:19|20)\d\d\)[.]?\s+(.{6,350}?)\s+"
        r"\((?:master['’]s thesis|doctoral dissertation)\)[.,]?\s+([^()]{3,115})[.]$",
        content,
        re.IGNORECASE,
    )
    if thesis:
        r.update(title=thesis[1], source=thesis[2])
    media = re.match(
        r"^(YouTube|Vimeo),\s*([^,]{2,42}),\s*(.+?),\s*URL\s*:\s*https?://", content, re.IGNORECASE
    )
    if media:
        r.update(authors=[media[2]], authors_raw=media[2], title=media[3], source=media[1], year=None)
    if previous and previous.get("authors"):
        if entry.kind == "ditto" or re.match(r"^_+[.]?\s*(?:19|20)\d\d[.]", content):
            work = re.match(
                r"^_*\.?\s*((?:19|20)\d\d[a-z]?)[.]\s+(.+)[.]\s*([A-Z][\w., -]{2,34}:\s*[^:]{2,69})[.]$",
                content,
            )
            if work:
                r.update(
                    authors=list(previous["authors"]),
                    authors_raw=None,
                    year=work[1],
                    title=work[2],
                    source=work[3],
                )
        ditto = re.match(r"^(?:_+|[─―—]{2,}|-{3,})\s*[,，.]?", entry.raw)
        same = original and original.get("authors") == previous.get("authors")
        if ditto or (same and re.match(r"^[. ]*[(（]?(?:19|20)\d\d[)）.]", content)):
            r["authors"] = list(previous["authors"])
            # Keep the printed dash in raw. The citation index must use
            # the resolved name instead of treating underscores as a name.
            r["authors_raw"] = None
    if BULLET.match(entry.raw):
        # The bullet and ditto rule are evidence in raw, never author names.
        # Only borrow names after the caller established print adjacency.
        if re.match(r"^(?:_{2,}|[─―—]{2,}|-{3,})", BULLET.sub("", entry.raw)):
            r.update(authors=list((previous or {}).get("authors") or ()), authors_raw=None)
        elif r.get("authors_raw"):
            r["authors_raw"] = BULLET.sub("", r["authors_raw"]) or None
        if r.get("authors"):
            names = (BULLET.sub("", s).strip() for s in r["authors"])
            r["authors"] = [s for s in names if key(s) and s not in {"번역", "옮김", "외"}]
    _listed_fields(r, entry.kind, content)
    _independent_fields(r, entry.kind, content)
    if entry.kind in {"publication", "web", "dated", "doi_publication"}:
        _organization_fields(r, content)
    r["confidence"] = {"level": "mid", "source": "reference_coverage"}
    return r


def book_list(row, page):
    """A literal, enumerated list of titles under a primary source heading."""
    raw = row["raw"]
    books = _OLD_BOOK.findall(raw)
    if len(books) < 3 and raw.count("\x03") >= 3:
        # Some PDF font maps yield control characters for the book brackets.
        # Use a complete reading only when all the title letters agree.
        same = next((b for b in page(row["page"])["unified"] if b.get("uid") == row.get("uid")), {})
        for reading in same.get("readings") or ():
            alternate = reading.get("text") or ""
            if key(alternate) == key(raw) and len(_OLD_BOOK.findall(alternate)) >= 3:
                raw = alternate
                books = _OLD_BOOK.findall(raw)
                break
    # An OCR box may include several lines of primary sources. A printed
    # bullet or a terminal list marker does not make it one publication.
    residual = _OLD_BOOK.sub("", source.MARK.sub("", source.clean(raw)))
    if len(books) < 3 or not re.fullmatch(r"[\s,.，。、·;；]*(?:등(?:\s*신문기사)?[.]?)?\s*", residual):
        return []
    keys = [key(b) for b in books]
    if len(set(keys)) != len(keys) or any(not 2 <= len(v) <= 55 for v in keys):
        return []
    view = page(row["page"])
    block = next((b for b in view["unified"] if b.get("uid") == row["uid"]), None)
    if not block or not block.get("box"):
        return []
    x, y, right, bottom = block["box"]
    labels = [
        u
        for u in view["unified"]
        if u.get("type") == "Section-header"
        and u.get("box")
        and (
            abs(u["box"][0] - x) < view["w"] * 0.06
            or source.ref_heading(u.get("main_text") or "")
            and abs(u["box"][0] - x) < view["w"] * 0.31
        )
        and u["box"][1] < y
    ]
    label = max(labels, key=lambda u: u["box"][1]).get("main_text") if labels else ""
    primary = _SOURCE_LABEL.search(key(label)) or re.search(
        r"고전|문헌자료|원자료|기초자료|^\d*자료$", key(label)
    )
    # Under a general References heading, require a literal series of titles
    # with no credits, publication dates or other intervening text.
    if not primary and not (
        source.ref_heading(label or "")
        and all(re.fullmatch(r"『[가-힣一-鿿豈-﫿 \t·()（）]{2,68}』", name) for name in books)
    ):
        return []
    channels = set()
    for reading in block.get("readings") or ():
        found = _OLD_BOOK.findall(reading.get("text") or "")
        seen = [key(s) for s in found]
        for offset in range(len(seen) - len(keys) + 1):
            group = seen[offset : offset + len(keys)]
            if group == keys or (
                primary
                and (len(seen) == len(keys) or len(keys) >= 6)
                and sum(s == k for s, k in zip(group, keys)) >= 0.80 * len(keys)
            ):
                channels.add(reading["ch"])
                break
    if len(channels) < 2:
        return []
    return [
        source.Entry(
            [
                source.Line(
                    row["page"], x / view["w"], y / view["h"], right / view["w"], bottom / view["h"], name
                )
            ],
            uid=row["uid"],
            box=block["box"],
            channels=sorted(channels),
            raw=name,
            token=k,
            printed=False,
            kind="book",
        )
        for name, k in zip(books, keys)
    ]


_UNQUOTED_SOURCES = re.compile(r"^[一-鿿豈-﫿]{2,26}(?:\s*[,，、]\s*[一-鿿豈-﫿]{2,26}){3,}[.。]?$")
_EDITION = re.compile(
    r"^(?:『[가-힣A-Za-z· ]{2,32}』|[가-힣A-Za-z· ]{2,32})\s+(?:19|20)\d\d[./-](?:0?[1-9]|1[012])[./-](?:0?[1-9]|[12]\d|3[01])[.]?$"
)


def inline_list(row, page, entries):
    """Strict printed lists of sources or dated newspaper editions.

    Never infer independent titles from arbitrary comma-separated authors.
    Duplicate editions must keep all their positions in the audit.
    """
    raw = row["raw"].strip()
    if raw.count("『") >= 3 or raw.count("\x03") >= 3:
        result = book_list(row, page)
        if result:
            return result
    has_press = raw.count(";") + raw.count("；") >= 2
    if not has_press and not _UNQUOTED_SOURCES.fullmatch(raw):
        return []
    view = page(row["page"])
    block = next((b for b in view["unified"] if b.get("uid") == row.get("uid")), None)
    if not block or not block.get("box") or row.get("num") or row.get("style") == "footnote":
        return []
    x, y, r, b = block["box"]
    if has_press:
        kind = "press_date"
        # Use the native spelling of an outlet when the complete series of
        # publication dates is identical, one OCR reading agrees throughout
        # and the only differences are single letters in outlet names.
        matches = [e for e in entries if e.uid == row.get("uid") and e.printed and e.channels]
        printed = " ".join(e.raw for e in matches)
        same_dates = re.findall(r"\d+", raw) == re.findall(r"\d+", printed)
        if (
            same_dates
            and printed
            and (
                len(key(printed)) == len(key(raw))
                and sum(a != b for a, b in zip(key(printed), key(raw))) <= 2
                or len(key(printed)) >= 55
                and abs(len(key(printed)) - len(key(raw))) <= 4
                and SequenceMatcher(None, key(printed), key(raw), autojunk=False).ratio() >= 0.95
                and all(len(e.channels) >= 2 for e in matches)
            )
            and all(_EDITION.fullmatch(s.strip()) for s in re.split(r"[;；]", printed))
        ):
            raw = printed
        pieces = [s.strip() for s in re.split(r"[;；]", raw)]
        if not all(_EDITION.fullmatch(s) for s in pieces):
            return []
    else:
        labels = [
            v
            for v in view["unified"]
            if v.get("type") == "Section-header"
            and v.get("box")
            and v["box"][1] < y
            and abs(v["box"][0] - x) < view["w"] * 0.065
        ]
        if not labels or not PRIMARY.search(key(max(labels, key=lambda a: a["box"][1]).get("main_text"))):
            return []
        kind = "archive"
        pieces = [s.strip() for s in re.split(r"[,，、]", raw)]
    channels = {
        rd["ch"] for rd in block.get("readings") or () if rd.get("ch") and key(raw) in key(rd.get("text"))
    }
    printed_press = (
        has_press and raw == printed and channels and matches and all(e.channels for e in matches)
    )
    if len(channels) < 2 and not printed_press:
        return []
    unique = {}
    for j, piece in enumerate(pieces):
        token = key(piece)
        if token in unique:
            unique[token].alternatives.setdefault("repeat_offsets", []).append(j)
            continue
        line = source.Line(row["page"], x / view["w"], y / view["h"], r / view["w"], b / view["h"], piece)
        lines = [line] if not printed_press else [l for e in matches for l in e.lines]
        unique[token] = source.Entry(
            lines,
            uid=row["uid"],
            box=block["box"],
            channels=sorted(channels),
            raw=piece,
            token=token,
            printed=bool(printed_press),
            kind=kind,
        )
    return list(unique.values()) if len(unique) >= 3 else []


def complete_fields(entry, parse, row):
    """Preserve fields already grounded in the same, now complete, entry."""
    raw = entry.raw
    locator = LINK.search(raw)
    if (
        locator
        and not LINK.search(row["raw"])
        and key(raw[: locator.start()]) == key(row["raw"])
        and "<sub>" not in row["raw"]
        and "<sup>" not in row["raw"]
    ):
        raw = row["raw"].rstrip() + " " + raw[locator.start() :]
    if row.get("printed_structure"):
        return dict(row, raw=raw)
    filled = convert(entry, parse, row.get("style") or "authoryear")
    result = dict(row, raw=raw)
    if row.get("uid") != entry.uid:
        result.update(uid=entry.uid, box=entry.box, page=entry.page)
    for field in (
        "title",
        "source",
        "volume",
        "issue",
        "pages",
        "year",
        "publisher",
        "doi",
        "container_title",
    ):
        old = row.get(field)
        if (
            old
            and key(str(old))
            and key(str(old)) in entry.token
            and not (field in {"title", "source"} and LINK.search(str(old)))
        ):
            if isinstance(old, str) and "</su" in old:
                result[field] = source.clean(old)
            continue
        new = filled.get(field)
        if new and key(str(new)) and key(str(new)) in entry.token:
            result[field] = new
        elif old and field in {"title", "source"} and key(str(old)) not in entry.token:
            result[field] = None
    # The parser sometimes consumes an omitted journal name and a
    # supplement number as the final phrase of an article title.
    supplement = re.fullmatch(
        r".{2,190}?\((?:19|20)\d\d[a-z]?\)[.]\s*(.{9,250})[.]\s+"
        r"([A-Z][A-Za-z &\-]{2,65}),\s*(\d+)\s*[(](Suppl[.]?\s*\d+)[)],\s*(\d+[-–]\d+)[.]?",
        raw,
    )
    if supplement:
        result.update(
            title=supplement[1],
            source=supplement[2],
            volume=supplement[3],
            issue=supplement[4],
            pages=supplement[5],
        )
    if not row.get("authors") and filled.get("authors"):
        result.update(
            authors=filled["authors"], authors_raw=filled.get("authors_raw"), et_al=filled.get("et_al")
        )
    return result


_ARTICLE = re.compile(
    r"[‘「『]?[가-힣 ]{2,55}(?:법률|시행령|법|규칙)[’」』]?[. ,]*"
    r"제\s*\d+(?:-\d+)?조(?:\s*[,，~∼～]\s*제\s*\d+(?:-\d+)?조)*[.]?"
)


def _bounded_publication(entries, j, anchors):
    """Recognise isolated works without relying on a four-digit year.

    Only called for independent PDF records read as whole lines by two
    OCR channels. A heading, address or locator alone has no such status.
    """
    e = entries[j]
    s = e.raw.strip()
    if (
        j == 0
        or j + 1 >= len(entries)
        or re.match(
            r"(?i)^(?:[<\[(〈（]?\s*(?:도\s*\d|부록|그림|표\s*\d|사진|그림자료|첨부)|https?://|www\.|doi\b|appendix|fig(?:ure)?\.?\s*\d|pp?\.\s*\d)",
            s,
        )
        or re.search(r"(?i)그림|도판|사진자료|삽화|illustration|table\s*(?:s|\d)", e.tag)
    ):
        return ""
    a, b = entries[j - 1], entries[j + 1]
    if not all(t.printed and t.channels for t in (a, b)):
        return ""
    bracketed = j - 1 in anchors and j + 1 in anchors
    # Require a shared list marker or a catalogue number for short titles.
    if (
        re.match(r"^[●ㆍ○◆▪■]\s*", s)
        and bracketed
        and a.tag == b.tag == e.tag
        and a.raw.startswith(s[0])
        and b.raw.startswith(s[0])
        and re.fullmatch(r".[ ]*[『「〈《][^』」〉》]{2,70}[』」〉》][.,]?", s)
    ):
        return "bullet"
    if re.fullmatch(
        r"(?:[\w가-힣一-鿿]{2,15},\s*)?[『「][^』」]{2,100}[』」],?\s*[\(（]?T\.?\s*\d{1,3}[a-z]?[)）]?[.]?",
        s,
    ) and (
        bracketed
        and any(t.kind == "catalogue" or re.search(r"T[.]?\d{1,3}", t.raw) for t in (a, b))
        or re.search(r"사료|원전|기본자료|원문", e.tag)
        and j + 1 in anchors
    ):
        return "catalogue"
    if re.match(
        r"(?i)^(?:from|at|in|and|by|source|vol|volume|press|university|editor|retrieved|accessed|available|online|translated)\b",
        s,
    ):
        return ""
    if not (bracketed or j - 1 in anchors and j - 2 in anchors or j + 1 in anchors and j + 2 in anchors):
        return ""
    if len(e.token) < 10 or re.search(r"[,，;:–…]$", s):
        return ""
    if bracketed and re.match(r"^[가-힣 ]{2,20}(?:부|위원회|기관|실) 제\d+회 .{4,48}회의록[.]?$", s):
        return "record"
    if (
        re.match(r"^[A-Z][A-Za-z .,&\[\]-]{1,66}\(\d{4}(?:,\s*[A-Za-z]+ \d{1,2})?\)[.] ", s)
        and re.search(r"(?i)(?:retrieved from|press,)\s*https?://", s)
        and len(e.token) >= 44
    ):
        return "web"
    if LINK.search(s):
        return ""
    if re.match(r"^[가-힣][가-힣·ㆍ, ]{1,38}\s*\(\d{1,4}(?:[~–-]\d{1,4})?\)[.]", s):
        if re.search(r"(?:교육부|교육청|개발원|연구소|대학교|출판사|연구원|보고서)[.]?$", s):
            return "publication"
        if bracketed and re.search(r"\d+\s*\(\d+\)\s*[,，]\s*\d+\s*[-–~]\s*\d+[.]$", s):
            return "publication"
    if re.match(r"^[A-ZÀ-Þ][^\d,]{1,44},", s) and re.search(
        r"(?i)(?:university press|[a-z]+ verlag|[a-z]+ press|[a-z]+ edition)[.]$", s
    ):
        return "publication"
    if (
        j - 1 in anchors
        and re.match(r"^[-—_]{3,}[.]\s+[A-Z“\"]", s)
        and YEAR.search(s)
        and len(e.token) > 22
        and COMPLETE.search(s)
        and a.tag == e.tag
        and not LINK.search(a.raw)
    ):
        return "ditto"
    if (
        re.match(r"^[가-힣]{2,5}\.\s", s)
        and len(e.token) >= 24
        and re.search(r"[.] .{2,52}, .{2,28}[.]$", s)
        and s.count(".") >= 3
    ):
        return "publication"
    if re.search(r"국외|해외|외국", e.tag) and (j - 1 in anchors or j + 1 in anchors):
        if (
            re.match(r"^[A-ZÀ-Þ][A-Za-zÀ-ž .’'-]{2,68},\s*[A-ZÀ-Þ]", s)
            and e.tag == a.tag == b.tag
            and len(e.token) >= 24
            and s.endswith(".")
        ):
            return "publication"
        if re.match(r"^[A-ZÀ-Þ]", s) and re.search(r"[, ]n[°º]\s*\d+[.]$", s) and len(e.token) >= 24:
            return "record"
    if not bracketed:
        return ""
    if re.fullmatch(
        r"[가-힣 ]{2,32}(?:교육청|부|원|공사|위원회)[.]\s*.{4,75}(?:통계|연보|보고서|자료|공고|보도자료)[.]",
        s,
    ):
        return "record"
    if re.match(r"^[A-ZÀ-Þ][A-Za-zÀ-ž '’.-]+(?:/[A-ZÀ-Þ][A-Za-zÀ-ž-]+)?,\s+[A-Za-zÀ-ž]", s) and s.endswith(
        "."
    ):
        if len(e.token) >= 14 and re.search(
            r"(?i)(?:\b(?:p+|Rn|S|Nr|no|n°)[. ]*\d+|§\s*\d+|\b\d{4}\b|,\s*in:|,\s*Verlag\b)", s
        ):
            return "publication"
        if (
            re.search(r"(?:국외|해외|외국|서양)", e.tag)
            and len(e.token) >= 18
            and a.tag == e.tag == b.tag
            and len(e.standalone) >= 2
        ):
            return "publication"
    if re.fullmatch(
        r"[A-ZÀ-Þ][A-Za-zÀ-ž. ]{1,55},\s*(?:1[5-9]|20)\d\d,\s*[“\"][^”\"]+[”\"],\s*[A-Z][A-Za-z .-]+", s
    ):
        return "publication"
    if re.fullmatch(r"[A-Z][\w ]+\.\s*Title\s+\d+[.].{5,130}Code[.]", s):
        return "statute"
    return ""


_UNDATED_BOOK = re.compile(
    r"([A-ZÀ-Þ][\w’' -]{1,28}, [A-ZÀ-Þ][\w’' -]{1,24}(?:(?:[:;&]| and)\s*[A-ZÀ-Þ][\w’' -]{1,28}, [A-ZÀ-Þ][\w’' -]{1,24})*)"
    r"\. ([A-Z][^.,]{10,180}), ([A-Z][\w &'-]{2,55})\."
)
_PAGE_RANGE = re.compile(r"\b\d{1,5}\s*[-–~]\s*\d{1,5}\.?(?:\s+10\.\d{4,9}/\S+)?$")


def _complete_source(e):
    """Recognize a second independent start inside one OCR block.

    A publication year by itself is not a boundary. Require an author or
    institution as well as a locator, a named publication, or a dated title.
    """
    s = e.raw.strip()
    if (
        len(e.token) < 10
        or s.count("『") != s.count("』")
        or s.count("「") != s.count("」")
        or re.match(
            r"(?i)^(?:[<〈(（\[]?(?:그림|도\s*\d|사진|표\s*\d|부록|저자|fig(?:ure)?[. ]|appendix|abstract)|"
            r"doi\b|url\b|https?://|www\.|accessed\b|retrieved\b|translated\b|in:|vol[. ]|pp?[. ]|"
            r"journal of\b|proceedings of\b|isbn\b|issn\b|출처|검색일)",
            s,
        )
        or source.NOTICE.match(e.token)
        or source.profile(s)
        or _BAD.search(s)
        or re.search(r"(?i)그림|도판|사진자료|삽화|illustration|부록", e.tag)
    ):
        return ""
    if LINK.search(s):
        label = s[: LINK.search(s).start()].strip("(（.:, ")
        if (
            SITE.search(s)
            and len(key(label)) >= 4
            and not re.search(r"[#%?=&_-]$", s)
            and re.match(r"[A-Z가-힣一-鿿『「]", s)
            and (YEAR.search(label) or re.search(r"누리집|사이트|포털|홈페이지|Website|시스템|센터", label))
        ):
            return "web"
        return ""
    if re.fullmatch(r"[가-힣一-鿿]{2,16},\s*『[^』]{3,72}』", s):
        return "book"
    if re.search(r"[(（]법률\s*제\d+호[)）]$", s):
        return "statute"
    if not (
        COMPLETE.search(s)
        or re.search(r"\s10\.\d{4,9}/\S+$", s)
        or re.search(r"(?:재단|출판부|출판사|연구원|출판공사|대학교)$", s)
    ):
        return ""
    if re.match(r"^[A-Z][A-Za-z .-]+(?:Act|Code)\s*\((?:Codified|Title|section|§)\b", s):
        return "statute"
    if re.match(r"^[A-Z][A-Za-z'’ -]+ [A-Z]{1,4}[.,] ", s) and re.search(
        r"(?:19|20)\d{2};\d+(?:\(\d+\))?:\d+(?:[-–]\d+)?[.]?(?:\s+10\.\d{4,9}/\S+)?$", s
    ):
        return "periodical"
    if re.match(r"^[가-힣]{2,4}(?:[ㆍ·][가-힣]{2,4})+[.]", s) and re.search(
        r"(?i)Vol[.]?\s*\d+\s+No[.]?\s*\d+,\s*p[p.]?\s*\d+[-–]\d+[.]$", s
    ):
        return "publication"
    if re.match(r"^[A-ZÀ-ÞŠ][\w’' -]+, .{2,75}[“\"].{9,}[”\"],", s) and re.search(
        r"(?i)(?:Vol[.]?\s*\d+|\d+[-–]\d+)[.]?$", s
    ):
        return "publication"
    if (
        re.match(r"^[A-ZÀ-ÞŠ가-힣一-鿿А-Я〈『「]", s)
        and _PAGE_RANGE.search(s)
        and re.search(r"(?:[A-Z]{1,4}[,.] |[가-힣]{2,5}[·ㆍ,]|[A-Z][a-z]{1,25}, [A-Z])", s[:90])
        and re.search(r"\d{1,4}(?:\(\d+\))?[,: ]+\s*(?:p+p?[.]?)?\s*\d+[-–~]\d+", s)
    ):
        return "periodical"
    if re.fullmatch(r"[A-ZÀ-ÞŠ][^,]{1,30},\s*[A-Z].{15,}[, ]\d{1,3}\(\d{1,3}\)[.]", s):
        return "publication"
    if re.match(r"^(?:[가-힣一-鿿]{2,12}[\s,]|[A-Z][a-z]+,|[A-Z][^,]{2,70} of )", s) and re.search(
        r"(?i)[, ](?:publisher|verlag|university press|commission|legislation|improvement act|department of .{2,37})[.]$",
        s,
    ):
        return "publication"
    if not YEAR.search(s):
        return ""
    if re.fullmatch(r"[A-Z][\w -]{5,83}Report,\s*[A-Z][a-z]+\s+\d{4}[.]", s):
        return "record"
    if re.search(r"\([A-Z]{2,8}\)[.]?\s+(?:19|20)\d\d/\d+[.] .+,\s*No[.]\s*\d+[.]$", s):
        return "publication"
    if re.match(r"^_{2,}[.]?\s*\(?\d{4}", s) and len(e.token) > 23:
        return "ditto"
    if not re.match(r"^[A-ZÀ-ÞŠ가-힣一-鿿А-Я〈『「]", s):
        return ""
    if re.match(r"^[^,;!?]{2,65}[.,(（ ]+\s*(?:1[789]|20)\d\d(?:[a-z])?[.)）,: ]", s):
        return "publication"
    if re.match(r"^[A-ZÀ-ÞŠ가-힣一-鿿А-Я][\w ’',.&·-]{2,115}[,.]\s*[^\d]", s) and (
        len(e.token) >= 22
        and (re.search(r"(?<!\d)(?:1[789]|20)\d\d[.。]$", s) or e.kind in {"dated", "publication"})
    ):
        return "publication"
    return ""


def parallel_parts(row, group, entries, text):
    """Partition a single merged OCR cell without losing or repeating text.

    Every boundary is supported by two independent OCR lines and by the
    exact sequence of printed lines at the same indent. An intervening DOI
    belongs to the preceding work and must never become a separate source.
    """
    if (
        len(group) < 2
        or group[-1] - group[0] + 1 != len(group)
        or any(row.get(k) for k in ("num", "manual", "source_review", "printed_structure"))
        or "".join(entries[j].token for j in group) != text
    ):
        return {}
    first = entries[group[0]]
    parts = {}
    for j in group:
        e = entries[j]
        across = e.page == row["page"] + 1 and j > group[0] and entries[j - 1].lines[-1].p == e.page
        if (
            not e.printed
            or not (across or e.uid == row.get("uid") and e.page == row["page"])
            or e.start.col != first.start.col
            or abs(e.start.x - first.start.x) > 0.009
            or not all(row["page"] <= line.p <= row["page"] + 1 for line in e.lines)
            or len(set(e.standalone).intersection(e.channels)) < 2
            or sequence_number(e.raw)
        ):
            return {}
        if re.fullmatch(r"(?i)[<(（]?(?:https?://(?:dx\.)?doi[.]org/|doi:\s*)10\.\d{4,9}/\S+", e.raw):
            prev = parts.get(j - 1)
            if not prev or not YEAR.search(prev.raw) or LINK.search(prev.raw):
                return {}
            votes = sorted(set(prev.standalone) & set(e.standalone) & set(prev.channels) & set(e.channels))
            if len(votes) < 2:
                return {}
            parts[j - 1] = replace(
                prev,
                raw=prev.raw + " " + e.raw,
                token=prev.token + e.token,
                lines=prev.lines + e.lines,
                channels=votes,
                standalone=[],
                alternatives={**prev.alternatives, "identifier_line": e.raw},
            )
            continue
        kind = _complete_source(e)
        if not kind:
            return {}
        parts[j] = replace(e, kind=kind)
    return parts if len(parts) >= 2 else {}


_DIRECTORY_ACCESS = re.compile(
    r"(?i)^((?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/[^\s]*?)?)\s*"
    r"[(（]\s*(?:최종\s*)?(?:검색|열람|방문|접속)일?\s*[:：]?\s*"
    r"(?:19|20)\d\d\s*[.년/-]\s*\d\d?\s*[.월/-]\s*\d\d?\s*[.일]?\s*[)）][.。]?$"
)
_DIRECTORY_LABEL = re.compile(
    r"(?i)^(https?://[\w.-]+/[^\s()（）]*)\s+(?:/\s*)?"
    r"([a-z가-힣0-9][가-힣a-z0-9 ·-]{1,48}(?:\((?:ver[. ]*)?\d+(?:\.\d+)*\))?)[.]?$"
)


def retrieval_address(text):
    """An independently dated web address can contain Unicode and parentheses."""
    if not LINK.match(text) or _BAD.search(text):
        return ""
    match = _DIRECTORY_ACCESS.fullmatch(text)
    if match and not re.search(r"[=&?#_-]$|(?i:https?://)", match[1].split("://", 1)[-1]):
        return match[1]
    return ""


def _parallel_addresses(entries, j):
    """Separate web resources with parallel labels or retrieval dates.

    A URL by itself may point to the preceding work. Require the same
    self-contained pattern on an adjacent line at the bibliography margin.
    """
    e = entries[j]
    if len(set(e.channels).intersection(e.standalone)) < 2 or not LINK.match(e.raw):
        return ""
    access = _DIRECTORY_ACCESS.fullmatch(e.raw)
    matcher = _DIRECTORY_ACCESS if access else _DIRECTORY_LABEL
    current = access or matcher.fullmatch(e.raw)
    if not current or not access and not re.search(r"[가-힣]", current[2]):
        return ""
    for k in (j - 1, j + 1):
        if not 0 <= k < len(entries):
            continue
        other = entries[k]
        if (
            other.page != e.page
            or other.start.col != e.start.col
            or other.tag != e.tag
            or not other.printed
            or abs(other.start.x - e.start.x) >= 0.008
            or len(set(other.channels).intersection(other.standalone)) < 2
            or _BAD.search(other.raw)
        ):
            continue
        companion = matcher.fullmatch(other.raw)
        if companion and key(companion[1]) != key(current[1]):
            if access:
                return "link"
            if re.search(r"[가-힣]", companion[2]):
                return "directory"
    return ""


_AUTHORITY_REPORT = re.compile(
    r"([가-힣]{2,18}(?:부|청|원|회|처|시|도))(?:\(([A-Z]{2,15},\s*[가-힣 ]{3,25})\))?,\s*"
    r"([A-Z]{2,15}\([가-힣 ]{3,34}(?:시스템|포털|통계|자료|서비스)\)|[가-힣][^.,]{4,119})[.]?"
)
_CASE_YEAR = re.compile(
    r"([A-Z][A-Za-z'. -]{1,55} v[.]? [A-Z][A-Za-z'. -]{1,70}),\s*((?:18|19|20)\d\d)[.]?"
)
_LOCAL_IMPRINT = re.compile(
    r"([一-鿿가-힣]{2,10}),\s*-?([^,]{6,100}),\s*([一-鿿가-힣]{2,16}(?:會|書林|書局|출판사|출판부|출판원|문고))[.]"
)


def _named_source(entries, j, aligned):
    """Handle undated reports and short authority entries in named subsections."""
    e = entries[j]
    s = source.MARK.sub("", e.raw).strip()
    tag = key(e.tag)
    between = -1 in aligned and 1 in aligned
    if between and re.search("단행본|자료|서적|도서", tag) and _LOCAL_IMPRINT.fullmatch(s):
        return "publication"
    if len(set(e.channels).intersection(e.standalone)) < 2:
        return ""
    # A newly recovered site between a known publication and a directory
    # label must count on the first pass as well as on every later pass.
    after_site = (
        -2 in aligned
        and entries[j - 1].printed
        and entries[j - 1].tag == e.tag
        and entries[j - 1].page == e.page
        and entries[j - 1].start.col == e.start.col
        and abs(entries[j - 1].start.x - e.start.x) < 0.008
        and len(set(entries[j - 1].channels).intersection(entries[j - 1].standalone)) >= 2
        and SITE.match(entries[j - 1].raw)
    )
    if not (between or -1 in aligned or 1 in aligned or after_site):
        return ""
    if "판례" in tag and between and _CASE_YEAR.fullmatch(s):
        return "case"
    org = _AUTHORITY_REPORT.fullmatch(s)
    if org and (org[2] and key(org[1]) == tag or between and not org[2] and org[3].endswith(")")):
        return "record"
    if not re.search(r"기타|사이트|온라인|인터넷|자료|사전", tag) and not between:
        return ""
    if re.fullmatch(
        r"[가-힣A-Za-z0-9 ·-]{2,44}(?:리플릿 자료|보도자료|이용약관|홈페이지|지식백과|인터뷰 유[튜투]브|자료집|데이터베이스)[.。]?",
        s,
    ) and (between or j + 1 == len(entries) or BULLET.match(e.raw)):
        return "record"
    return ""


def _directory_gap(entries, j, aligned):
    """A site with its own label can stand alone. A bare URL may be a continuation."""
    e = entries[j]
    s = e.raw.strip()
    link = SITE.search(s)
    if not link or SITE.search(s, link.end()) or re.search(r"[=&?#_-]$", s):
        return ""
    neighbours = [entries[j + d] for d in aligned if abs(d) <= 2]
    # A run of labelled sites may have lost every item. Independently
    # witnessed starts in that run also establish its layout.
    for k in (j - 1, j + 1):
        if not 0 <= k < len(entries):
            continue
        t = entries[k]
        if (
            t.printed
            and t.kind in {"web", "directory", "link"}
            and t.page == e.page
            and t.start.col == e.start.col
            and abs(t.start.x - e.start.x) < 0.009
            and t.tag == e.tag
            and set(t.channels).intersection(t.standalone)
            and SITE.search(t.raw)
        ):
            neighbours.append(t)
    if not neighbours:
        return ""
    if e.kind == "directory" or not link.start():
        if (
            not link.start()
            and re.fullmatch(r"https?://\S+\s+(?:/\s*)?[가-힣A-Z][가-힣A-Za-z\d ]{1,40}[.]?", s)
            and any(n.kind in {"directory", "link"} and n.tag == e.tag for n in neighbours)
        ):
            return "directory"
        return ""
    label = s[: link.start()].strip(" \t,，.。:：(<（")
    if (
        not 3 <= len(key(label)) <= 180
        or re.match(
            r"(?i)^(?:출처|참고|검색|자료|열람|접속|인출|available|retrieved|url|source|see|accessed)\b",
            label,
        )
        or not re.match(r"^[가-힣一-鿿A-Z『「《]", label)
        or not re.search(r"[가-힣一-鿿]|\bDB\b", label)
    ):
        return ""
    if not re.fullmatch(
        r"\S+(?:\s*[(（]?(?:최종)?(?:자료)?(?:검색|열람|인출|방문)일?[:：\s]*[0-9년월일. /-]+[)）.]?)?",
        s[link.start() :],
    ):
        return ""
    if e.kind == "web" and (
        any(n.kind in {"web", "directory", "link"} for n in neighbours)
        or re.search(r"홈페이지|웹사이트|누리집|사전|포털|데이터베이스|\bDB\b", label)
        or YEAR.search(label)
        and len(key(label)) >= 16
        and -1 in aligned
        and 1 in aligned
    ):
        return "web"
    return ""


def listed_form(entries, j, anchors):
    """A complete, independent OCR block at an established print margin.

    A publication date is optional for a source with a shelfmark, imprint
    or a full journal locator. Require two independent neighbours or a
    subgroup of like entries. Never infer missing digits of a broken date.
    """
    e = entries[j]
    if (
        not e.printed
        or not set(e.standalone).intersection(e.channels)
        or sequence_number(e.raw)
        or not 3 <= len(e.token) <= 480
        or e.kind == "ditto"
        or re.search(r"(?i)도판|그림|소속|직위|저자|약력|author|illustration|부록|appendix|사진", e.tag)
        or _BAD.search(e.raw)
        or source.NOTICE.match(e.token)
        or re.match(
            r"(?i)^[<〈(（\[]?(?:그림|도\s*\d|사진|표\s*\d|부록|저자|fig(?:ure)?[. ]|appendix|abstract)",
            e.raw,
        )
    ):
        return ""
    aligned = []
    for k in range(max(0, j - 5), min(len(entries), j + 6)):
        a = entries[k]
        if k == j or k not in anchors or not a.printed or not a.channels or sequence_number(a.raw):
            continue
        if (
            a.page == e.page
            and a.start.col == e.start.col
            and abs(a.start.x - e.start.x) < 0.009
            or abs(k - j) == 1
            and abs(a.page - e.page) == 1
            and abs(a.start.x - e.start.x) < 0.012
        ):
            aligned.append(k - j)
    if not aligned:
        return ""
    s = e.raw.strip()
    # URL directories can straddle the end of an otherwise dated list.
    if LINK.search(s):
        return _directory_gap(entries, j, aligned) or _parallel_addresses(entries, j)
    label = _named_source(entries, j, aligned)
    if label:
        return label
    if not (-1 in aligned or 1 in aligned):
        return ""
    both = -1 in aligned and 1 in aligned
    neighbours = [entries[j + d] for d in aligned if abs(d) <= 2]
    if e.kind in {"archive", "catalogue"} and any(n.kind in {"archive", "catalogue"} for n in neighbours):
        if re.fullmatch(r"[一-鿿豈-﫿]{2,30}[(（][가-힣一-鿿豈-﫿]{1,4}\d{2,7}[)）][.]?", s):
            return "catalogue"
        if (both or sum(n.kind in {"archive", "catalogue"} for n in neighbours) >= 2) and re.fullmatch(
            r"(?:『[一-鿿豈-﫿]{2,28}』|[一-鿿豈-﫿]{2,18}(?:集|日記|實錄|文庫))[.]?", s
        ):
            return "archive"
    if len(aligned) < 2:
        return ""
    if (
        len(e.standalone) >= 2
        and not YEAR.search(s)
        and (re.search(r"(?i)(?:books?|monographs?|단행본|서적|도서)", e.tag) or both)
        and _UNDATED_BOOK.fullmatch(s)
    ):
        return "publication"
    if re.fullmatch(
        r"(?:[(（][一-鿿]{1,3}[)）]\s*)?[一-鿿]{2,12},\s*『[^』]{2,42}』\s*[一-鿿]{2,12}[:：]\s*[一-鿿]{1,22}(?:書局|文庫|出版[社社])[.]?",
        s,
    ):
        return "publication"
    if len(e.standalone) >= 2:
        if re.fullmatch(
            r"[가-힣一-鿿]{2,14}[. ]+(?:[0-9]{1,2}\s*)?(?:(?:제?\s*\d+\s*권|권\s*\d+|卷[一二三四五六七八九十百千零〇\d]+))[^?!]{0,64}[.]",
            s,
        ):
            return "record"
        if re.fullmatch(r"-?[가-힣『』 ]{2,24}\s+[‘“「].{2,60}[’”」]\s*항목[.]?", s) and any(
            n.raw.endswith(("항목.", "항목")) for n in neighbours
        ):
            return "record"
        if re.fullmatch(r"[가-힣一-鿿]{2,12},\s*[『「][^』」]{2,46}[』」],?\s*T[.]\s*\d{1,3}[ab]?[.]?", s):
            return "catalogue"
        if re.fullmatch(r"([가-힣]{2,14}(?:부|청|원|회))[.] .{4,85}(?:자료|보고서|조사|통계)[.] \1[.]", s):
            return "record"
        if re.fullmatch(r"[가-힣 ]{2,34}선언\([A-Za-z ,'-]{6,125}\)[.]?", s) and any(
            "선언" in n.raw for n in neighbours
        ):
            return "record"
    if both and re.fullmatch(
        r"[一-鿿豈-﫿]{2,12}[(（](?:19|20)\d\d[)）],\s*[^,，]{3,80},\s*[一-鿿豈-﫿]{1,22}(?:書店|書局|文庫|出版[社社])[.]?",
        s,
    ):
        return "publication"
    if re.fullmatch(r"「[^」]{8,180}」\s*『[^』]{2,25}』[ ,]*(?:19|20)\d\d[./]\d\d?[./]\d\d?[.]?", s):
        return "publication"
    if re.search("인터뷰", e.tag) and re.fullmatch(
        r".{2,35}\.\s*\(\d{4}[.]\d\d?[.]\d\d?[.]?\)[.]?\s*(?:전화|대면|서면)?인터뷰[.]?", s
    ):
        return "record"
    if re.fullmatch(r"[A-Z][a-zA-ZÀ-ž -]{3,54}, [A-Z][^,]{6,98}, (?:1[6-9]|20)\d\d[.]?", s):
        return "publication"
    if re.fullmatch(r"[가-힣 ]{2,34}(?:법|조례|시행령)\s*제\d+조(?:\s*제\d+항)?[.]?", s) and any(
        n.kind == "statute" for n in neighbours
    ):
        return "statute"
    if re.search(r"\(ed[.]\),?\s+(?:1[6-9]|20)\d\d(?:/\d\d)?, .{5,}, [^:]{2,25}: .{5,}[.]$", s):
        return "publication"
    if (
        re.match(r"(?i)^(?:case [a-z][-‑‐]\d+/\d+|directive \d{4}/\d+/[a-z]+|.{3,60}court of .{3,40},)", s)
        and re.search(r"(?i)council|judg[e]?ment|proceedings|ruling", s)
        and s.endswith(".")
        and YEAR.search(s)
    ):
        return "case"
    if len(e.token) < 26 or not both:
        return ""
    if _PAGE_RANGE.search(s) and re.match(
        r"^(?:[가-힣]{2,5}(?:[·ㆍ,]\s*[가-힣]{2,5})*(?:\.\s+|\s*\(\d{2,4}\))|"
        r"[A-ZÀ-ÞŠ][\w .,À-ž'’&-]{1,54}[,.]\s+[A-ZÀ-ÞŠ])",
        s,
    ):
        if re.search(r"(?i)(?:\d+\s*\(\d+\)|\d+권\s*\d+호|(?:19|20)\d\d;\s*\d+(?:\(\d+\))?)\s*[.,: ]", s):
            return "periodical"
        if re.search(r"\(\d{4}\)[.] .{8,}[, ]\d{1,4},\s*\d+[-–]\d+[.]$", s):
            return "periodical"
    if re.search(
        r"(?i)\b(?:verlag|university press|publisher|publishing house|commentary)\s+[^,]{2,36}[.]$", s
    ) and re.match(r"^[A-ZÀ-Þ][\w’' -]{2,64}[:,]", s):
        return "record"
    return ""


def _independent_fields(r, kind, text):
    """Preserve a printed byline, title and locator when a whole work is restored."""
    if kind not in {"publication", "periodical", "dated", "doi_publication", "web", "partition", "record"}:
        return
    book = re.fullmatch(
        r"([A-ZÀ-Þ][\w'-]+,\s*[A-ZÀ-Þ][\w'-]+),\s*([^,]{10,180}),\s*"
        r"([^,]{2,56}(?:Publishing|Press|Publishers|Books)),\s*((?:18|19|20)\d\d)\.",
        text,
    )
    if book:
        r.update(
            authors=[book[1]],
            authors_raw=book[1],
            title=book[2],
            publisher=book[3],
            source=book[3],
            year=book[4],
        )
        return
    body = re.fullmatch(
        r"([A-Z]{2,10})\.\s*\(((?:19|20)\d\d)\)\.\s+([^.!?]{6,155})\.\s+([A-Z][\w &-]{4,80})\.", text
    )
    if body and body[1] == "".join(w[0] for w in body[4].split() if w[0].isupper()):
        r.update(authors=[body[1]], authors_raw=body[1], year=body[2], title=body[3], source=body[4])
        return
    institute = re.fullmatch(
        r"((?:Department|Ministry|Institute) of [A-Z][\w &-]{2,55})(?: of [A-Z][\w -]{2,28})?[.]\s+([^.!?]{5,120})[.]\s+"
        r"((?:Department|Ministry|Institute) of [A-Z][\w &-]{2,55})[.]",
        text,
    )
    if institute and text.startswith(institute[3]):
        name = text.partition(".")[0]
        r.update(authors=[name], authors_raw=name, year=None, title=institute[2], source=institute[3])
        return
    retrieved = re.fullmatch(
        r"([A-Z][\w -]{3,68}(?:Association|Institute|Agency|Council))\.\s+(.{6,200}),\s*Retrieved\s+\d{4}\.\s+from\s+https?://\S+",
        text,
    )
    if retrieved:
        r.update(
            authors=[retrieved[1]], authors_raw=retrieved[1], title=retrieved[2], source=None, year=None
        )
        return
    department = re.fullmatch(
        r"((?:[A-Z]{2,4} )?(?:Department|Ministry) (?:of|for) [^,]{2,42}),\s*(.{15,220}),\s*"
        r"[A-Z][a-z]{2,8}[.]\s*(?:\d{1,2}, )?((?:19|20)\d\d)\s*(?:[.。]|\(https?://[^)]+\))",
        text,
    )
    if department:
        r.update(
            authors=[department[1]],
            authors_raw=department[1],
            title=department[2],
            year=department[3],
            source=None,
        )
        return
    notice = re.fullmatch(
        r"(Correction to [^.,]{4,125})[.] ([A-Z][\w .&-]{3,52})[.] Published Online: [^,]{1,36} ((?:19|20)\d\d)[.]",
        text,
    )
    if notice:
        r.update(authors=[], authors_raw=None, title=notice[1], year=notice[3], source=notice[2])
        return
    if not re.search(r"\d+\s*(?:\(\d+\))?\s*:\s*\d+", text):
        return
    # Vancouver references may end with an article identifier or a DOI.
    # Exclude these locators from the title without altering the raw line.
    main = re.split(
        r"\s+[(（]?(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    byline = re.fullmatch(
        r"([A-ZÀ-Þ][\w’' -]+ [A-Z]\w{0,3}(?:,\s*[A-ZÀ-Þ][\w’' -]+ [A-Z]{1,4})*"
        r"(?:[.]\s*et al)?)[.]\s+(.{8,}?)\.\s+([A-Z][\w .&-]{2,56})\s+((?:19|20)\d\d);\s*(\d+)(?:\((\d+)\))?:(\d+(?:[-–]\d+)?)[.]?",
        main,
    )
    if byline and (", " in byline[1] or byline[1].endswith("et al")):
        authors = byline[1].removesuffix(". et al")
        r.update(
            authors=authors.split(", "),
            authors_raw=byline[1],
            title=byline[2],
            source=byline[3],
            year=byline[4],
            volume=byline[5],
            issue=byline[6],
            pages=byline[7],
        )
        if byline[1].endswith("et al"):
            r["et_al"] = True
        return
    article = re.fullmatch(
        r"([A-Z][\w.-]+(?: [A-Z][\w.-]+){1,3}(?: et al[.]|(?:, [A-Z][.](?: [A-Z][\w-]+)+)+)), "
        r"([^,]{12,220}), ([A-Z][\w .&-]{3,45})\s+\(?((?:19|20)\d\d)\)?[; ]\s*(\d+):(\d+[-–]\d+)",
        main,
    )
    if article:
        r.update(
            authors=article[1].removesuffix(" et al.").split(", "),
            authors_raw=article[1],
            title=article[2],
            source=article[3].rstrip("."),
            year=article[4],
            volume=article[5],
            pages=article[6],
        )
        if article[1].endswith(" et al."):
            r["et_al"] = True
        return
    issue = re.fullmatch(
        r"([A-Z][\w'-]+ [A-Z]\d?(?:,\s*[A-Z][\w'-]+ [A-Z]{1,4})+)\.\s*(.{10,180}),\s*([A-Z][\w &-]{2,55})\.\s+"
        r"((?:19|20)\d\d)\s+\w{3,9}\.\s+(\d+)\((\d+)\):\s*(\d+[-–]\d+)[.]?",
        main,
    )
    if issue:
        r.update(
            authors=issue[1].split(", "),
            authors_raw=issue[1],
            title=issue[2],
            source=issue[3],
            year=issue[4],
            volume=issue[5],
            issue=issue[6],
            pages=issue[7],
        )


def _periodical_fields(r, text):
    """Read the title between a printed byline and a complete issue locator."""
    korean = re.fullmatch(
        r"([가-힣]{2,5}(?:[·ㆍ,]\s*[가-힣]{2,5})*)[.]?\s*(?:\(?(\d{2,4})\)[.]?\s*)?"
        r"[“「]?(.{6,}?)[.]?(?:[”」.]|[.][”」])\s*[<『]?(.*?)[>』]?,?\s*"
        r"(\d+)(?:권\s*(\d+)호|\((\d+)\))[., ]+\s*(\d+[-–]\d+)[.]?",
        text,
    )
    if korean:
        # Short dates have no safe century or missing digit.
        year = korean[2] if YEAR.fullmatch(korean[2] or "") else None
        r.update(
            authors=re.split(r"[·ㆍ,]\s*", korean[1]),
            authors_raw=korean[1],
            title=korean[3].rstrip("."),
            source=korean[4].strip(" ,『』<>"),
            year=year,
            volume=korean[5],
            issue=korean[6] or korean[7],
            pages=korean[8],
        )


_ORGANIZATION_WORK = re.compile(
    r"([A-Z][A-Za-z &'’-]{4,110}?)(?:\s*\[[A-Z]{2,12}\])?[.]?\s*"
    r"\(((?:19|20)\d\d)[a-z]?(?:,\s*[A-Z][a-z]{2,9}\s+\d{1,2})?\)[.]\s+(.{8,600})"
)


def _organization_fields(row, text):
    """A corporate author is one name even in a series with lettered years."""
    match = _ORGANIZATION_WORK.fullmatch(text)
    if not match or not re.search(
        r"\b(?:Ministry|Department|Council|Association|Commission|Foundation|Organization|"
        r"Institute|Agency|Office|Network|Committee|Research Group|Bureau|Bank)\b",
        match[1],
    ):
        return
    if (
        " & " in match[1]
        or " and " in match[1]
        and re.search(r"\b(?:and (?:the )?(?:Ministry|Department|Institute))\b", match[1])
    ):
        return
    row.update(authors=[match[1]], authors_raw=match[1], year=match[2])
    before = re.split(
        r"(?i)[.]\s+(?:Retrieved from\s+|Available (?:at|from)\s*[:]?\s*)?(?:https?://|www\.)",
        match[3],
        maxsplit=1,
    )[0].rstrip(". ")
    if before != match[3].rstrip(". ") and not LINK.search(before):
        row.update(title=before)
    elif venue := re.fullmatch(r"(.{7,280})[.]\s+([A-Z][a-zA-Z -]{1,36}:\s*[^.:]{3,80})[.]?", match[3]):
        row.update(title=venue[1], source=venue[2])
    elif location := re.fullmatch(
        r"(.{7,280})[.]\s+([A-Z][A-Za-z' -]{1,36},\s*(?:Republic of [A-Z][A-Za-z -]{1,38}|United (?:States|Kingdom)|[A-Z]{2,3}))[.]?",
        match[3],
    ):
        row.update(title=location[1], source=location[2])


def _listed_fields(r, kind, text):
    if kind in {"case", "dated"} and (case := _CASE_YEAR.fullmatch(text)):
        r.update(title=case[1], year=case[2], authors=[], authors_raw=None)
    if kind == "record" and (org := _AUTHORITY_REPORT.fullmatch(text)):
        r.update(authors=[org[1]], authors_raw=org[1], source=org[2], title=org[3], year=None)
    if kind == "publication" and (edition := _LOCAL_IMPRINT.fullmatch(text)):
        r.update(
            authors=[edition[1]],
            authors_raw=edition[1],
            title=edition[2],
            publisher=edition[3],
            source=edition[3],
            year=None,
        )
    if (
        kind == "periodical"
        or kind == "publication"
        and re.search(r"\b\d{4};\d+(?:\(\d+\))?:\d+[-–]\d+", text)
    ):
        _periodical_fields(r, text)
    if kind == "catalogue":
        primary = re.fullmatch(
            r"([가-힣一-鿿]{2,12}),\s*[『「]([^』」]{2,46})[』」],?\s*T[.]\s*\d{1,3}[ab]?[.]?", text
        )
        if primary:
            r.update(authors=[primary[1]], authors_raw=primary[1], title=primary[2], year=None)
    if kind in {"web", "record"}:
        header = re.fullmatch(
            r"([가-힣一-鿿ぁ-ヿ]{2,29})[.]?\s*\(((?:19|20)\d\d)(?:[.]\s*\d\d?[.]\s*\d\d?[.]?)?\)[.]\s+(.{3,240})",
            text,
        )
        if header and (
            not r.get("title")
            or LINK.search(r["title"])
            or re.match(r"^\d\d?[.]\s*\d\d?[.]?\)", r["title"])
        ):
            title = LINK.split(header[3], maxsplit=1)[0].rstrip(" ,.<（(")
            title = re.sub(r"(?i)\.?\s*(?:retrieved from|출처:?)$", "", title).strip()
            venue = None
            if press := re.fullmatch(r"(.{8,180})[.]\s+([가-힣]{2,15}(?:일보|신문|뉴스|방송))", title):
                title, venue = press[1], press[2]
            if title or LINK.search(header[3]):
                r.update(
                    authors=[header[1]],
                    authors_raw=header[1],
                    year=header[2],
                    title=title or None,
                    source=venue,
                )
    if kind == "publication":
        work = re.fullmatch(r"([A-Z][a-zA-ZÀ-ž -]{3,54}), ([A-Z][^,]{6,98}), ((?:1[6-9]|20)\d\d)[.]?", text)
        if work and not r.get("title"):
            r.update(authors=[work[1]], authors_raw=work[1], title=work[2], year=work[3])


def anchored_form(entries, j, anchors):
    """Last pass for less regular sources in a corroborated printed list.

    An independent entry must begin at the margin established by a nearby
    work, with two OCR engines reading the whole entry on its own. A URL
    without a label requires a distinct vertical gap from the prior work.
    """
    e = entries[j]
    if (
        e.printed
        and e.kind == "archive"
        and e.standalone
        and e.channels
        and j - 1 in anchors
        and j + 1 in anchors
    ):
        named = re.fullmatch(r"([一-鿿豈-﫿]{2,12})\s*[,，]\s*[<〈『][一-鿿豈-﫿 ]{2,35}[>〉』][.]?", e.raw)
        if named and all(
            entries[k].printed
            and entries[k].uid == e.uid
            and entries[k].page == e.page
            and entries[k].raw.startswith(named[1])
            and len(entries[k].standalone) >= 2
            for k in (j - 1, j + 1)
        ):
            return "archive"
    if (
        e.printed
        and e.standalone
        and e.channels
        and re.fullmatch(
            r"[<『〈][一-鿿豈-﫿]{2,24}[>』〉][(（].{4,85}(?:撰|注|校|編).{1,84}(?:書局|出版[社社])[)）]",
            e.raw,
        )
        and YEAR.search(e.raw)
        and any(
            entries[k].kind == "catalogue" and entries[k].page == e.page and k in anchors
            for k in range(max(0, j - 2), min(len(entries), j + 3))
            if k != j
        )
    ):
        return "catalogue"
    if (
        e.printed
        and len(e.channels) >= 2
        and e.standalone
        and j - 1 in anchors
        and j + 1 in anchors
        and all(
            entries[k].page == e.page
            and entries[k].tag == e.tag
            and abs(entries[k].start.x - e.start.x) < 0.008
            for k in (j - 1, j + 1)
        )
    ):
        if re.fullmatch(r"[가-힣 ]{2,24}(?:법|시행령|규칙)[.]?", e.raw) and all(
            re.search(r"법|규칙|명령|훈령", entries[k].raw) for k in (j - 1, j + 1)
        ):
            return "statute"
        if len(e.standalone) >= 2 and re.fullmatch(
            r"[가-힣]{2,20}(?:부|청|처|원)\s+[가-힣 ]{2,25}(?:통계|자료)", e.raw
        ):
            return "record"
    if (
        not e.printed
        or len(set(e.standalone).intersection(e.channels)) < 2
        or sequence_number(e.raw)
        or e.kind in {"ditto", "directory"}
        or len(e.raw) > 590
    ):
        return ""
    s = e.raw.strip()
    if (
        re.search(r"(?i)도판|그림|소속|직위|저자|약력|author|illustration", e.tag)
        or re.search(
            r"(?i)^(?:[<〈(（\[]?(?:그림|사진|도판|표\s*\d)|(?:received|revised|accepted|doi|retrieved|available|accessed)\b|(?:\d차\s*)?(?:원고|논문)?(?:접수|심사|게재)|저자)",
            s,
        )
        or re.search(
            r"@|[�\x00-\x08]|(?i:corresponding author|e-mail)|교신저자|투고일|게재확정|연구분야", s
        )
        or re.match(r"^\d", s)
    ):
        return ""
    near = [
        entries[k]
        for k in range(max(0, j - 3), min(j + 4, len(entries)))
        if k in anchors
        and entries[k].printed
        and entries[k].channels
        and entries[k].page == e.page
        and entries[k].start.col == e.start.col
        and abs(entries[k].start.x - e.start.x) < 0.008
        and not sequence_number(entries[k].raw)
    ]
    # Parallel statute / implementing regulation pairs can be the only
    # references not wrapped onto a second line at the top of a page.
    if _ARTICLE.fullmatch(s) and (
        near
        or any(
            0 <= k < len(entries)
            and entries[k].printed
            and entries[k].page == e.page
            and entries[k].uid == e.uid
            and len(entries[k].standalone) >= 2
            and _ARTICLE.fullmatch(entries[k].raw)
            for k in (j - 1, j + 1)
        )
    ):
        return "statute"
    if not near:
        return ""
    bounded_work = _bounded_publication(entries, j, anchors)
    if bounded_work:
        return bounded_work
    if re.fullmatch(
        r"[가-힣 ]{2,20}위원회,\s*제\d{1,4}회 .{2,72}회의록[.]?|"
        r"(?:Department|Ministry) of [A-Za-z ]{3,40}(?:\([a-zA-Z]{2,8}\))? (?:Instruction|Directive) \d{2,6}(?:\.\d+)+[.]?|"
        r"[가-힣 ]{2,20}재판소 [A-Z]-\d+/\d+\s+[‘“].{3,48}[’”][.]?",
        s,
    ):
        return "record"
    if re.search(r"기본자료|일차자료|신문자료|원전|사료", key(e.tag)) and re.fullmatch(
        r"[가-힣一-鿿]{1,12}\s*(?:일보|신문|잡지|월보|日報|新聞)[.]?", s
    ):
        return "archive"
    if re.fullmatch(r"[一-鿿豈-﫿]{2,12}集\s+(?:外集|內集|續集|別集)[.]?", s) and any(
        n.kind == "archive" for n in near
    ):
        return "archive"
    if re.fullmatch(
        r"[가-힣]{2,4}(?:\s*[·ㆍ]\s*[가-힣]{2,4}){0,5},\s*.{8,150},\s*[^,]{3,42},\s*\d+(?:\(\d+\))?,\s*pp[.]?\s*\d+[-–]\d+[.]?",
        s,
    ):
        return "publication"
    if re.fullmatch(r"[가-힣]{2,5}\s+외,\s*.{8,96},\s*[가-힣 ]{3,35}연구원[.]?", s):
        return "publication"
    if (
        "인터뷰" in e.tag
        and re.fullmatch(r"[가-힣 ]{2,38}인터뷰\s*자료[.]?", s)
        and any(n.tag == e.tag and "인터뷰" in n.raw for n in near)
    ):
        return "record"
    if e.kind == "link":
        if not j or j - 1 not in anchors or not re.match(r"(?i)^(?:https?://|www\.)", s):
            return ""
        prev = entries[j - 1]
        last = prev.lines[-1]
        if (
            e.uid != prev.uid
            and last.p == e.page
            and last.col == e.start.col
            and e.start.y - last.b >= 0.027
            and abs(prev.start.x - e.start.x) < 0.008
            and COMPLETE.search(prev.raw)
            and not LINK.search(prev.raw)
            and not re.search(r"(?i)doi\.org/|riss.kr/|dbpia.co.kr|accesson.kr|[=&_-]$", s)
        ):
            return "link"
        return ""
    if LINK.search(s):
        if (
            len(re.findall(r"(?i)https?://", s)) != 1
            or not SITE.search(s)
            or re.search(r"(?i)^[^가-힣A-Za-zÀ-ž一-鿿ぁ-ヿ『〈《≪]|^(?:ht\s*t\s*p|www\.|https?://)", s)
            or re.search(r"[=&_-]$", s)
        ):
            return ""
        label = s[: LINK.search(s).start()].strip("(（<〈 ,")
        if (
            len(key(label)) >= 5
            and not re.match(r"(?i)^(?:source|출처|검색|참고|자료|출전|access|last visited|URL)\b", label)
            and (YEAR.search(label) or len(label) <= 65 and re.search(r"[가-힣ぁ-ヿ一-鿿]", label))
        ):
            return "web"
        return ""
    if re.match(
        r"^(?:[가-힣一-鿿‘「『〈《][^。!?]{0,68})?(?:법률|시행령|법|규칙)[「」』’.,( ]{0,4}.*(?:제\d+조|동법 시행령)",
        s,
    ):
        return "statute"
    if re.fullmatch(r"(?:[A-Z]{1,4} ){0,3}ISO \d{3,6}(?:[-:]\d+)*[.]?", s):
        return "record"
    if (
        re.fullmatch(
            r"[一-鿿豈-﫿가-힣]{2,14}(?:집|일기|유고|총화|신문|년감|실록|文集|外集|卷|全集)[.]?", s
        )
        or re.fullmatch(r"[『「〈<][一-鿿豈-﫿]{2,23}[」』〉>][.]?", s)
        or re.fullmatch(r"[一-鿿가-힣]{2,12},\s*[『「〈<][一-鿿豈-﫿]{2,23}[」』〉>][.]?", s)
    ):
        return "archive"
    if re.match(r"^(?:[가-힣一-鿿]{2,18})[.]\s*[<『「〈].+[>』」〉][.]\s*[^.]{2,20}[.]$", s):
        return "publication"
    if (
        len(e.token) >= 14
        and not s.endswith((",", "-", ":", "…"))
        and re.match(r"^[^\W\d_]|^[「『‘<]", s)
        and re.search(r"(?<!\d)(?:1[5-9]|20)\d\d(?!\d)", s)
        and re.search(r"[,，‘“「『(〈《<:./]|[.]\s", s)
        and (
            COMPLETE.search(s)
            or re.search(
                r"(?i)university press|department|commission|ministry|교육청|출판사|대학원|연구원|학회|연구소|대학교|대학출판부|논문집|인쇄소|출판부",
                s[-36:],
            )
        )
    ):
        if re.search(r"\d{4}\s*[-–]\s*\d{4}$", s) and not re.search(r"[(（]", s):
            return ""
        return "publication"
    return ""


def repeated_sources(entries, combined):
    """Two successive printings of the same citation cannot explain zero records.

    Only collapse an entirely absent item. Keep every printed position and
    require literal equality except for spacing, even for punctuation in URLs.
    """
    out = []
    sites = {}
    for e in entries:
        if (
            e.kind in {"directory", "link"}
            and e.printed
            and len(e.standalone) >= 2
            and len(e.channels) >= 2
            and retrieval_address(e.raw)
        ):
            # A site may be cited more than once, even on non-adjacent
            # lines. Preserve every printed position for identical readings.
            identity = (e.page, e.start.col, e.tag, re.sub(r"\s", "", e.raw))
            if identity in sites:
                sites[identity].alternatives.setdefault("repeated_lines", []).append(
                    [vars(l) for l in e.lines]
                )
                continue
            sites[identity] = e
        if out and e.token == out[-1].token and e.token not in combined:
            prior = out[-1]
            if (
                e.page == prior.page
                and e.start.col == prior.start.col
                and e.tag == prior.tag
                and e.kind == prior.kind
                and e.kind in {"archive", "publication", "web", "dated"}
                and e.printed
                and prior.printed
                and len(e.standalone) >= 2
                and len(prior.standalone) >= 2
                and re.sub(r"\s", "", e.raw) == re.sub(r"\s", "", prior.raw)
            ):
                prior.alternatives.setdefault("repeated_lines", []).append([vars(line) for line in e.lines])
                continue
        out.append(e)
    return out


def explicit_classics(e):
    """Enumerated book titles can be omitted along with their whole section."""
    if (
        e.printed
        and len(e.standalone) >= 2
        and len(e.channels) >= 2
        and re.search(r"기본자료|신문자료|원전|사료", key(e.tag))
        and re.fullmatch(
            r"[가-힣]{1,10}(?:일보|신문)(?:\s*[,，、]\s*[가-힣]{1,10}(?:일보|신문)){1,11}[.]?", e.raw
        )
    ):
        parts = re.split(r"\s*[,，、]\s*", e.raw.rstrip("."))
        return parts if len(set(parts)) == len(parts) else []
    if (
        not e.printed
        or len(e.standalone) < 2
        or not re.search(r"고전|기초자료|사료|원전", e.tag)
        or not re.fullmatch(r"『[^『』]{2,55}』(?:\s*[,，、]\s*『[^『』]{2,55}』){2,}[.]?", e.raw)
    ):
        return []
    parts = _OLD_BOOK.findall(e.raw)
    return parts if len({key(v) for v in parts}) == len(parts) else []


# The publication, volume, issue and locator provide independent evidence
# of a complete journal article, even when the authors fill several lines.
_JOURNAL = re.compile(
    r"^([^\d\n][^()（）\n]{1,280}?)\s*[(（]((?:18|19|20)\d\d[a-z]?)[)）][.]\s*"
    r"(.{7,360})[.]\s+([가-힣一-鿿A-ZÀ-Þ][\w &:'’–‒/-]{2,96})[,.]\s*"
    r"(\d{1,4})(?:\s*\((\d{1,3}(?:-\d{1,3})?)\))?,\s*([A-Za-z]{0,5}\d{1,9}(?:\s*[-–~]\s*\d{1,8})?)[.]?$"
)


def journal_fields(raw):
    s = _NUMBER.sub("", raw).strip()
    doi = _FULL_DOI.search(s)
    if doi and doi.end() == len(s):
        s = s[: doi.start()].rstrip()
    if not 34 <= len(s) <= 770 or "http" in s or "@" in s:
        return None
    match = _JOURNAL.fullmatch(s)
    if not match or re.search(r"[(（](?:19|20)\d\d[a-z]?[)）][.]", match[3]):
        return None
    if re.search(r"[,]\s*\d{1,4}\s+[A-Z .]{2,24}$", match[3]):
        return None
    if not (re.search(r"[A-Za-z가-힣一-鿿]", match[1]) and len(key(match[4])) >= 3):
        return None
    return match


def _author_year(row):
    """Repair a misread date only when print distinguishes both dates.

    A survey year in a title, access date, DOI or end page can look like
    the date of the publication. Translations may legitimately use the
    date of the later edition, so leave multiple edition statements alone.
    """
    selected = str(row.get("year") or "")[:4]
    if not re.fullmatch(r"\d{4}", selected):
        return
    raw = _NUMBER.sub("", row["raw"]).strip()
    m = re.match(r"^([^0-9()（）!?\n]{1,120}?)\s*[(（]((?:18|19|20)\d\d)[a-z]?[)）][.]\s*(.+)$", raw)
    if not m or m[2] == selected or selected not in m[3]:
        return
    label = m[1].rstrip(" .")
    before = LINK.split(m[3], maxsplit=1)[0].rstrip(" ,")
    if re.search(
        r"(?i)\btrans(?:l(?:ated)?)?[.]?\b|옮김|역자|번역|\(역\)|[(（](?:18|19|20)\d\d[a-z]?[)）][.]",
        before,
    ):
        return
    access = re.fullmatch(r"(.{5,220}?)\s*\(\d{4}[./]\s*\d{1,2}[./]\s*\d{1,2}[.]?\)", before)
    journal = re.fullmatch(
        r"(.{8,300})[.]\s+([A-Z][\w &:'’–‒/-]{3,80}),\s*"
        r"(\d+)\((\w+)\),\s*([\da-z]+[-–][\da-z]+)[.]?",
        before,
    )
    institutional = bool(
        re.search(
            r"(?:Agency|Association|Commission|Department|Council|진흥원|연구원|개발원|위원회)$", label
        )
    )
    report = institutional and before.rstrip(".").endswith(". " + label)
    if not (access or journal or report or LINK.search(m[3]) and selected not in before):
        return
    row["year"] = m[2]
    if institutional:
        row.update(authors=[label], authors_raw=label)
    if journal:
        row.update(
            title=journal[1], source=journal[2], volume=journal[3], issue=journal[4], pages=journal[5]
        )
    elif report:
        row.update(title=before.rstrip(".").removesuffix(". " + label), source=label)
    elif access and institutional:
        row.update(title=access[1], source=None)
    elif re.fullmatch(r"[「『].+[」』]", label) and re.fullmatch(r"[A-Z][A-Za-z &.]{1,48}", before):
        row.update(title=label[1:-1], source=before.rstrip("."), authors=[], authors_raw=None)


def journal_parts(row):
    """Use explicit journal boundaries instead of a numeric source name."""
    if row.get("printed_structure") or row.get("manual") or row.get("source_review"):
        return
    _author_year(row)
    match = journal_fields(row["raw"])
    if not match:
        return
    authors, year, title, journal, volume, issue, locator = match.groups()
    if re.fullmatch(r"[가-힣]{2,5}(?:\s*[,·]\s*[가-힣]{2,5})+", authors.strip()):
        row["authors"] = [s.strip() for s in re.split(r"[,·]", authors)]
        row["authors_raw"] = authors
    row.update(
        year=year[:4],
        title=title.strip(),
        source=journal.strip(),
        volume=volume,
        issue=issue,
        pages=locator,
    )


def _omitted_in_run(entries, j, anchors):
    """Complete records within an established list, including shared OCR blocks."""
    e = entries[j]
    s = e.raw.strip()
    if (
        not e.printed
        or not e.uid
        or not e.channels
        or not 14 <= len(e.token) <= 700
        or sequence_number(s)
        or source.NOTICE.match(e.token)
        or re.search(r"(?i)도판|그림|소속|직위|저자|약력|author|illustration|부록|appendix|사진", e.tag)
        or re.match(
            r"(?i)^[<〈(（\[]?(?:그림|도\s*\d|사진|표\s*\d|부록|저자|fig(?:ure)?[. ]|appendix|abstract)", s
        )
    ):
        return ""
    near = [
        k - j
        for k in range(max(0, j - 3), min(j + 4, len(entries)))
        if k != j
        and k in anchors
        and entries[k].printed
        and entries[k].channels
        and entries[k].tag == e.tag
        and entries[k].page == e.page
        and abs(entries[k].start.x - e.start.x) < 0.009
    ]
    left = entries[j - 1] if j else None
    last = e.lines[-1]
    if (
        len(e.channels) >= 2
        and left
        and -1 in near
        and j + 1 in anchors
        and last.p == e.page + 1
        and len(e.lines) >= 3
        and entries[j + 1].page == last.p
        and entries[j + 1].start.col == last.col
        and last.x - entries[j + 1].start.x > 0.006
        and re.match(r"^[A-ZÀ-Þ][\w'’-]+,\s*[A-Z][.]", s)
        and len(re.findall(r"\((?:19|20)\d\d[a-z]?\)[.]", s)) == 1
        and len(LINK.findall(s)) == 1
        and re.search(r"\d+[-–]\d+[.]\s*https?://(?:dx\.)?doi\.org/10\.\d{4,9}/\S{5,}[a-zA-Z\d)]$", s)
    ):
        return "doi_publication"
    if (
        len(e.channels) >= 2
        and len(e.standalone) >= 2
        and re.fullmatch(r"[가-힣 ]{4,45}사이트\s*[,：:]\s*https?://\S+\s*[,，]\s*https?://\S+", s)
        and re.search(r"웹\s*사이트|인터넷", e.tag)
        and any(h in anchors for h in (j - 1, j - 2, j - 3))
    ):
        return "web"
    if (
        left
        and e.page == left.lines[-1].p + 1
        and j - 1 in anchors
        and left.printed
        and left.channels
        and re.fullmatch(r"[가-힣]{2,18}[.]\s*(?:19|20)\d\d/\d\d?/\d\d?[.]\s*“.{9,150}”[.]?", s)
        and re.search(r"(?:19|20)\d\d/\d\d?/\d\d?[.]", left.raw)
        and len(e.channels) >= 2
    ):
        return "press_date"
    if (
        left
        and re.match(r"^[-_―—]{3,}[.]", left.raw)
        and e.standalone
        and left.printed
        and left.page == e.page
        and left.tag == e.tag
        and abs(left.start.x - e.start.x) < 0.009
        and len(left.channels) >= 2
        and j - 2 in anchors
        and re.fullmatch(r"[-_―—]{3,}[.]\s*“[^”]{9,160}”\s*in\s+.{12,170},\s*(?:18|19|20)\d\d[.]", s)
    ):
        return "ditto"
    if e.alternatives.get("isolated_imprint") and (near or j - 1 in anchors):
        return "publication"
    if e.alternatives.get("locator_unit"):
        return "web"
    if (
        len(e.channels) >= 2
        and re.fullmatch(
            r"[가-힣 ]{3,26}\s*\(n\.d\.\)\s*.{3,93}\[Website\][.]\s*Retrieved from https?://\S+", s
        )
        and any(
            "[Website]" in entries[j + k].raw
            and e.uid == entries[j + k].uid
            and SITE.search(entries[j + k].raw)
            for k in near
        )
    ):
        return "web"
    if (
        len(e.channels) >= 2
        and e.standalone
        and re.fullmatch(r"[가-힣 ]{3,20}\(www\.[a-z0-9.-]+\)", s)
        and any(
            n.uid == e.uid
            and n.printed
            and len(n.channels) >= 2
            and n.standalone
            and re.fullmatch(r"[가-힣 ]{3,20}\(www\.[a-z0-9.-]+\)", n.raw)
            for n in entries[max(0, j - 1) : j + 2]
            if n is not e
        )
    ):
        return "web"
    if not near or _BAD.search(s):
        return ""
    if (
        -1 in near
        and 1 in near
        and e.standalone
        and len(e.channels) >= 2
        and BULLET.match(s)
        and all(BULLET.match(entries[k].raw) for k in (j - 1, j + 1))
        and re.fullmatch(r"https?://\S{10,}[,，]\s*20\d\d[,./ ]+\d\d?[,./ ]+\d\d?[.]?", BULLET.sub("", s))
    ):
        return "link"
    if len(e.channels) < 2:
        return ""
    if len(near) >= 2 and re.fullmatch(
        r"[가-힣]{2,5}[.]\s*(?:19|20)\d\d[.]\s*“[^”]{7,90}”\s*.{2,48}(?:학회|토론회|심포지엄|세미나|대회)[.].{1,25}\d{1,2}월[.]?",
        s,
    ):
        return "dated"
    if (len(near) >= 2 or -1 in near and j + 1 in anchors) and re.fullmatch(
        r"[가-힣]{2,4},\s*[^,\n]{8,90}[.]\s*[가-힣 ]{2,9}:\s*[가-힣 ]{2,24},\s*(?:19|20)\d\d[.]?", s
    ):
        return "publication"
    if (
        -1 in near
        and 1 in near
        and len(e.standalone) >= 2
        and re.fullmatch(
            r"[가-힣]{2,4},\s*[^,]{5,78},\s*[^,]{2,34},\s*통권\s*제?\s*\d+\s*호,\s*[^,]{3,31}[.]", s
        )
    ):
        return "publication"
    if (
        len(near) >= 2
        and -1 in near
        and re.fullmatch(r"[가-힣]{2,18}[.]\s*(?:19|20)\d\d/\d\d?/\d\d?[.]\s*“.{9,150}”[.]?", s)
        and re.search(r"(?:19|20)\d\d/\d\d?/\d\d?[.]", left.raw)
    ):
        return "press_date"
    if (
        len(near) >= 2
        and len(e.standalone) >= 2
        and re.fullmatch(
            r"[가-힣]{2,9}[(]n[.]d[.][)][.].{12,125}\shttps?://\S+에서\s*20\d\d년\s*\d\d?월\s*\d\d?일\s*인출[.]",
            s,
        )
    ):
        return "web"
    if (
        -1 in near
        and 1 in near
        and len(e.standalone) >= 2
        and re.fullmatch(
            r"[A-ZÀ-Ö][A-Za-zÀ-ö'-]{3,28},\s*[A-Z][A-Za-zäöüß ]{8,80}\s\d{1,3}\s*[.]\s*[A-Z]{2,6}[.]", s
        )
    ):
        return "publication"
    if (
        j == len(entries) - 1
        and -1 in near
        and len(near) >= 2
        and len(e.standalone) >= 3
        and re.fullmatch(r"https?://\S{15,}", s)
        and not re.search(r"(?i)(doi\.|riss\.|kci\.|dbpia\.|accesson\.|[=&_-]$)", s)
        and YEAR.search(left.raw)
        and COMPLETE.search(left.raw)
        and not LINK.search(left.raw)
        and left.lines[-1].p == e.page
        and e.start.y - left.lines[-1].b >= 0.006
        and e.start.col == left.start.col
        and (re.search(r"([,]\s*\d{2,4}|pp?[.]\s*\d+)[.]?$", left.raw))
        and SequenceMatcher(None, left.token, e.token, autojunk=False).find_longest_match().size < 8
    ):
        return "link"
    if not SITE.search(s):
        return ""
    if len(re.findall(r"https?://", s)) != 1:
        return ""
    if len(near) >= 2 and re.fullmatch(
        r"(?:[가-힣]{2,6}\s*[(（]\s*(?:(?:19|20)\d\d[.]\d\d?[.]\d\d?[.]?|n[.]d[.])[)）][.]?)"
        r".{8,154}\s*https?://\S+.{0,6}20\d\d[.년]\s*\d\d?[.월]\s*\d\d?[.일]\s*인출[.]?",
        s,
    ):
        return "web"
    if (
        re.fullmatch(r"[A-Za-z가-힣\d][^/]{3,110}\s+https?://\S+\(20\d\d\.\d\d\.\d\d\.\)[.]?", s)
        and any(re.search(r"https?://\S+\(20\d\d\.\d\d\.\d\d\.\)[.]?$", entries[j + x].raw) for x in near)
        and not re.match(r"(?i)^(?:Retrieved|Available|from|출처|접속|검색|자료|참조|참고)", s)
    ):
        return "web"
    return ""


def _interrupted_number(rows, entries):
    """Replace a biography spliced into a uniquely numbered citation."""
    by_number = defaultdict(list)
    for j, e in enumerate(entries):
        if num := sequence_number(e.raw):
            by_number[num].append(j)
    for i in range(1, len(rows) - 1):
        row = rows[i]
        num = sequence_number(row["raw"])
        if (
            not num
            or len(by_number[num]) != 1
            or not row.get("uid")
            or any(row.get(z) for z in ("source_review", "manual", "printed_structure"))
            or sequence_number(rows[i - 1]["raw"]) != num - 1
            or sequence_number(rows[i + 1]["raw"]) != num + 1
        ):
            continue
        profile = re.search(r"\[(?:준|정|종신|학생)?회\s*원\]", row["raw"])
        if not profile or not re.search(r"(?:학사|석사|박사|대학교)", row["raw"][profile.end() :]):
            continue
        j = by_number[num][0]
        e = entries[j]
        prefix = key(row["raw"][: profile.start()])
        if (
            e.printed
            and len(e.channels) >= 2
            and len(prefix) >= 18
            and e.token.startswith(prefix)
            and len(e.token) > len(prefix) + 30
            and e.uid == row.get("uid")
            and e.page == row.get("page")
            and by_number[num - 1] == [j - 1]
            and by_number[num + 1] == [j + 1]
            and YEAR.search(e.raw)
            and not re.search(r"회\s*원|약력", e.raw)
            and COMPLETE.search(e.raw)
        ):
            yield (
                i,
                replace(e, kind="publication", alternatives={**e.alternatives, "profile_intrusion": True}),
            )


def _join_citation_lines(entries):
    """Join an isolated imprint or volume line to its title at a flat margin."""
    result = []
    for part in entries:
        if result:
            e = result[-1]
            ch = sorted(set(part.channels) & set(e.channels))
            if (
                part.printed
                and e.printed
                and len(e.lines) == len(part.lines) == 1
                and len(ch) >= 2
                and e.page == part.page
                and e.uid == part.uid
                and e.uid
                and e.tag == part.tag
                and 0 < part.start.y - e.start.y < 0.06
                and abs(part.start.x - e.start.x) < 0.009
                and not sequence_number(e.raw)
            ):
                report = re.fullmatch(
                    r"[가-힣]{2,5}\s*[(](?:19|20)\d\d[)],\s*[^「]{9,100},\s*「[가-힣]{3,15}", e.raw
                ) and re.fullmatch(r"[가-힣]{2,12}(?:원|회|부|소)[」]?[.]", part.raw)
                serial = re.fullmatch(
                    r"[가-힣 ,·]{3,37}[,]\s*“[^”]{9,100}”,\s*[가-힣]{2,19},", e.raw
                ) and re.fullmatch(r"\d+\(\d+\),\s*(?:19|20)\d\d,\s*pp?[.]\s*\d+[-–]\d+[.]?", part.raw)
                if report or serial:
                    raw = e.raw + ("" if report else " ") + part.raw
                    result[-1] = replace(
                        e,
                        raw=raw,
                        token=key(raw),
                        lines=e.lines + part.lines,
                        channels=ch,
                        standalone=[],
                        alternatives={"isolated_imprint": True},
                    )
                    continue
        result.append(part)
    return result


def _matched_address(rows, entries):
    """An address quoting a substantial title belongs to that title."""
    from itertools import pairwise

    for prev, url in pairwise(entries):
        org = re.match(r"^([A-Z]{3,8})\s*[(](?:19|20)\d\d[)][.]\s+", prev.raw)
        website = bool(
            org
            and re.match(
                r"https?://(?:[\w.-]+[.])?" + org[1] + r"[.](?:int|org|gov)/", url.raw, re.IGNORECASE
            )
            and re.search(r"검색일\s*:\s*20\d\d년", url.raw)
        )
        if not (
            prev.printed
            and url.printed
            and len(url.standalone) >= 2
            and url.page == prev.lines[-1].p
            and prev.tag == url.tag
            and len(prev.token) >= 26
            and not LINK.search(prev.raw)
            and (website or re.fullmatch(r"https?://\S{20,}", url.raw))
            and not url.raw.endswith(("-", "=", "&"))
            and abs(prev.start.x - url.start.x) < 0.009
            and 0 <= url.start.y - prev.lines[-1].b < 0.045
        ):
            continue
        ch = sorted(set(prev.channels) & set(url.channels))
        if len(ch) < 2 or (
            not website
            and SequenceMatcher(None, prev.token, url.token, autojunk=False).find_longest_match().size < 20
        ):
            continue
        if any(url.token in key(r["raw"]) for r in rows):
            continue
        owners = [
            i
            for i, r in enumerate(rows)
            if r.get("uid") == prev.uid
            and r["page"] == prev.page
            and key(r["raw"]) == prev.token
            and not any(r.get(z) for z in ("source_review", "manual", "printed_structure", "num"))
        ]
        if len(owners) == 1:
            yield (
                owners[0],
                replace(
                    prev,
                    raw=prev.raw + " " + url.raw,
                    token=prev.token + url.token,
                    lines=prev.lines + url.lines,
                    channels=ch,
                    standalone=[],
                ),
            )


def _read_captured(entries, page, pdf):
    """Recover a final locator cut at the PDF section stop or a lost comma."""
    for e in entries:
        if not e.printed or not e.uid or len(e.channels) < 2:
            yield e
            continue
        if len(e.standalone) >= 2 and re.search(r"통권\s*제?\s*\d+\s*호", e.raw) and "," not in e.raw:
            readings = next(
                (u["readings"] for u in page(e.page)["unified"] if u["uid"] == e.uid and u.get("readings")),
                [],
            )
            votes = defaultdict(set)
            for v in readings:
                if key(v.get("text")) == e.token and v.get("ch"):
                    votes[v["text"].strip()].add(v["ch"])
            for raw, voices in votes.items():
                if len(voices) >= 2 and raw.count(",") >= 3:
                    e = replace(e, raw=raw)
                    break
        if len(e.lines) == 1 and re.fullmatch(
            r"[≪《«][^<>]{2,50}[≫》»],\s*<[^<>]{3,60}>,\s*<https?://\S+/", e.raw
        ):
            lines = source.sheet(pdf[e.page - 1], e.page, page(e.page))
            tail = next(
                (
                    l
                    for l in lines
                    if l.y > e.start.y + 0.004
                    and e.start.col == l.col
                    and l.x > e.start.x + 0.01
                    and re.fullmatch(r"[\w.?&%#=-]{7,120}>[.]?", l.text)
                ),
                None,
            )
            if tail and tail.y - e.start.y < 0.065:
                token = e.token + key(tail.text)
                votes = {
                    r["ch"]
                    for u in page(e.page)["unified"]
                    if u["uid"] == e.uid
                    for r in u.get("readings", ())
                    if r.get("ch") and key(r.get("text")) == token
                }
                if len(votes) >= 2:
                    e = replace(
                        e,
                        raw=e.raw + tail.text,
                        token=token,
                        lines=e.lines + [tail],
                        channels=sorted(votes),
                        standalone=sorted(votes),
                        alternatives={"isolated_imprint": True},
                    )
        yield e


def _source_and_address(entries):
    """In a directory, match a short source name to the next printed URL with access date."""
    found = {}
    for j in range(1, len(entries)):
        a, b = entries[j - 1 : j + 1]
        voices = sorted(set(a.standalone) & set(b.standalone) & set(a.channels) & set(b.channels))
        if (
            len(voices) >= 2
            and a.page == b.page
            and a.start.col == b.start.col
            and abs(a.start.x - b.start.x) < 0.009
            and a.printed
            and b.printed
            and a.tag == b.tag
            and 0 <= b.start.y - a.lines[-1].b < 0.032
            and re.fullmatch(r"(?:[가-힣]{2,16}\([A-Z]{2,10}\)|[<〈][가-힣]{2,16}[>〉])[.]", a.raw)
            and re.fullmatch(
                r"https?://\S+\s*[(（]검색일\s*:\s*20\d\d년\s*\d\d?월\s*\d\d?일[)）][.]?", b.raw
            )
        ):
            found[j] = replace(
                a,
                raw=a.raw + " " + b.raw,
                token=a.token + b.token,
                lines=a.lines + b.lines,
                channels=voices,
                standalone=[],
                alternatives={"locator_unit": b.uid},
            )
    pairs = {j for j in found if j - 2 in found or j + 2 in found}
    return [found[h + 1] if h + 1 in pairs else e for h, e in enumerate(entries) if h not in pairs]


def _retrieved_fragments(rows, entries):
    """A shared block can leave one site label and its neighbour's retrieval date."""
    old = [key(r["raw"]) for r in rows]
    for j, a in enumerate(entries):
        if not a.printed or len(a.channels) < 2 or not a.uid:
            continue
        if re.search(r"https?://\S+.{0,12}방문일\s*:\s*20\d\d[.]\s*\d\d?[.]\s*\d\d?[.]?$", a.raw):
            if (
                not SITE.search(a.raw)
                or len(SITE.findall(a.raw)) != 1
                or len(a.token) > 260
                or sum(
                    x.uid == a.uid
                    and x.printed
                    and len(x.channels) >= 2
                    and "방문일" in x.raw
                    and SITE.search(x.raw) is not None
                    for x in entries
                )
                < 2
            ):
                continue
            found = [
                h
                for h, r in enumerate(rows)
                if r.get("uid") == a.uid
                and r["page"] == a.page
                and (
                    (len(old[h]) >= 20 and a.token.startswith(old[h]) and not LINK.search(r["raw"]))
                    or len(old[h]) >= 9
                    and old[h].startswith("방문일")
                    and a.token.endswith(old[h])
                )
                and not any(r.get(z) for z in ("manual", "source_review", "num", "printed_structure"))
            ]
            if (
                len(found) == 1
                and not any(a.token in t for t in old)
                and sum(
                    x.uid == a.uid
                    and (x.token.startswith(old[found[0]]) or x.token.endswith(old[found[0]]))
                    for x in entries
                )
                == 1
            ):
                yield (
                    found[0],
                    replace(a, kind="web", alternatives={**a.alternatives, "retrieval_fragment": True}),
                )
        if j < 2 or not re.fullmatch(
            r"https?://\S+\s*[(（]최종검색일\s*:\s*20\d\d/\d\d?/\d\d?[)）][.]?", a.raw
        ):
            continue
        name, source_line = entries[j - 2 : j]
        if (
            not name.printed
            or not source_line.printed
            or name.uid != source_line.uid
            or name.page != a.page
            or not re.fullmatch(r"『[^』]{2,24}』\s*\(\d\d?월\s*\d\d?일\)[.]", source_line.raw)
            or not YEAR.search(name.raw)
            or len(name.token) < 25
            or name.tag != a.tag
            or len(set(a.channels) & set(name.channels) & set(source_line.channels)) < 2
        ):
            continue
        full = name.token + source_line.token
        found = [
            h
            for h, r in enumerate(rows)
            if r.get("uid") == name.uid
            and r["page"] == a.page
            and old[h][:7] == full[:7]
            and old[h].endswith(source_line.token)
            and len(old[h]) == len(full)
            and sum(x != y for x, y in zip(old[h], full, strict=True)) <= 1
            and not any(r.get(z) for z in ("manual", "source_review", "num", "printed_structure"))
        ]
        if len(found) == 1 and not any(a.token in t for t in old):
            yield (
                found[0],
                replace(
                    name,
                    kind="web",
                    raw=f"{name.raw} {source_line.raw} {a.raw}",
                    token=full + a.token,
                    channels=sorted(set(a.channels) & set(name.channels) & set(source_line.channels)),
                    lines=name.lines + source_line.lines + a.lines,
                    standalone=[],
                ),
            )


def _source_details(row):
    """Use explicit punctuation for media, a named website or a serial issue."""
    raw = row["raw"].strip()
    if site := re.fullmatch(r"[≪《«]([^<>]{2,50})[≫》»],\s*<([^<>]{3,60})>,\s*<https?://\S+>[.]?", raw):
        row.update(title=site[2], source=site[1], year=None, authors=[], authors_raw=None)
    elif release := re.fullmatch(
        r"([가-힣]{2,18})[.]\s*((?:19|20)\d\d)/\d\d?/\d\d?[.]\s*“(.{9,150}?)\.?”[.]?", raw
    ):
        row.update(title=release[3], source=release[1], year=release[2], authors=[], authors_raw=None)
    elif serial := re.fullmatch(
        r"([가-힣]{2,4}),\s*([^,]{5,78}),\s*([^,]{2,34}),\s*통권\s*제?\s*(\d+)\s*호,\s*([^,]{3,31}?)[.]",
        raw,
    ):
        row.update(
            authors=[serial[1]],
            authors_raw=serial[1],
            title=serial[2],
            source=serial[3],
            issue=serial[4],
            publisher=serial[5],
            year=None,
        )
    elif named := re.fullmatch(
        r"([가-힣 ]{2,26}?)\s*\(n\.d\.\)[.]?\s*(.{3,130}?)\s*\[Website\][.]\s*Retrieved from https?://\S+",
        raw,
    ):
        row.update(title=named[2], source=named[1], authors=[], authors_raw=None, year=None)
    elif glossary := re.fullmatch(
        r"([가-힣]{2,9})\(n\.d\.\)[.]\s*(.{8,115})[.]\s*([가-힣]{3,18})[.]\s*https?://\S+에서\s*\d{4}년\s*\d\d?월\s*\d\d?일\s*인출[.]",
        raw,
    ):
        row.update(
            title=glossary[2], source=glossary[3], authors=[glossary[1]], authors_raw=glossary[1], year=None
        )
    elif volume := re.fullmatch(
        r"([A-ZÀ-Ö][A-Za-zÀ-ö'-]{3,28}),\s*([A-Z][A-Za-zäöüß ]{8,80}\s\d{1,3}\s*[.]\s*[A-Z]{2,6})[.]", raw
    ):
        row.update(title=volume[2], authors=[volume[1]], authors_raw=volume[1], year=None)
    elif "방문일" in raw and SITE.search(raw) and not YEAR.search(raw[: SITE.search(raw).start()]):
        row["year"] = None
