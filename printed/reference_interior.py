"""When a local comma or a font change cut through a bibliographic title.

Work from the byline forward and the imprint backwards. An interior punctuation
mark cannot close a title on its own. Require a printed right boundary.
"""
import re

from printed.reference_pages import key, plain
from printed.complete_references import (RULES, _P, _YEAR, _body, _boundary, _imprint,
                                 _balanced, _journal, _sure_title, _joined,
                                 _enclosed, _AUTHOR_YEAR, title_ok)

_BAD=re.compile(r"""(?i)(?:\b(?:retrieved|accessed|doi|isbn|http|vol|ed|vols|trans|pubmed|pp|no)\b[.: ]|"""
                r"""[\x00-\x08\ufffd|{}]|[.]\s+\w+[,.]\s+[A-Z][.]\s|[.]\s+\(?(?:19|20)\d{2}"""
                r"""|제\s*\d+\s*[권집호]|[, ]\d+\s*\(\d+\)|[,.]\s*[\w ]{1,24}:\s*[^ ,]{1,12}$"""
                r"""|[가-힣]+대학교|학위논문|[.]\s+(?:In|eds?)\b|[A-Z]\.\s+[A-Z]\.)""")
_STRIP=re.compile(r"(?i)(?:\s+\(?https?\s*:\s*/|\s*,?\s+available at |[., ]+doi\s*:\s*10[.]|[.]\s+검색일)")
_JOURNAL=re.compile(r"(?i)\b(?:journal|archives|review|proceedings|annual|quarterly|bulletin|transactions)\b|(?:학회지|학술대회|학회보|학술지|연구원|연구|논문집|논총|법학|교육|회보|紀要|사상|학보|협회|발표회)")
_NOISE=re.compile(r'(?i)(?:^[(“"<]|[.)]\s+[(“"]?[A-Z][a-z]+\s+[A-Z][a-z]+|[*][^*]+[*]|<https?|[’"]\s+[A-Za-z]{2,} |[<“「〈『][^>”」〉』]{3,}[>”」〉』]\s*[,.:]\s*[<“「〈『])')


def _piece(row,t,*,strict=False):
    """Verify that a field actually stops at punctuation or a marked interior word."""
    t=t.strip(" .,")
    old=key(row.get("title"))
    if (len(old)<3 or not _sure_title(row,t) or _BAD.search(t) or t.count('"')%2 or
            t.count("<")!=t.count(">") or not _balanced(t) or len(t)>380):
        return False
    if strict and (re.search(r"[.!?]\s+[A-Za-z가-힣]{2,}",t) or t.startswith(("「","『","“",'"'))):
        return False
    if (any(old==key(k) for pair in re.findall(r'[「『“〈<"]([^」』”〉>"]+)[」』”〉>"]|(\[[^]]+\])',t)
            for k in pair if k)):
        return True
    if any(old==key(t[:q.start()]) for q in re.finditer(r"[,，:;\[<「『“\"]",t)):
        return True
    if any(old==key(t[q.end():]) for q in re.finditer(r"[,，:;）)]\s*",t)):
        return True
    return False


def _changes(row,t,s,**extra):
    data={"title":t}
    if s and s.strip(" .,") and key(s)!=key(row.get("source")):
        data["source"]=s.strip(" .,")
        if row.get("container_title") and key(row["container_title"])==key(row.get("source")):
            data["container_title"]=data["source"]
    return dict(data,**extra)


