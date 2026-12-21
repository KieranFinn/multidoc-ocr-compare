"""Close a bibliographic title using its *outer* imprint, with internal emphasis intact."""
import re

from printed.reference_pages import plain, key
from printed.complete_references import (RULES, _VAN, _SUR, _P, _YEAR, _balanced, _body, _sure_title,
                                 _journal, _imprint, title_ok, _enclosed, _boundary)

VERSION="reference_headings_v1"

_LINK=re.compile(r"(?i)(?:\s*\(?\s*(?:retrieved\s+(?:.{2,54}?\s+)?from|출처:)\s+|\s+|\.\s*)"
                 r"(?=(?:https?\s*:\s*/\s*/|www\.))")
_BAD=re.compile(r"(?i)\b(?:issue|vol|pp|no|papers?|eds?)\. |\d+[;-]\d+\s$|[<>{}]\s*[:/]|"
                r"\b(?:retrieved|http|www|accessed|doi:?|pubmed|crossref)\b|검색일|최종검색|보도자료|"
                r"\(\d{4}\)\s*[.;]|(?!^)[A-Z]\.\s+[A-Z]\.\s+[A-Z]")
_MARKED=re.compile(r'\*([^*]+)\*|“([^”]+)”|"([^"]+)"|「([^」]+)」|『([^』]+)』|〈([^〉]+)〉')


def _emphasis(row,raw):
    if row.get("style")!="numbered" or row.get("volume") or row.get("issue"):
        return
    text=re.sub(r"(?i)[| ]+(?:PUBMED|CROSSREF)[| ]+.*$","",raw)
    if text.count("*")%2:
        return
    m=_VAN.fullmatch(text.replace("*",""))
    if not m or row.get("num") and str(row["num"])!=m["num"]:
        return
    t=m["t"].rstrip(".")
    old=key(row["title"])
    if (not _sure_title(row,t) or not _journal(m["s"]) or not old or
            not any(key(v)==old for groups in _MARKED.findall(text) for v in groups if v)
            or len(key(t))<len(old)+5 or re.search(r"\d{4}\s*;|^In:|\.\s+[A-Z][a-z]+ [A-Z]{1,4},",t)):
        return
    if row.get("pages")and key(row["pages"])!=key(m["p"]):
        return
    if row.get("year")and str(row.get("year"))!=m["y"] and not (
            row.get("doi") and str(row["year"]) in row["doi"] and row["doi"]in raw[len(text):]):
        return
    by=m["a"]
    people=[a.strip() for a in by.split(",")]
    et=people[-1].lower()=="et al"
    if et:
        people.pop()
    if not people or not all(_SUR.fullmatch(v)for v in people) or row.get("et_al")and not et:
        return
    if key(by) not in key(row.get("authors_raw")):
        return
    return RULES[41],dict(authors=people,authors_raw=by+("." if et else ""),title=t,
                          source=m["s"],year=m["y"],volume=m["v"],pages=m["p"],
                          **({"issue":m["i"]} if m["i"] else {}), **({"et_al":True}if et else{})),text


def _same_anchor(row,t):
    old=key(row.get("title"))
    if not old or not _sure_title(row,t) or _BAD.search(t) or not _balanced(t) or t.count('"')%2:
        return False
    if (re.search(r"(?i)\.\s+(?:[A-Z]\.|\bin\b|\bby\b)|(?:\s+|,)(?:eds?|edition|trans|vol)\.?$|"
                  r"\.\s+[a-zA-Z]{3,}\s+[(]?\d{4}|제\s*\d+\s*[권호]|[『」][, ]+[『「]",t)):
        return False
    if (re.search(r"""(?:[.]("|”)|["”][.]|\bIn\s+[A-Z]|[,，]\s*[가-힣]{1,6}[.]\s*[가-힣]{1,6}$)""",t)
            or re.search(r"\d{1,4}\s*\(\d+\)[,:]\s*\d+[-–]\d+",t)):
        return False
    if old==key(t.split(",")[0]):
        return True
    for g in _MARKED.findall(t):
        if any(key(v)==old for v in g if v):
            return True
    return bool((old in key(t) and any(c in t for c in '“”「」『』"') and
                 row.get("grammar") in ("quoted","italic","ambiguous_quote","remnant_quote")))


