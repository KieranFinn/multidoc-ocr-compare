"""Publication statements in an independent hanging author-date list.
Retain printed language, literal lexemes and source, without a name lexicon.
"""
import re
from printed import reference_dates as rd
from printed.reference_pages import key,plain
_KO=rd._KOREAN
_LOCATOR=re.compile(r"(?i)(?P<sep>[.,:]\s*|\s+)(?P<tag>(?:pp?|Article|S)\.?\s*)?(?P<p>"+rd.RANGE+r"|\d{1,7})[.]?$")
_BOTH=re.compile(r"(?i)(?P<sep>,?\s+)(?:Vol(?:ume)?[.,]?\s*)?(?P<v>[0-9]{1,3})\s*,?\s*No[.]?\s*(?P<i>[0-9]{1,3})$")
_MARKED=re.compile(r"(?P<t>.{3,458}?)\s*[.,]?\s*"+rd._BOX+r"\s*(?P<s>[^〈〉「」『』<>\uf000]{2,113}?)\s*"+rd._END+r"$")
_Q0=re.compile(r"^(?P<t>[“「\"].{5,420}?[”」\"])[.,]?\s*(?P<s>.{2,153})$")
_KOREAN_SOURCE=re.compile(r"[가-힣][가-힣·ㆍ・:(), ]{1,60}")
_JTITLE=re.compile(r"(?i)\b(?:journals?|forum|reviews?|reports?|studies|research|letters|scientist|news|education|educational|psychology|progress|policy|analysis|analytics|science|sciences|health|intelligence|bulletin|medicine|proceedings|transactions|behavior|business|management|learning|development|devices|materials|quarterly|technolog(?:y|ies)|society|economics|academy|association)\b")
_GRAD=re.compile(r"(?P<t>.{5,290}?)\.\s*(?P<s>(?:미간행\s*)?(?:박\s*사|석\s*사)\s*학\s*위\s*논\s*문\s*[,\.]\s*[가-힣 ]{2,26}대\s*학\s*교(?:\s*[가-힣 ]*대학원)?)\.?$")
_GRADE=re.compile(r"(?i)(?P<t>[“\"].{9,261}?[”\"])[.,]?\s+(?P<s>(?:Master[’']s Thesis|Doctoral Dissertation),\s*[^()!?]{2,120}University)\.?$")
_NOTICE=re.compile(r"(?i)(?P<t>[^.()]{5,193})\s*[(](?P<s>(?:[ A-Za-z&,]{0,84})(?:Notice|Notification) No[.]?\s*(?P<ref>(?:19|20)\d{2}[-~]\d{1,4})(?:\s*(?:\[[^\]]{2,44}\]|Supplement \d{1,3}))?)[)](?:[.]\s*(?P<p>[A-Z][A-Za-z ,:]{3,74}))?[.]?$")
_BOOK=re.compile(r"(?P<t>.{4,394}?)\.\s+(?P<s>(?:[가-힣 ]{2,10}|[A-Z][A-Za-z]{1,14}(?:[ ,]+(?:[a-z]{1,4}|[A-Z][A-Za-z]{0,16})){0,5})\s*:\s*[^:.!?/()]{2,95}?)\.?$")
_CHAPTER=re.compile(r"(?P<t>.{5,320}?)\.\s+In\s+(?P<ed>[^()]{2,212}?)\s*\(Eds?\.\),?\s+(?P<c>.{3,228}?)\s*\(pp\.\s*(?P<p>"+rd.RANGE+r")\)\.\s+(?P<publisher>[A-Z][^:;.!?/]{1,45}:\s*[^:;.!?/]{2,82})[.]?$")
_DOI=re.compile(r"(?i)(?:\s+|(?<=\.))(?:https?\s*:\s*/\s*/\s*(?:dx\.)?doi\.org/|doi[:.]\s*)(10\.\d{4,9}/[\w.:()\-–/ ]+)$")
_UNSAFE=re.compile(r"(?i)https?[:/]|www\.|\b(?:ISSN|ISBN|Retrieved|Available from|Google Scholar|PubMed|CROSSREF)\b|[\ufffd\x00-\x08{}]")
_EXTRA=re.compile(r"(?i)\.\s+(?:[가-힣]{2,5}\s*([·･,・]\s*[가-힣]{2,5}\s*)*|[A-Z][a-z]{1,30},\s+[A-Z]\.\s*)\s*\((?:19|20)\d\d\)[.,]")
_KA=re.compile(r"[가-힣]{1,5}(?: [가-힣]{1,4})?")
_ORG=re.compile(r"(?i)\b(?:ministry|office|academy|society|commission|association|office|organization|bank|university|institute|committee|council|bureau|service|agency|department|centre|center)\b")
_BADWRITER=re.compile(r"(?i)\b(?:testing|during|taking|using|between|before|after|experience|engaged|consider|revised|accessed|received|retrieved|from|participating|whose|which|were|they|that|available)\b|[!?/\\\d]|[가-힣]다[.]")
def names(a,p):
    a=a.strip("., ")
    if not (2<=len(a)<=246)or _BADWRITER.search(a):return
    if re.fullmatch(r"[가-힣 ,ㆍ·・‧･·∙⋅]+",a):
        names=re.split(r"\s*[,ㆍ·・‧･·∙⋅]\s*",a)
        if all(_KA.fullmatch(q)for q in names):return names
        if len(names)==1 and re.search(r"(연구소|부|원|위원회|센터|학교|협회|기관|학회|재단)$",a):return [a]
        return
    if _KO.search(a):
        if re.fullmatch(r"[A-Z]{1,10}[가-힣]{2,16}(?:회|연구소|연구원|센터)",a):return [a]
        return
    if re.fullmatch(r"[A-Z]{2,12}",a):return [a]
    if re.fullmatch(r"[a-z]{3,20}",a)and re.search(r"https?://(?:www\.)?"+a+r"\.",p.get("rest","")):return [a]
    if _ORG.search(a)and (","not in a or re.fullmatch(r"[A-Z][a-z]+ of [A-Za-z ,&]+",a)):return [a]
    if not re.match(r"^(?:[A-ZÀ-ÞČŠŽĆŞĞŁŞİ]|v[oa]n |d[eiu] |da )",a)or "_"in a:return
    if not re.fullmatch(r"[\w.\- ‐’´'&,]+",a):return
    def person(t):
        return (len(key(t))>1 and not re.search(r"\b(?:and|for|of|at|on|is|an|by|that|under|was|with)\b",t) and len(t.split())<=7)
    if "..."in a:p["abbreviated_byline"]=True
    clean=re.sub(r",?\s*[.]{3}\s*",", ",a)
    people=[]
    for unit in re.split(r"\s*,?\s+(?:&|and)\s+",clean):
        if not unit:return
        parts=re.split(", *",unit.strip(" ,"))
        while parts:
            head=parts.pop(0)
            if (parts and (re.fullmatch(r"[A-ZÀ-ÞŠČŽŁ](?:(?:[.]\s*|[- ])?[A-ZÀ-ÞŠČŽŁ])*[.]?",parts[0])
                or re.fullmatch(r"[A-ZÀ-ÞŠČŽ]\w{1,12}[-‐][A-ZÀ-ÞŠČŽ]\w{1,15}",parts[0])
                or len(parts)==1 and " "not in head and re.fullmatch(r"[A-Z][a-z]+",parts[0]))):
                head+=" "+parts.pop(0)
            if not person(head):return
            people.append(head.rstrip(" ."))
    if not people or len(people)>32 or key(''.join(people))!=key(re.sub(r"\s+and\s+"," ",a)):return
    return people