def _serial(row,body,raw):
    text=_STRIP.split(body)[0].strip(" ,")
    # OCR sometimes encodes the opening and closing mark with the same code.
    if text.startswith("“") and text.count("“")==2 and not text.count("”"):
        text="“"+text[1:].replace("“","”")
    if re.search(r"\d+\s*\(-\)\s*:\s*\d+-\d+",text):
        text=text.replace("(-):",":")
    text=re.sub(r"(?<=\))\s*\.\s*(?=\d{1,5}[-–]\d{1,5}\.?$)",", ",text)
    info=_imprint(text)
    if not info:
        return
    lead,fields,_=info
    if not fields.get("pages") or len(key(fields["pages"]))<2:
        return
    q=_boundary(lead)
    rule=None
    if (not q and (m:=re.fullmatch(r"(.+),\s*([A-Z][a-zA-Z '.&-]{4,90})",lead)) and
            (_JOURNAL.search(m[2]) or fields.get("issue") and
             re.fullmatch(r"(?:[A-Z][a-z]+ ){1,3}[A-Z][a-z]+",m[2])) and _journal(m[2])):
        q=m[1],m[2],"comma"
        rule=RULES[63]
    if not q:
        return
    t,s,kind=q
    if (not _journal(s) or not _balanced(t) or re.search(r"(?i)(?:\bof|\band|\bin|&|,|-)$",s)
            or re.search(r"(?i)\d\d\d\d|[.,]\s*No\b|^in\b",s) or
            any(row.get(k)and key(row[k])!=key(fields.get(k))for k in ("volume","issue"))):
        return
    old=key(row["title"])
    pages=key(row.get("pages"))
    if pages and pages!=key(fields["pages"]):
        if not (fields.get("issue")and "-"in fields["issue"]and pages==key(fields["issue"])
                and not row.get("issue")):
            return
        rule=RULES[56]
    if (old==key(s) and row.get("grammar")=="italic" and old in key(t)
            and re.search(r"\*[^*]{2,110}\*",raw) and _sure_title(row,t)):
        rule=RULES[55]
    elif not _piece(row,t,strict=True):
        return
    if rule is None:
        if kind=="quoted"and body.count("“")==2 and body.count("”")==0:
            rule=RULES[58]
        elif "(-)"in body:
            rule=RULES[74]
        elif re.search(r"\)\s*\.\s*\d+[-–]\d+",body):
            rule=RULES[75]
        elif "available at "in body and not re.search(r"\.\s+",t):
            rule=RULES[63]
        elif re.search(r"\d+\s*[(]\d+[)]",body) and _JOURNAL.search(s) and not row.get("source_review"):
            rule=RULES[63]
        else:
            return
    return rule,_changes(row,t,s,**fields),raw