def _outer(row,raw):
    body=_body(row,raw)
    if not body:
        return
    if re.search(r"\d{1,3}\s*(?:\(\d+\))?[,;:]\s*\d+[-–]\d+\.\s+\D.{1,64}[“\"「]",body):
        return
    core=re.split(r"(?i)\s*;?\s*doi\s*:\s*10\.\d{4}|\s+https?://",body)[0].strip()
    m=re.fullmatch(r'(["“])(.+)[.,][”"]\s+([^“”"]+?)\s+((?:No\.\s+)?\d{1,4}(?:\s*\(\d+\))?[,;:]\s*'
                   +_P+r'(?:\+\d{1,4})?)\.?',core)
    if m and _same_anchor(row,m[2]) and _journal(m[3]) and re.search(r'[“”"]',m[2]):
        t=m[2].strip()
        if not (m[1]=='"' and core.count('"')>=4 or m[1]=="“"and core.count("“")>=2):
            return
        return RULES[42],dict(title=t,source=m[3]+" "+m[4]),raw
    # Parenthetical year, an emphasized substring, and a journal with an explicit locator.
    if z:=_imprint(core,True):
        lead,info,sep=z
        pair=_boundary(lead)
        if pair:
            t,s,kind=pair
            if (kind=="sentence" and _same_anchor(row,t) and not
                    re.search(r"(?i)\bchapter\b|\bconference\b|\d{4},|\.[ ]+[A-Z][a-z]+ [A-Z][a-z]+",t)
                    and not re.search(r"(?:\d{4}|[,;]\s*\d+|(?:\b(?:of|in|for|and)|:)$)",s)):
                if all(not row.get(k)or key(row[k])==key(v)for k,v in info.items()):
                    return RULES[43],dict(title=t,source=s,**info),raw
        m=re.fullmatch(r"(.+)[.,]\s*([A-Z][a-zA-Z &'’:–-]{3,76})",lead)
        if (m and m[1].endswith(".") and _journal(m[2]) and _same_anchor(row,m[1].rstrip("."))
                and (m[1].count("...")==1 or m[1].count(".")==1)
                and all(not row.get(k)or key(row[k])==key(v)for k,v in info.items())):
            return RULES[49],dict(title=m[1].rstrip("."),source=m[2],**info),raw
    if m:=re.fullmatch(r"(.+?)\.\s+([^.,]{2,85})(?:,\s*|\s+)Vol\.\s*(\d{1,3}),\s*No\.\s*(\d{1,3}),\s*pp\.\s*("+_P+r")\.?",core,re.I):
        if _same_anchor(row,m[1]) and _journal(m[2]) and not re.search(r"\.\s+",m[1]):
            return RULES[43],dict(title=m[1],source=m[2],volume=m[3],issue=m[4],pages=m[5]),raw
    if (m:=re.fullmatch(r"(.+)\.\s+([^.,:]{2,35}:\s*[^.,:]{3,65}(?:Press|Program|Publishing|Books))\.?",core)):
        if (_same_anchor(row,m[1]) and
                not re.search(r"(?i)\b(?:editing|chapter|eds?|editions?|translated)\b|\.[ ]+",m[1])):
            return RULES[47],dict(title=m[1],source=m[2]),raw


