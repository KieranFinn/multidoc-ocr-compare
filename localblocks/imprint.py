"""Constrain changes of title boundaries with the punctuation of the physical reference.

This module sees one freshly parsed reference, its candidate and the printed evidence.
It cannot read a table of comparison values or choose by a document identifier.
"""
import re
import unicodedata
from .bibliography import key

FEATURE="reference_print"
_PROTECTED=re.compile(r"(?i)(?:\*{1,2}([^*\n]{6,400})\*{1,2}|「([^「」]{5,400})」|『([^『』]{5,400})』|“([^“”]{6,400})”|\"([^\"\n]{6,400})\")")
_ROLE=re.compile(r"(?i)(?:\b(?:translat(?:ed|ion)|unpublished|eds?|edn|edition|thesis|dissertation|press|publish(?:ing|er|ers)|series|volume|university|centre|institute|association|forum|research report)\b|[가-힣]{2,6}\s+(?:편|저|역)(?:[ ,.・]|$)|보도\s*자료|학위\s*논문|연구보고서|보고서\s*제?\d|[가-힣]+(?:대학원|대학교|연구원|학회|학술대회|연합회)(?:[ ,.・]|$))")
_PUBLICATION=re.compile(r"(?i)(?:\b(?:journal|volume|vol|press|rev|law|proceedings|international|studies|review|annals|ltd|university|college|publisher|centre|institute|bulletin|ed[s]?|retrieved|available|department)\b|연구소|연구원|학회|대학교|대학원|출판|학술|학위논문|보도자료|연합회|협회|박사|석사|편집부|제\d+[권호])")
_DESIGNATOR=re.compile(r"(?i)^(?:\d{1,3}(?:st|nd|rd|th)?[,. ]*(?:ed\w*|[A-Z]+\.?)?|\d{1,3}\s+[A-Z][A-Za-z]*\s*[A-Z.]*)$")
_END=re.compile(r"(?i)(?:[.?!。]\s+)(?:[A-ZÀ-Ž][a-zà-ž'-]{1,24},\s+(?:[A-Z]\.?|[A-Z][a-z]+)|[가-힣]{2,5})\s*[^.:]{0,50}\b(?:19|20)\d{2}\b")
def plain(s):
    return unicodedata.normalize("NFKC",re.sub(r"</?(?:sub|sup|i|em|strong|b)>","",str(s or ""),flags=re.I))
def _remainder(title,target):
    length=0
    for i,v in enumerate(title):
        length+=len(key(v))
        if length>=len(target):return title[i+1:]
    return ""