def _after(row,body,raw):
    text=_STRIP.split(body)[0].strip()
    if len(text)>730:
        return
    sections=[
        (57,r"^(.{7,290}?)(?:[.]\s+|\s+(?=\(?Unpublished|[가-힣]{2,9}대학교\s))(\(?(?:Unpublished\s+)?(?:Ph\.?D\.?|MA|Master['’]?s?|Doctoral)\s+(?:dissertation|thesis)\b.{2,180}|[가-힣]{2,16}대학교[^.]{0,22}(?:석사|박사)\s*학위\s*논문|(?:석사|박사)학위논문\.\s*[^.]{2,65})\.?$"),
        (59,r"^(.{5,300}?)\s*[.]?\s+(\(?(?:Updated\s+)?(?:\d+(?:st|nd|rd|th)|Second|Third|Fourth)\s+(?:edition|ed\.)[.)]*\s+.{2,100})$"),
        (60,r"^(.{6,295}?)\.\s+((?:\d{4}\.\s*\d\d?[.]\s*\d\d?\.?|보도자료\s*\(\d{4}/\d\d?/\d\d?\.\)|\[보도자료\]|[<『「][^<>『』「」]{2,65}[>』」],\s*(?:[A-Z]{1,3})?\d{2,4}[-(년][^,]{1,16})[.]?)$"),
        (61,r"^(.{7,300}?)[.]\s+(In\s*:?\s+(?:International Conference|Proceedings of the|[A-Z][A-Za-z]+\s+(?:Journal|Annual))[^|]{2,200})$"),
        (62,r"^(.{6,280}?)[,.]\s+([a-zA-Z가-힣 ]{2,24}:\s+[^,.:\d]{2,55})[.]?$"),
        (64,r"^(.{8,270}?)[.?!]\s+((?:[^.]{2,35}[.]\s+)?Retrieved\s+(?:[A-Z][a-z]{2,10}|[0-9]).{4,125})$"),
        (67,r"^(.{7,280}?)\.\s+((?:[A-Z][^.,]*?\b(?:Journal|Review)\b[^.,]{1,59}|Journal of [A-Za-z &-]{3,60}|[가-힣]+학술대회 [가-힣 ]{2,28})(?:,\s*\d{1,3})?[.,]?)$"),
        (83,r"^(.{7,220}?)\s*(\([가-힣]{1,3}판\)\.\s*[가-힣]+:\s*[^.]{2,28}\.?)$"),
        (70,r"^(.{6,230}\[[A-Za-z, .-]{6,136}\])\.\s*(\([^)]*공역\)\.\s*[^.]{2,52}\.\s*\(원[본서][^)]*\)\.?)$")
    ]
    for rule,pat in sections:
        m=re.fullmatch(pat,text,re.I if rule in(57,59)else 0)
        if not m:
            continue
        t,s=m[1].strip(" ."),m[2].strip(" .,")
        if not _piece(row,t,strict=True) or not _balanced(s) or s.endswith((" of"," in"," and","&")):
            continue
        if rule==62:
            # A place, jurisdiction, editor or series following a comma is not a subtitle.
            if re.match(r"^[A-Z]{2,3}:",s):
                continue
            ending=t.split(",")[-1].strip()
            if (not re.search(r"(?:중심으로|하다|에 관한 연구|고찰|방법|통해|대하여)$",ending)
                    and not (":" in ending and len(ending.split())>=6
                             and re.search(r"\s+and\s+",ending) and ending[0].isalpha())):
                continue
            if (re.search(r"(?:[A-Z][a-z]+[.,] [A-Z]\.|사업|보고서|세미나|토론회|[a-z][A-Z]|권|집$|대회|제\d|[가-힣]정책|[가-힣]자료집|[가-힣]Brief$)",t)
                    or re.search(r"\b(?:In|and|of)\b",s.split(":")[0])
                    or len(key(row["title"]))<6 and ", " not in t):
                continue
        if rule==64:
            if re.search(r'\b(?:[A-Z][a-z]+\.) [A-Z][a-z]+\.',t):
                continue
            if text[len(m[1]):].startswith(("!","?")):
                t+=text[len(m[1])]
            if s.endswith(("from:", "from")):
                loc=re.search(r"https?://\S+$",body)
                if not loc:
                    continue
                s+=" "+loc[0]
        if rule==60 and (link:=re.search(r"https?://\S+$",body)):
            s+=". "+link[0]
        if rule==67 and (not _JOURNAL.search(s) or not re.search(r"[.,]$",text) or re.search(r"[A-Za-z]\s+\d{4}",s)):
            continue
        return RULES[rule],_changes(row,t,s),raw