def _numeric(row,raw):
    if row.get("style")!="numbered" or not row.get("year"):
        return
    m=re.fullmatch(r"(\d+)\.\s*([^()]{2,155})\s*\(("+_YEAR+r")\)\s*(.+)",raw)
    if not m or m[3]!=str(row["year"]) or not row.get("title"):
        return
    z=_imprint(m[4].replace("*",""))
    if not z or not z[1].get("pages") or not z[1].get("volume"):
        return
    q=_boundary(z[0])
    if not q or not _same_anchor(row,q[0]) and not (
            "*" in m[4] and _sure_title(row,q[0]) and any(
                key(row["title"])==key(t)for t in re.findall(r"\*([^*]+?)\*",m[4]))):
        return
    if (any(row.get(k)and key(row[k])!=key(v)for k,v in z[1].items())
            or not re.search(r"[*「『“]",m[4]) or re.search(r"\.\s+In\b|\d{4}\s*;",q[0])):
        return
    by=re.sub(r"^\d+\.\s*","",row.get("authors_raw")or"")
    if not by or key(by) not in key(m[2]):
        return
    patch=dict(title=q[0],source=q[1],**z[1])
    if key(by)!=key(m[2]):
        names=[x.strip()for x in m[2].split(",")]
        if not all(re.fullmatch("[가-힣]{2,4}",v)for v in names):
            return
        patch.update(authors=names,authors_raw=m[2].strip())
    return RULES[46],patch,raw


def _linked(row,raw):
    body=_body(row,raw)
    if not body:
        return
    m=_LINK.search(body)
    if m:
        text=body[:m.start()].strip(" .")
        link=body[m.start():].strip(" .")
        if not re.search(r"(?i)\b(?:https?:|www\.)",link) or re.search(r"\.\s*\d+\(\d+\)",text):
            return
        quoted=_enclosed(text)
        if quoted and not quoted[1] and _sure_title(row,quoted[0]) and not _BAD.search(quoted[0]):
            return RULES[45],dict(title=quoted[0],source=link),raw
        if (text.startswith("“") and text.endswith("“") and text.count("“")==3
                and _same_anchor(row,text[1:-1].rstrip("."))):
            return RULES[45],dict(title=text[1:-1].rstrip("."),source=link),raw
        if (not _same_anchor(row,text) or _imprint(text,True) or re.search(
                r"(?i)(?:\d+[-–~]\d+$|\b(?:Publishing|Council|Institute|Edition|College|Center)$|\.?\s*『[^』]+』$|"
                r"[.]\s*[가-힣]{2,20}(?:학회지|연구|논집)[,:]|^.{1,36}\s*\*.+\*[,.])",text)
                or re.search(r"\*[^*]+\*\s*,",raw)
                or re.search(
                r"(?i)\.\s+|\b(?:Journal|Press|edition|Books?|University|Conference|Reports?|출처)\b|"
                r"(?:뉴스|일보|신문|자료집|구술|논문|저널|위원회|\d+월|[」』”]\s*[,;])|^\d{1,2}\.",text)):
            return
        if not re.search(r"[,]",text) or len(key(text))<13 or text.startswith(("“",'"',"「","『")):
            return
        if not re.search(r"(?i)(?:검색|accessed|retrieved|last access)",link) and not re.search(r"[?！:]",text):
            return
        return RULES[44],dict(title=text,source=link),raw
    if m:=re.fullmatch(r"(.{7,185}?)\.\s*(\(\d{4}\.\d{1,2}\.\d{1,2}\.\s*보도자료\).*검색.*)",body):
        if not _same_anchor(row,m[1]):
            return
        return RULES[48],dict(title=m[1],source=m[2]),raw


def interpret(row):
    if not row.get("title") or not row.get("year"):
        return
    raw=plain(row.get("raw"))
    if len(raw)<23 or len(raw)>1300:
        return
    if not ("," in str(row.get("source")) or any(x in raw for x in '“「『*"〈') or
            row.get("title") and "," in raw):
        return
    return _emphasis(row,raw) or _numeric(row,raw) or _outer(row,raw) or _linked(row,raw)