def opening(v):
    s=v.strip().rstrip(" ,")
    for a,b in (("“","”"),('"','"'),("「","」"),("『","』"),("〈","〉"),("\U000f0854","\U000f0855"),("\uf000","\uf000"),("<",">")):
        if s.startswith(a)and s.endswith(b):
            s=s[1:-1].strip();break
    return s.rstrip(" .,")

def _sane(t):
    if not t or _UNSAFE.search(t) or _EXTRA.search(t)or re.search(r"[\ue000-\uf8ff\U000f0000-\U000ffffd]",t):return
    return all(t.count(a)==t.count(b)for a,b in (('(',')'),('[',']'),("“","”"),("「","」"),("『","』"),("〈","〉"))) and t.count('"')%2==0

def _journal(s,quote=False):
    if not 2<=len(key(s))<=100 or not _sane(s)or re.search(r"[;!?{}\[\]『』「」“”\"]|\d{3,}|[,:]\s*$|(?i:\b(?:eds?|vol|pp|eds|in|no)[.]\s|press$|[.] [a-z])",s):return
    if _KO.search(s):
        return bool(_KOREAN_SOURCE.fullmatch(s)and (quote or re.search(r"(?:연구|논집|학회|학보|논총|논문|연구소|소식|교육|학|치료|의학|경영|지|포럼|학술|과학)",s)))
    return bool(re.fullmatch(r"[A-ZÀ-Þ][a-zA-ZÀ-ÿŠĆČŁŽ:, '&–‐()\-]{1,116}",s) and
                not re.search(r"\b(?:and|to|at|on|in|the|by|for|a)$",s,re.I) and (quote or _JTITLE.search(s)
                or re.fullmatch(r"[A-Z][a-z]{3,25}(?: [a-z]{3,13})?",s)))