def boundary(r,patch):
    """A print witness proves the characters, not automatically their bibliographic role."""
    if 'title' not in patch or not r.get("title"):return
    raw=plain(r.get("raw"));orig=plain(r["title"]);new=plain(patch['title'])
    a,b=key(orig),key(new)
    if a==b or len(a)<4:return
    if a in b and not b.startswith(a)and len(a)>8:
        if re.search(r"""(?i)[,’'"”]\s*,?\s+in\s+""",new)and not re.search(r'(?i)\bin\s+',orig):
            return "collection_as_title"
    if not b.startswith(a):return
    suffix=_remainder(new,a).lstrip(")]）");tail=suffix.lstrip(".,， 、。*'’”\"『』「」［］[]")
    addon=key(tail)
    if not addon:return
    source=plain(r.get("source"))
    proposed=plain(patch.get("source")or r.get("source"))
    if "\n"in raw and a in key(raw.splitlines()[0]) and any(key(s)[:13]in addon for s in raw.splitlines()[1:]if len(key(s))>=13):return "second_record"
    if len(key(source))>6 and addon.startswith(key(source)) and re.fullmatch(r"\d{1,6}",addon[len(key(source)):]):return "numbered_series"
    if _END.search(tail) or re.search(r"(?i)\b(?:https?://|doi:\s*10\.)",tail):return "second_record"
    if re.match(r"^\s+[a-z가-힣]",suffix)and not _ROLE.search(tail):return
    if re.search(r"[:：?]|(?:관계|중심으로|영향|연구|분석|효과|방안|의미|모형|역할|개발|인식|동향|양상|제안|과정|특성|활용|연관성|전략|분석을 중심으로)[>〉]?$",tail) and not _ROLE.search(tail) and not _PUBLICATION.search(tail):return
    if any(key(next(s for s in v.groups()if s))==a for v in _PROTECTED.finditer(raw)):
        if re.match(r"""["”」』’]?[\s]*[:：–—-]""",suffix) or re.match(r'[”」』](?:와|과|의|로|에|을|를|은|는|과의|이|가|[a-z])',suffix):return
        if suffix.strip(" ")[:1] in '」』”"' and re.match(r'^.[ ,.\s]*[a-z가-힣一-鿿]',suffix) and not _PUBLICATION.search(tail):return
        return "closed_work"
    if re.match(r"""[., ]*["”」』’]\s*(?:[,，.]|\s+[A-Z0-9]|[「『])""",suffix):return "end_quote"
    if re.match(r"[.。]\s+[A-Z]",suffix):return "new_sentence"
    if not re.match(r"[ ,，.、\[\]“「『]",suffix):return
    if _ROLE.search(tail)or _DESIGNATOR.fullmatch(tail.strip()):return "imprint_token"
    if re.match(r"\s*[,.，]",suffix):
        if re.search(r"\b(?:[A-Z][a-z]{0,10}\. ){1,4}[A-Z][a-z]{0,10}\.?$",tail):return "abbrev"
        if re.fullmatch(r"[A-ZÀ-Ž][A-Za-zÀ-ž .-]*",tail) and re.search(r"\b[A-Z][a-z]+[ ,]+[A-Z][a-z]+",tail)and ":"in proposed:return "place"
        if re.search(r"(?i)(?:[가-힣]*대학|학위논문|thesis|dissertation)",proposed)and len(addon)<=4 and not re.match(r".*(?:관계|중심|효과|영향|연구|분석)",tail):return "partial_degree"
        if key(source).startswith(addon)and _PUBLICATION.search(proposed) and (re.search(r"\b[A-Z]{2,}\b.+,\s*\d+",tail)or re.fullmatch(r"(?:[A-Z]\w+\s+){2,6}[A-Z][a-z]+",tail) and re.match(r"(?i)retrieved",proposed)):return "outlet"
        if re.fullmatch(r"[A-Z][a-zà-ž]{3,18}",tail) and re.match(r"[A-Z][a-z]+\s*:",proposed):return "place"
        if key(source)==addon and re.search(r"(?:[가-힣]+(?:연구원|출판|협회)|\b[A-Z][a-z]+ (?:University|Press))",proposed):return "outlet"
        if re.fullmatch(r"[가-힣 ]{3,18}",tail) and re.match(r"^(\d{1,3}[.(]|제\d+)",proposed):return "numbered_series"

def select(rows,proposals,trace):
    selected={};denied={}
    for i,change in proposals.items():
        reason=boundary(rows[i],change) if i<len(rows)else None
        if reason:denied[i]=reason
        else:
            if "title" in change and i<len(rows):
                value=change["title"] or ""
                if value.startswith("′′") and value.endswith("′′"):value=value[2:-2].strip()
                value=value.strip("\ue000\uf000\uf613").strip()
                if value and value!=change["title"]:
                    change={**change,"title":value}
            selected[i]=change
    for event in trace:
        idx=event.get("index")
        if idx in selected and "title" in selected[idx] and event.get("choice")=="B":
            event["after"]={**event.get("after",{}),"title":selected[idx]["title"]}
        if event.get("index") in denied and event.get("choice")=="B":
            event.update(choice="A",reason=denied[event["index"]])
    return selected,denied