def _inside_marks(row,body,raw):
    old=key(row["title"])
    m=re.fullmatch(r"(.+?)\s*<([^<>]{6,200})>\s*[,\.]?\s*(\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.?|https?://[^|]+)",raw)
    if (m and _piece(row,m[2],strict=True) and not re.search(r"\d{4}\b",m[1])
            and m[1].rstrip().endswith(",")):
        return RULES[65],_changes(row,m[2],m[3]),raw
    m=re.fullmatch(r"(.{2,90}?)[. ]+("+_YEAR+r")[a-z]?\.\s+\*([^*]{5,190})\*\.?\s*(.{0,90})",raw)
    if (m and key(m[1])==key(row.get("authors_raw")) and m[2]==str(row["year"])
            and _piece(row,m[3]) and not re.search(r"[<>*]|https?:|\.\s+",m[3]) and
            re.fullmatch(r"[^*]{1,62}\.?",m[4])):
        return RULES[66],_changes(row,m[3],m[4]),raw
    if not body:
        return
    if q:=_printed_heading(row,body,raw):
        return q
    head=_STRIP.split(body)[0].strip()
    if q:=_enclosed(head):
        t,tail=q
        if not _piece(row,t) or not _balanced(tail):
            return
        if (re.fullmatch(r"(?i)[a-zA-Z가-힣0-9.:& /-]{2,56}",tail)
                and re.search(r":|/",tail) and head.startswith("<") and len(t.split(","))>=2):
            return RULES[68],_changes(row,t,tail),raw
        if (re.fullmatch(r"[『「][^『』「」]{2,40}[』」]\s*(?:제\s*\d+\s*[호권집].{0,48}|[0-9(].{1,36})\.?",tail)
                and old in key(t) and "“"in head):
            return RULES[71],_changes(row,t,tail),raw


def recover(row):
    if not row.get("title")or not row.get("year") or len(row["raw"])>1050:
        return
    raw=plain(row["raw"])
    if not (re.search(r'[,“<「『*"]',raw) and key(row.get("title")) in key(raw)):
        return
    body=_body(row,raw)
    if body:
        if not re.search(r'\b(?:19|20)\d\d[a-z]?\)\.\s+\w{2}',body):
            v=_serial(row,body,raw) or _after(row,body,raw)
            if v:
                return v
    if (v:=_inside_marks(row,body,raw)):
        return v
    m=re.fullmatch(r"(\[\d+\]|\d+\.)\s*(.{3,56}?),\s+(.{6,240}),\s+([A-Z][A-Za-z &]+(?:Association|Journal|Press|University|Publishing|Conference)),\s*pp?\.\s*("+_P+r"),\s*("+_YEAR+r")\.?",raw)
    if (m and str(row["year"])==m[6] and key(row.get("authors_raw"))==key(m[2])
            and _piece(row,m[3],strict=True) and m[3].count(",")>=2 and re.search(r", and\b",m[3])):
        return RULES[73],_changes(row,m[3],m[4],pages=m[5]),raw