def _caption(h):
    h=h.strip(" ,")
    if w:=_MARKED.fullmatch(h):
        t=opening(w["t"]);s=w["s"].strip()
        if _journal(s,True):return t,s,"marked"
    if w:=_Q0.fullmatch(h):
        t=opening(w["t"]);s=w["s"].strip()
        if _journal(s,True):return t,s,"quoted"
    if w:=re.fullmatch(r'(.{5,180}?[:]\s*“[^“”]+”)\s+(.{3,112})',h):
        if _journal(w[2])and _sane(w[1]):return w[1],w[2],"subtitle"
    if w:=re.fullmatch(r"(.{5,336}?)\.\s*([\u4e00-\u9fff]{2,16}\s+\[[A-Za-z ]{3,61}\])",h):
        if re.search(r"[\u4e00-\u9fff]",w[1])and _sane(w[1]):return w[1],w[2],"bilingual"
    for q in reversed(list(rd._SPLIT.finditer(h))):
        t=h[:q.start()].strip();s=h[q.end():].strip()
        if (not _journal(s)or re.search(r"(?i:\b(?:vs|al|eds?|mr|dr|the|for|vol|et|of|and|in|by|to)$)|\b[A-Z]$|[,:]$",t)
             or re.search(r"\.\s*[가-힣 ]{2,20}$",t) and _KO.search(s)):continue
        if _sane(t)and not t.startswith(("“","「",'"')):return t,s,"period"

def _locator(rest):
    u=_LOCATOR.search(rest)
    if not u:return
    end=rest[:u.start()].strip(" ,");pages=re.sub(r"\s+","",u["p"]);label=u['tag']
    article=bool(label and label.casefold().startswith("article"))
    nums=[int(i) for i in re.findall(r"\d+",pages)]
    if not nums or not nums[0]or (len(nums)==1 and not label or len(nums)==2 and
        (nums[1]<nums[0] or nums[1]-nums[0]>1500)):return
    fields=dict(pages=pages)
    if w:=re.fullmatch(r"(.+?\.\s+)([^.!?]{3,62}(?:Publisher|Publishing House|출판부|연구소))",end):
        fields.update(title=w[1].strip(" ."),source=w[2])
        return fields,"press_range"
    if w:=re.fullmatch(r"(.+?"+rd._END+r"[, ]+제?\d+\s*권[, ]+제?\s*\d+\s*호)[, ]+([가-힣 ]{3,23}(?:학회|협회|연구소))",end):
        fields["publisher"]=w[2];end=w[1]
    if w:=_BOTH.search(end):
        fields.update(volume=w["v"],issue=w["i"])
    elif w:=rd._KVOL.search(end):
        if w['class']=='집'and not w["i"]:fields["issue"]=w["v"]
        else:fields.update(volume=w["v"],issue=w["i"]or w["n"])
    elif (w:=rd._ONLY.search(end))and w["i"]:
        fields["issue"]=w["i"]or w["n"]
    elif w:=rd._VOL.search(end):
        fields.update(volume=w["v"],issue=w["i"]or w["n"])
    elif w:=rd._ONLY.search(end):
        fields["issue"]=w["n"]
    elif label and (b:=_caption(end))and b[2]=="bilingual":
        return dict(fields,title=b[0],source=b[1]),"bilingual"
    else:return
    h=end[:w.start()].strip(" ,")
    h=re.sub(r"(?<="+rd._END+r")\s*통권$","",h)
    if not h or re.search(r"\d$|(?i:\bno\b)$",h)or fields.get("volume")=="0":return
    if not (pair:=_caption(h)):return
    t,src,k=pair
    fields.update(title=t,source=src)
    return fields,("article" if article else "single"if len(nums)==1 else k)


