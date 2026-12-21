"""Resolve title/locator boundaries when a link and an access date entered the title.

Read a single independently identified article-local reference, never dereference a URL.
Keep the whole locator and any access note. Never extrapolate the end of a cut link.
"""
import re
from printed.reference_pages import key,plain

NAMES=("access_notice_in_title","title_and_retrieval_line","dated_online_report",
       "full_stop_before_address","marked_online_heading","url_after_issuing_body",
       "location_before_address","digital_object_after_journal","digital_object_after_title",
       "news_outlet_before_address","date_after_locator","package_version_before_locator",
       "question_before_locator","marked_brief_and_publication",
       "byline_repeated_after_link","medium_at_physical_linebreak","date_between_heading_and_url",
       "imprint_after_dash_before_link")

_ADDRESS=re.compile(r"https?\s*:\s*/\s*/",re.I)
_TAIL=re.compile(r'(?i)(?:\s*[\[(](?:최종\s*)?(?:검\s*색\s*일\s*자?|접속일|accessed(?:\s+on)?|last\s+access(?:ed)?|Zugriff\s+am)\s*[:：.]?\s*'
                 r'(?:[a-z0-9./ ,\-]{5,36})[\])]|(?:에서\s*|\s+)20\d\d[년. /-]+\d{1,2}[월. /-]+\d{1,2}[일. ]*\s*(?:인출|검색))\s*[.]*$')
_DATE=r"(?:[.]\s*\d{1,2}\s*[.]\s*\d{1,2}\s*[.]?|,\s*(?:[A-Za-z]{3,10}[.]?)(?:\s+\d{1,2}(?:st|nd|rd|th)?)?)"
_HEAD=re.compile(r"^(.{2,275}?)\s*[(]?((?:18|19|20)\d\d)[a-z]?("+_DATE+r")?\s*(?:[)]\s*[.,;]?|[.,:])\s*(.+)$")
_RETRIEVE=re.compile(r"(?i)\s*(?:\[\s*online\s*\]\s*)?(?:Retrieved\s*from|Available\s+(?:from|at)|url)\s*[:：]?\s*$")
_LIMITS=re.compile(r"(?i)(?:\b(?:eds?|pp|vol|et al)\.|\((?:eds?|pp?)[ .)]|\b(?:online|accessed|retrieved|available at|doi:)\b|"
                   r"검색일|접속일|\bissn\b|[\ufffd|{}\x00]|[가-힣]+대학교\s+(?:대학원|박사|석사)|\s+\d{1,3}\(\d{1,3}\))")
_PUB=re.compile(r"(?i)(?:센터|연구원|연구소|진흥원|교육원|연구재단|출판사|보건원|위원회|협회|청|부|포털|복지관|복지재단|학회|"
                r"연구회|정보원|출판|교육|서원|사|출판부|[ ](?:press|institute|publications|publishing|association|organization))\s*(?:\(주\))?$")
_NEWS=re.compile(r"(?:신문|뉴스|경제|일보|신문사|방송|타임즈|통신|투데이|저널|헤럴드|브리핑|미디어|데일리|리포트)$")
_VALID_URL=re.compile(r"(?i)https?://(?:[a-z0-9-]+\.)+[a-z]{2,24}(?::\d{1,5})?(?:[/?#][\w.?/~%#&=+;:/,'@()*$!\-]*)?")
_DOT=re.compile(r'(?<![.])[.](?![.])(?=\s*[^\s.,\d])')


def _locator(tail):
    t=plain(tail)
    note=""
    m=_TAIL.search(t)
    if m and re.search(r"(?:19|20)\d{2}",m[0]):
        note=m[0].strip(" .")
        t=t[:m.start()].strip()
        note=re.sub(r"검\s*색\s*일","검색일",note)
    t=t.rstrip(".")
    if where:=re.search(r"[.]\s*([가-힣]{2,9}:\s*[가-힣]{3,15})$",t):
        note=(where[1]+" "+note).strip()
        t=t[:where.start()]
    if (len(t)>550 or re.search(r"[가-힣]{1,5}\s+[0-9]{4}[.]",t) or t.count("(")!=t.count(")")or
        re.search(r"(?i)\s+[a-z]+[.,]?\s+[A-Z][a-z]+",t) or
        re.search(r"(?i)\b(?:accessed|retrieved|available|cited|reference)\b|검색일|인출",t)):return
    u=re.sub(r"\s+","",t)
    if (not _VALID_URL.fullmatch(u)or len(u)<13 or len(_ADDRESS.findall(u))!=1
            or u.endswith(("[","-",":","(","&","?","%","/doi","//"))):return
    return u,note