def from_page(flow,row,rule,fields):
    """A print row dropped by OCR may include all or part of the journal and volume."""
    if rule==RULES[83] and (v:=_edition_proof(flow,row,fields)):
        return v
    if rule is not None and (v:=_imprint_proof(flow,row,rule,fields)):
        return v
    if fields.get("title") and (v:=_marked_proof(flow,row,rule,fields)):
        return v
    if (not row.get("year") or not row.get("title") or len(row["raw"])>1000
            or row.get("printed_structure") or not row.get("authors_raw")):
        return
    old=key(row["title"])
    if len(old)<4:
        return
    text=plain(row["raw"])
    body=_body(row,text)
    if not body or not any(key(body[:m.start()])==old for m in re.finditer(r"[,，]",body)):
        return
    m=re.search(r"(?i)(?:[,.:]\s*(?:pp?[.]\s*)?)(\d{1,6}(?:[-–]\d{1,6})?)\.?\s*$",_STRIP.split(body)[0])
    if not m:
        return
    n=row["page"]
    p=m[1]
    if (not row.get("pages") and len(p)<3) or (row.get("pages") and key(p)!=key(row["pages"])):
        return
    for first,tail,proof in flow.serial_panels(n,text,p):
        physical=_joined(first[0]["text"],first[1:]+tail)
        t=_body(row,physical)
        if not t or not (z:=_imprint(t)) or key(z[1].get("pages"))!=key(p):
            continue
        if not (q:=_boundary(z[0])):
            continue
        title,s,kind=q
        if (kind not in ("sentence","abbreviation") or not _piece(row,title,strict=True)
                or key(title) not in key(body) or not _journal(s) or len(key(s))<4
                or len(s)>84 or re.search(r"(?i)\d|(?:\b(?:in|and|of|with|for)|&)$",s)):
            continue
        loc=z[1]
        if any(row.get(k) and key(row[k])!=key(loc.get(k))for k in ("volume","issue","pages")):
            continue
        tok="".join(key(loc.get(k)) for k in ("volume","issue","pages"))
        ending=key(_STRIP.split(body)[0]).split(key(title),1)[-1]
        # The stored tail must agree in order, with a single part missing.
        full=key(s)+tok
        if full==ending or not any(full.startswith(ending[:j]) and full.endswith(ending[j:])
                    for j in range(len(ending)+1)) or len(ending)<3:
            continue
        if not tok or len(full)<=len(ending) or len(full)-len(ending)>53:
            continue
        if tail:
            for name,page,rows in (("ocr_first",n,first),("ocr_tail",proof["last_page"],tail)):
                proof[name]=flow.ocr(page,key("".join(v["text"]for v in rows)))
            if not proof["ocr_first"] or not proof["ocr_tail"]:
                continue
        else:
            proof["ocr"]=flow.ocr(n,key(title))
            proof["ocr_journal"]=flow.ocr(n,full)
            proof["ocr_end"]=flow.ocr(n,key(first[-1]["text"]))
            if (not proof["ocr"] or not proof["ocr_journal"] and not proof["ocr_end"]
                    or len(proof["ocr"])+len(proof["ocr_journal"])+len(proof["ocr_end"])<3):
                continue
        # Only this journal+locator interval may expand. The title itself occurs verbatim.
        proof.update(full_text=physical,base_rule=rule,printed_title=title,
                     printed_source=s,attestation="contained_head_with_one_missing_run")
        return RULES[54],_changes(row,title,s,**loc),proof


def _printed_heading(row,body,raw):
    old=key(row.get("title"))
    if not old or len(old)<3:
        return
    q=re.fullmatch(r"(.{7,215}?)(?:[.]\s*|\s+)([『「][^『「』」]{2,55}[』」])\s*[.,]?\s*(?:Vol\.\s*)?(\d{1,3})(?:\s+No\.\s*(\d{1,3}))?[.:]\s*(?:pp[.]\s*)?("+_P+r")\.?",body)
    if (q and _piece(row,q[1],strict=True) and _JOURNAL.search(q[2]) and key(q[1]).endswith(old)
            and all(not row.get(k)or key(row[k])==key(s) for k,s in zip(("volume","issue","pages"),q.groups()[2:]))):
        return RULES[76],_changes(row,q[1],q[2],volume=q[3],pages=q[5],
                                  **({"issue":q[4]} if q[4] else {})),raw
    q=re.fullmatch(r'(.{9,170}["”])[, .]+([^,.]{2,45}(?:Publishers|Press|Books|, \d{4}\.\d\d?[.]\d\d?))\.?',body)
    if (q and _piece(row,q[1],strict=True) and not q[1].startswith(('"',"“"))
            and not re.search(r'\.\s+\w+|[“"].+[”"]\s+',q[1])
            and key(q[1]).endswith(old) and len(key(q[1]))-len(old)>=5):
        return RULES[78],_changes(row,q[1],q[2]),raw
    q=re.fullmatch(r'([^?]{8,184}\?)\s+\*([^*]+)\*\.\s+\*([^*]+)\*,\s*(\d+)\((\d+)\):\s*('+_P+r')\.?',raw)
    if (q and key(q[2])==old and _journal(q[3]) and _JOURNAL.search(q[3]) and
            (first:=_body(row,q[1])) and not re.search(r"[.]\s+",first)
            and (not row.get("pages")or key(row["pages"])==key(q[6]))):
        return RULES[80],_changes(row,first+" "+q[2],q[3],volume=q[4],issue=q[5],pages=q[6]),raw
    if (m:=re.fullmatch(r"""(.{5,230}[”"])[. ]+\s*(Retrieved\s+[a-zA-Z]{3,9}\s+.{4,45}\bfrom:?\s+https?://.+)""",body)):
        if (_piece(row,m[1]) and not m[1].startswith(("“",'"')) and key(m[1]).endswith(old)
                and len(key(m[1]))-len(old)>=14 and not re.search(r'\.\s+[A-Z]|[,;]\s*[A-Z][a-z]+\s*\(',m[1])):
            return RULES[81],_changes(row,m[1],m[2]),raw
    if (m:=re.fullmatch(r"(.{7,180}?“[^”]+”)\.\s+(\(검색일\s+\d{4}[^)]+\)\.\s*https?://.+)",body)):
        if (_piece(row,m[1]) and key(m[1]).endswith(old) and not m[1].startswith("“")
                and not re.search(r'[.]\s+[가-힣]',m[1])):
            return RULES[81],_changes(row,m[1],m[2]),raw