def read_rest(t,cert):
    if not (9<=len(t)<=840 and not _EXTRA.search(t)):return
    if u:=_DOI.search(t):
        raw=u[1].rstrip(".");doi=re.sub(r"\s+","",raw)
        if (not re.fullmatch(r"10\.\d{4,9}/[-A-Za-z0-9./()_:]{3,159}",doi)or
             raw.count("/")>4 or not _sane(doi) or doi.endswith("-") or re.search(r"\b[A-Z][a-z]{3,} ",raw)):return
        cert["doi_original"]=u[0]
        t=t[:u.start()].strip(" ")
    else:doi=None
    if (m:=re.fullmatch(r"(.{11,212})\. Retrieved from (.{4,80} Official Website)\.",t))and key(m[2]).startswith(key(cert["byline"])):
        return dict(title=m[1],source=m[2]),"official"
    if "https://"in t or "http://"in t:
        return _online(t,cert)
    if _UNSAFE.search(t):return
    if m:=_CHAPTER.fullmatch(t):
        x=dict(title=m["t"],source=m["c"],container_title=m["c"],editor=m["ed"],pages=m["p"],publisher=m["publisher"])
        kind="chapter"
    elif m:=_GRAD.fullmatch(t)or _GRADE.fullmatch(t):
        x=dict(title=opening(m["t"]),source=m["s"].strip(" ."));kind="degree"
    elif m:=_NOTICE.fullmatch(t):
        x=dict(title=m["t"].strip(),source=m["s"].strip(),notice_no=m["ref"])
        if m["p"]:x["publisher"]=m["p"].strip(" .")
        kind="notice"
    elif m:=_locator(t):
        x,kind=m
    elif m:=re.fullmatch(r"([^.!?]{5,254})\.\s+([A-Z][A-Za-z ]{2,27}, [A-Z]{2};\s+[A-Z][A-Za-z ]{2,72} Press)\.",t):
        x=dict(title=m[1],source=m[2]);kind="book"
    elif m:=_BOOK.fullmatch(t):
        if ("(Ed"in t or "(pp"in t or "://"in t or re.search(r"\sIn [A-Z]\.",t)
                or re.search(r"\d{3,4}[,.:]\s*\d+",m['s'])):return
        z=opening(m['t']);source=m["s"].strip()
        if tr:=re.fullmatch(r"[<『](.{4,113})[>』]\s*(\([가-힣 ]{2,12}\s+역\))",z):
            source=tr[2]+". "+source;z=tr[1]
        x=dict(title=z,source=source)
        kind="book"
    elif m:=re.fullmatch(r"(.{7,264})[.]\s+((?i:[A-Z][A-Za-z &,]{2,42} Press))\.?",t):
        x=dict(title=m[1],source=m[2]);kind="press"
    elif m:=re.fullmatch(r"([가-힣 ]{7,88}), ([가-힣]{2,10}사)[.]",t):
        x=dict(title=m[1],source=m[2]);kind="press"
    elif m:=re.fullmatch(r"([가-힣].{6,145})\.\s+<([A-Za-z가-힣 ]{3,38})>,\s*(\d{1,2})월호\.",t):
        x=dict(title=m[1],source=m[2],issue=m[3]+"월호");kind="month"
    elif m:=re.fullmatch(r"([가-힣].{14,92}), ((?:19|20)\d\d [가-힣 ]{2,32}(?:포럼|학술대회|발표회|심포지엄|회담) [가-힣 ]{6,72})\.",t):
        x=dict(title=m[1],source=m[2]);kind="meeting"
    elif m:=re.fullmatch(r"([A-Z]{2,9} [A-Za-z :]{7,72}\d{4})\s*(\(\d{4}\.\d{1,2}\))",t):
        if not m[1].startswith(cert["byline"]+" ")or not m[2].startswith("("+cert["year"]):return
        x=dict(title=m[1],source=None);cert.update(separate_note=m[2],missing_source=True);kind="issuing_series"
    elif m:=re.fullmatch(r"(“[^“”]+”)\s+([^.,]{3,54})\.",t):
        if _ORG.search(m[2])and key(m[2])in key(cert["byline"]):x=dict(title=opening(m[1]),source=m[2]);kind="official"
        else:return
    else:return
    if doi:x["doi"]=doi
    return x,kind