def _title(s):
    from printed.complete_references import title_ok
    if (not 5<=len(key(s))<=220 or not title_ok(s) or _LIMITS.search(s) or s.count('"')%2 or
            s.count("<")!=s.count(">")or s.endswith(("...","…","-","/")) or
            re.search(r"(?i)\b(?:thesis|dissertation)\b[.,:]|(?:\(|\d{4}[.])\s*$|,\s*pp\.",s)
            or re.search(r"[\w][.]\s+[A-Z][a-z]+[,]\s*[A-Z]\.",s)):return
    return s


def _split(t,doi,author):
    """Split off a clearly delimited medium. Dots inside abbreviations are not outlets."""
    tmp=t.strip()
    from printed.complete_references import _enclosed
    if q:=_enclosed(tmp):
        if not q[1]and _title(q[0]):return 4,q[0],""
    tmp=tmp.rstrip(" .")
    if m:=re.fullmatch(r"(.+)\.\s+(R package version [\d.]+)",tmp,re.I):
        return 11,m[1],m[2]
    if tmp.endswith(("?“","?”","?\"")) and tmp.count("“")<=2:
        tmp=tmp[:-1].lstrip("“")
    if tmp.startswith("“")and tmp.count("“")==1 and not "”" in tmp:tmp=tmp[1:]
    if re.search(r"^[“「『]|[”」』]$",tmp):return
    if m:=re.fullmatch(r"(.+?)\.\s*([^.;{}:]{2,25}:\s*[^.;{}:]{2,49})",tmp):
        if (_PUB.search(m[2])or re.fullmatch(r"[가-힣 ]+:\s*[가-힣 ]{2,20}",m[2])) and not _DOT.search(m[1]):
            return 6,m[1],m[2]
    stops=list(_DOT.finditer(tmp))
    if len(stops)>1:return
    if stops:
        i=stops[0].start()
        a,b=tmp[:i].strip(),tmp[i+1:].strip()
        if len(key(b))<2 or re.search(r"[,;?!<>]|[.-]$",b)or len(key(b))>76:return
        if re.search(r"(?i)\b(?:u\.s|etc|corp|inc|vol|eds?|dr|vs|e\.g|i\.e|pp|no|mr|ms|prof|jr)$",a):return
        if _NEWS.search(b) and len(key(b))<=20:return 9,a,b
        if key(b)==key(author)or _PUB.search(b)or re.fullmatch("[가-힣]{3,8}",b)and re.search(r"연구|지침서|보고서|매뉴얼|조사|정책|지원",a):
            return 5,a,b
        if doi and re.fullmatch(r"[A-Z][a-zA-Z &-]{3,85}",b)and not b.startswith("In "):
            if re.search(r"(?i)\b(?:review|journal|health|practice|research|care|children|society|studies|education|quarterly)\b",b):
                return 7,a,b
        if re.fullmatch("[A-Z][A-Z0-9]{1,8}",b)and len(a)>15:return 9,a,b
        return
    if re.search(r"(?:[\d-]\s*[:;]\s*\d+[-–]\d+|[.][.]\s*$|[.]\s+[0-9]|[\d]{4}\s+\(?\d+\)?)",tmp):return
    if doi and len(key(tmp))>=12:return 8,tmp,""
    if tmp.endswith(("?","!")):return 12,tmp,""
    return 3,tmp,""