def _marked_proof(flow,row,rule,fields):
    if rule not in {RULES[k] for k in (12,13,18,24,25,26,57,71,76,78,79)}:
        return
    n=row["page"]
    t=key(fields["title"])
    v=dict(row,**fields)
    y=key(v.get("year"))
    if len(t)<10 or not y or key(row.get("title")) not in t or not _balanced(fields["title"]):
        return
    # Locate only independently complete components: author spelling can differ across OCR
    # without changing the subsequent printed year and the physically closed title.
    for text in (y+t,t):
        witness=flow.witness(n,text)
        if not witness or witness.get("mode")!="rows" or len(witness.get("ocr",{}))<2:
            continue
        where=flow.locate(n,text)
        c,a,b,x,z=where
        lines,stream,_=flow.column(n,c)
        if b-a>9 or any(abs(u["size"]-lines[a]["size"])>1.1 for u in lines[a:b+1]):
            continue
        around=key(" ".join(x["text"]for x in lines[a:b+3]))
        if y+t not in around:
            continue
        source=key(v.get("source"))
        after=around.split(y+t,1)[-1]
        if not source or len(source)<3:
            continue
        if (after.startswith("뺷"+source+"뺸") and set(fields)=={"title"} and
                re.match(r"뺷"+re.escape(source)+r"뺸제\d+[권호집]",after)
                and len(witness["ocr"])>=2 and len(flow.ocr(n,source))>=2):
            witness.update(rows=lines[a:b+2],base_rule=rule,range="marked_serial",source_anchor=source)
            return RULES[72],fields,witness
        if after.startswith(source):
            if fields.get("source") and not flow.ocr(n,source):
                continue
            if any(key(w)not in after for k,w in fields.items()if k in ("volume","issue","pages")):
                continue
            if ("year"in fields and not flow.ocr(n,y+t)) or "container_title"in fields and key(fields["container_title"]) not in after:
                continue
            if set(fields)-{"title","year","source","container_title","volume","issue","pages"}:
                continue
            witness.update(rows=lines[a:min(len(lines),b+3)],base_rule=rule,
                           range="year_title_and_separate_source",source_anchor=source)
            return RULES[71],fields,witness
    # Check a hard page break with one unambiguous next-page tail, after its running head.
    z=key(row["raw"])
    if n>=flow.count or len(z)<22 or not t in z:
        return
    if not (w:=flow.locate(n,z[:13])):
        return
    c,a,b,left,_=w
    lines=flow.column(n,c)[0]
    if left or a<len(lines)-5:
        return
    prefix=key(" ".join(x["text"]for x in lines[a:]))
    suffix=z[len(prefix):]
    if not z.startswith(prefix) or not suffix or not (w:=flow.locate(n+1,suffix)):
        return
    c2,aa,bb,l,r=w
    rest=flow.column(n+1,c2)[0]
    if (l or r or c2!=0 or aa>1 or bb-aa>3 or
            abs(rest[aa]["size"]-lines[-1]["size"])>1.1 or rest[aa]["box"][1]>.27*flow.at(n+1)["height"]):
        return
    first=flow.ocr(n,prefix)
    tail=flow.ocr(n+1,suffix)
    if not first or not tail or not set(first).intersection(tail):
        return
    return RULES[77],fields,dict(first_page=n,first=lines[a:],first_column=c,
            last_page=n+1,last_column=c2,tail=rest[aa:bb+1],full_text=plain(row["raw"]),
            ocr_first=first,ocr_tail=tail,style="page",base_rule=rule,mode="split_heading")