def parse(p):
    by=p["byline"];text=p["full_text"]
    if not (a:=names(by,p))or not (pair:=read_rest(p["rest"],p)):return
    x,kind=pair
    t=x["title"];s=x["source"]or""
    if kind=="quoted"and t.endswith(" et al")and t+"."in p["rest"]:t+=".";x["title"]=t
    check=s if kind not in ("web","issuing_series")else "locator"
    if (len(key(t))<4 or len(key(s))<2 and not p.get("missing_source")or len(key(t))>375 or key(s)==key(t) or not _sane(t) or not _sane(check)
          or re.search(r"[\ufffd]|(?i:\b(?:et al|eds?|vol|and|of|the|to|for|in|on|with)$)|[,:/;]$",t)
          or re.search(r"(?i)\b(?:notice|notification)\s+no\.",t)or re.search(r"\.\s+(?:[가-힣 ]{2,16})[,.]\s*\d+\(",t)):return
    if kind!="web" and s.startswith(("https","www","<sub")):return
    body=key(text)
    x={k:v for k,v in x.items()if v}
    x.update(year=p["year"]+(p.get("suffix")or""),authors_raw=by)
    if any(key(v)not in body for v in list(x.values())+a):return
    x.update(authors=a)
    if p.get("abbreviated_byline"):x["et_al"]=True
    p["form"]=kind
    return x

def _online(t,p):
    parts=re.fullmatch(r"(.{5,239}?)\s+(https?://[A-Za-z\d :._&~%/?=#+\-]+?)([.]?|\s*\((?:최종)?검색일:\s*\d{4}/\d{1,2}/\d{1,2}\)\.?)",t)
    if not parts or "http"in parts[1]:return
    raw=parts[2];url=re.sub(r"\s+","",raw)
    if not re.fullmatch(r"https?://[\w.-]{3,62}\.[a-z]{2,8}/\S{4,182}",url):return
    heading=parts[1]
    if m:=re.fullmatch(r"(.+?)\.\s+([A-Za-z ]{2,43}:\s*[A-Za-z &]{2,37})\.\s+Re[a-z]{4,12} from:",heading):
        x=dict(title=m[1],source=m[2])
    elif m:=re.fullmatch(r"(.+?)\.\s+\[Online\] Available at:",heading):
        x=dict(title=m[1],source=url)
    elif heading.startswith("“")and heading.endswith("”")and "검색일"in parts[3]:
        x=dict(title=opening(heading),source=url)
    elif m:=re.fullmatch(r"([가-힣 ]{5,72}),\s*(\d{2}\.\d{2}\s*현재)\.",heading):
        x=dict(title=m[1],source=url)
        p["separate_note"]=m[2]
    else:return
    if "검색일"in parts[3]:p["separate_note"]=parts[3].strip()
    p["access_locator"]=url
    return x,"web"