def separate(flow,r):
    from printed.complete_references import _balanced
    if not r.get("year")or not r.get("authors_raw")or not r.get("title")or r.get("source")or r.get("pages")or r.get("volume"):return
    orig=plain(r["title"])
    if not _ADDRESS.search(orig):return
    raw=plain(r["raw"])
    if len(raw)>880 or len(_ADDRESS.findall(raw))!=1:return
    m=_ADDRESS.search(raw)
    if not m or m.start()<15:return
    head=raw[:m.start()].strip()
    if r.get("num"):
        head=re.sub(r"^(?:\[)?"+re.escape(str(r["num"]))+r"(?:[.)]|\])\s+","",head)
    signed=_HEAD.fullmatch(head)
    if not signed:return
    author,y,month,first=signed.groups()
    if not (2<=len(key(author))<=165 and key(author)==key(r["authors_raw"]) and str(r["year"])==y):return
    if re.search(r"[“”]|[.]\s*(?:19|20)\d{2}\b",author):return
    link=raw[m.start():]
    if not (p:=_locator(link)):return
    address,note=p
    if not key(orig).endswith(key(first+link)):return
    if key(orig)!=key(first+link)and (not month or not key(orig).startswith(key(month))):return
    if not key(first)or len(key(first))<5:return
    n=r["page"]
    proof=flow.witness(n,raw)
    if not (proof and proof.get("mode")=="rows" and not proof["left"]and not proof["right"] and
            proof.get("ocr")and len(proof["rows"])<=11):return
    band=proof["rows"]
    size=band[0]["size"]
    if not (5<size<16 and all(abs(t["size"]-size)<1.4 for t in band)
            and all(.44*size<v["baseline"]-u["baseline"]<3*size for u,v in zip(band,band[1:]))):return
    if len(proof["ocr"])<2:
        proof["heading_ocr"]=flow.ocr(n,key(author+y+(month or"")+first))
        proof["link_ocr"]=flow.ocr(n,key(link))
        if len(proof["heading_ocr"])<2 or len(proof["link_ocr"])<1:return
    # Require an actual locator on the paper, not just a URL hallucinated by one engine.
    printed=" ".join(t["text"]for t in band)
    marker=_ADDRESS.search(printed)
    if not marker or len(_ADDRESS.findall(printed))!=1:return
    observed=_locator(printed[marker.start():])
    if not observed or observed[0]!=address or key(observed[1])!=key(note):return
    pre=printed[:marker.start()].strip()
    retriever=None
    if retrieval:=_RETRIEVE.search(first):
        retriever=retrieval[0].strip()
        first=first[:retrieval.start()].rstrip()
    if re.search(r"\(\s*(?:최종)?검색일",first):
        access=_TAIL.search(first)
        if not access or note:return
        note=access[0].strip(" .")
        first=first[:access.start()].rstrip()
    if not first.endswith((".","!","?","?”","?“",".”","」","』",'"'))and not retriever:return
    doi="doi.org/" in address.lower()
    if doi and not re.search(r"(?i)doi[.]org/10[.]\d{4,9}/",address):return
    if doi and r.get("doi")and key(r["doi"])!=key(address.split("doi.org/")[-1]):return
    if not (z:=_split(first,doi,author)):return
    rule,t,medium=z
    t=t.strip(" .")
    if (not _title(t) or not _balanced(medium)or key(t+medium)!=key(first)or
            not key(orig).endswith(key(t+medium+(note if note and key(note) in key(head) else"")+(retriever or"")+link))
            or not key(t)in key(pre)):return
    extra=None
    if rule==3:
        if (date:=re.search(r"\(((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[.]? [0-3]?\d)\)$",t)) and note:
            extra=date[1]
            t=t[:date.start()].rstrip()
            rule=16
        elif (tail:=re.fullmatch(r"(.+?)\s+–\s+([A-Z][A-Za-z ]{5,42})",t)) and retriever and key(tail[2])==key(address.split("/")[2].removeprefix("www.").split(".")[0]):
            t,medium=tail.groups()
            rule=17
        elif (city:=re.fullmatch(r"([가-힣]{2,9}:\s*([가-힣]{3,15}))\s+(.+)",note))and key(city[2])==key(author):
            medium=city[1];note=city[3]
            rule=14
        elif re.search(r"[‘’]",t) and month and (h:=re.fullmatch(r"(.+’)\s+([가-힣 ]{3,22})",t)):
            top=next((plain(v["text"])for v in band if key(v["text"]).endswith(key(h[1]))and plain(v["text"]).endswith("’.")),None)
            if not top or not re.search(r"[’]\.\s+"+re.escape(h[2])+r"[.]",pre):return
            start=next((j for j in range(len(top))if top[j].isalnum()and key(top[j:])==key(h[1])),None)
            if start is None:return
            t,medium=top[start:].strip(" ."),h[2]
            rule=15
        elif re.search(r"\[(?:[가-힣 ]+)\]$",t):rule=13
        elif retriever:rule=1
        elif month:rule=2
        elif note:rule=10 if "인출" in note or "에서" in note else 0
        elif not re.search(r"[가-힣]|[A-Za-z]{3}",t):return
    if re.search(r"[A-Za-z]+-\d+-[A-Z] [A-Z] ",t):
        t=re.sub(r"(?<=\d-[A-Z]) (?=[A-Z] )","",t)
    if medium.startswith("Retrievedfrom "):
        medium="Retrieved from "+medium[len("Retrievedfrom "):]
    if (not _title(t) or key(t) not in key(first)or (medium and not _balanced(medium)) or
            re.search(r"(?i)[(]zugriff|[.][가-힣]+:",address)):return
    if not medium and doi and len(key(t))<15:return
    if key(t)==key(r.get("authors_raw"))or key(t).startswith(key(address)):return
    if not medium:
        s=" ".join(v for v in (retriever,address,note)if v)
    else:s=medium
    if not s or len(s)>570:return
    proof.update(mode="complete_locator",printed_title=t,printed_source=s,access_locator=address,
                 attestation="byline_and_exact_address",full_text=raw)
    remarks=[z for z in (month,extra,retriever if medium else None,note if medium else None)if z]
    if remarks:proof["separate_note"]=" ".join(remarks)
    fields=dict(title=t,source=s)
    if doi and not r.get("doi"):fields["doi"]=address.split("doi.org/")[-1]
    return NAMES[rule],fields,proof