def _imprint_proof(flow,row,rule,fields):
    n=row["page"]
    v=dict(row,**fields)
    t,s,y,b,i,p=[key(v.get(k))for k in ("title","source","year","volume","issue","pages")]
    if not (t and len(t)>=8 and s and b and p):
        return
    if rule in RULES[8:11]:
        # Independently read a complete numeric citation in the same numbered row.
        # The two spellings may differ in a stored diacritic, never a base letter.
        import unicodedata
        from printed.complete_references import _numbered
        def spell(q):
            return "".join(z for z in unicodedata.normalize("NFD",key(q))if z.isalnum())
        block=flow.witness(n,t+s+y+b+i+p)
        if not block or block.get("mode")!="rows" or len(block.get("ocr",{}))<2:
            return
        col,a,end,*_=flow.locate(n,t+s+y+b+i+p)
        ls=flow.column(n,col)[0]
        for first in (a,max(0,a-1),max(0,a-2)):
            rows=ls[first:end+1]
            text=plain(" ".join(x["text"]for x in rows))
            if not (test:=_numbered(row,text)):
                continue
            if (test[0]!=rule or any(test[1].get(k)!=val for k,val in fields.items()
                                      if k not in ("authors","authors_raw"))):
                continue
            left=fields["authors"];right=test[1]["authors"]
            if left==right or len(left)!=len(right) or any(spell(x)!=spell(z)for x,z in zip(left,right)):
                continue
            if not (credit:=flow.ocr(n,key(fields["authors_raw"]))):
                continue
            block.update(rows=rows,base_rule=rule,printed_authors=right,ocr_credit=credit,
                         range="same_printed_letters_and_ocr_accents")
            return RULES[86],fields,block
        return
    if (rule not in RULES[11:17] or set(fields)-{"title","source","volume","issue","pages","container_title"}
            or not y or not s or len(t)<9 or len(b)>=4):
        return
    for mid in (s+"제"+b+"권"+("제"+i+"호"if i else""),s+"제"+b+"집"+("제"+i+"호"if i else""),
                s+b+i+"article",s+"vol"+b+("no"+i if i else "")):
        proof=flow.witness(n,y+t+mid+p)
        if not proof or not proof.get("rows") or len(proof["ocr"])<2:
            continue
        proof.update(base_rule=rule,range="printed_volume_labels")
        return RULES[84],fields,proof


def _edition_proof(flow,row,fields):
    n=row["page"]
    t=key(fields["title"])
    where=flow.locate(n,t)
    if not where or len(t)<12:
        return
    c,a,b,l,r=where
    if a!=b:
        return
    line=flow.column(n,c)[0][a]
    if not (body:=_body(row,plain(line["text"]))):
        return
    p=re.fullmatch(r"(.{7,220}?)\s*(\([가-힣]{1,3}판\)\.\s*[가-힣]+:\s*[^.]{2,28})\.?",body)
    if (p and key(p[1])==t and key(p[2].split(").")[-1])==key(fields["source"].split(").")[-1])
            and len(flow.ocr(n,t))>=2 and flow.ocr(n,key(p[2]))):
        return RULES[83],dict(fields,source=p[2]),dict(page=n,mode="edition_line",
            rows=[line],ocr=flow.ocr(n,t),edition=flow.ocr(n,key(p[2])))

