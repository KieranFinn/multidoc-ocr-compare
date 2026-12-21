"""Find a printed heading from the hanging indent, even if OCR inserted a closing quote.

An observed row may replace an OCR title only when the printed author/year,
the title marks, the source and terminal locator describe a single item.
"""
import re

from printed.reference_pages import key,plain
from printed.reference_outer import _START, _serial, _EXTENT
from printed.reference_register import _linegroup

NAMES=("twice_read_title_end","degree_after_damaged_quote","journal_after_full_indent",
       "numbered_paper_in_collection","cited_court_date","author_before_folded_report",
       "foreign_title_after_original","press_after_broken_word","quoted_book_with_city",
       "quoted_series_lost_letter","repaired_credit_before_heading","turn_into_marked_issue",
       "printed_parallel_degree","translated_title_in_serial")
_BY=re.compile(r"(?:\s*(?:[·・‧.･ㆍ]|,)\s*)")


def _credit(actual,old,who,r):
    if key(actual)==key(old):return {}
    if not who or len(who)<2 or not all(re.fullmatch(r"[가-힣]{2,5}",t)for t in who):return
    if key("".join(who))!=key(old):return
    names=_BY.split(actual.strip(" .,"))
    if (len(names)!=len(who)or any(not re.fullmatch(r"[가-힣]{2,5}",t)for t in names)
            or len(key(old))!=len(key(actual))or sum(a!=b for a,b in zip(key(old),key(actual)))!=1):return
    return dict(authors=names,authors_raw="·".join(names))


def _bind(text,band,flow,proof):
    """Join a broken word if observed intact in this article, or at a one-letter carry."""
    for u,v in zip(band,band[1:]):
        t=plain(u["text"]);y=plain(v["text"])
        a=re.search(r"([A-Za-z가-힣]+)(-?)$",t)
        b=re.match(r"([a-z가-힣]+)(\s*:|\s|[.]|$)",y)
        if not a or not b:continue
        term=a[1]+b[1]
        phrase=a[1]+a[2]+(""if a[2]else" ")+b[1]
        if text.count(phrase)!=1:continue
        if re.fullmatch("[a-zA-Z]+",term):
            if min(len(a[1]),len(b[1]))>=4 and not a[2]:continue
        elif re.fullmatch("[가-힣]+",term):
            if len(term)>9 or a[2]:continue
        else:continue
        witness=[k for k,p in flow.spelling().items()if term.lower() in p.lower()]
        if witness or (not a[2]and len(b[1])<=2 and b[2].strip()==":" and
           (re.fullmatch("[a-zA-Z]{5,}",a[1])or re.fullmatch("[가-힣]",a[1]))):
            proof.setdefault("word_boundaries",[]).append(dict(fragment=phrase,word=term,pages=witness))
            text=text.replace(phrase,term)
    return text


def _panels(flow,n,r,s):
    """Use only complete beginning and end lines. Exact uniqueness in the same column."""
    from printed.complete_references import _joined
    raw=key(s)
    if len(raw)<21:return
    left=flow.locate(n,raw[:13])
    starts=[]
    if left and not left[3]:starts.append(left[:2])
    if not starts and (r.get("authors_raw") or "") and len(key(r["authors_raw"]))>=5:
        ident=key(r["authors_raw"])+str(r["year"])
        for c,col in enumerate(flow.at(n)["columns"]):
            for j,item in enumerate(col):
                first=key(item["text"])[:len(ident)]
                if len(first)==len(ident) and first.endswith(str(r["year"])) and sum(x!=y for x,y in zip(ident,first))==1:
                    starts.append((c,j))
    if len(starts)!=1:return
    c,i=starts[0]
    lines=flow.column(n,c)[0]
    for j in range(i+1,min(len(lines),i+8)+1):
        band=lines[i:j]
        if not _linegroup(band):break
        text=plain(_joined(band[0]["text"],band[1:]))
        k=key(text)
        if len(k)<20 or abs(len(k)-len(raw))>max(55,len(raw)*.72)or flow.locate(n,k)!=(c,i,j-1,0,0):continue
        if not (raw.endswith(k[-6:]) or raw.startswith(k) and raw[len(k):] and k.endswith(raw[len(k):])
                or k.startswith(raw)and not r.get("pages") or
                len(k)==len(raw) and k[-7:]==raw[-7:]):continue
        votes=flow.ocr(n,k)
        if not votes:continue
        proof=dict(page=n,rows=band,column=c,mode="hanging_title",ocr=votes,full_text=text)
        yield band,text,proof


def _volume(tail,s):
    x=tail.strip(" .")
    p=re.fullmatch(r"[\uf000『「]?([^『』「」\uf000]*?)[\uf000』」]?\s*,?\s*(\d{1,3})\s*(?:\((\d+)\))?\s*[:,]\s*"+_EXTENT+r"\.?",x)
    if (p and len(key(p[1]))>=2 and (key(p[1])==s or
            x.startswith(("\uf000","『","「"))and len(s)>=5 and len(key(p[1]))==len(s)and
            sum(a!=b for a,b in zip(key(p[1]),s))==1)):
        return p[1].strip(),dict(volume=p[2],pages=p[4],**({"issue":p[3]}if p[3]else{}))
    p=re.fullmatch(r"[\uf000『「]?([^『』「」\uf000]+)[\uf000』」]?\s+제?\s*(\d{1,3})(?:권|집)\s*(\d{1,3})\s*호\s*[,.]\s*"+_EXTENT,x)
    if p and (key(p[1])==s or not s):
        return p[1].strip(),dict(volume=p[2],issue=p[3],pages=p[4])
    p=re.fullmatch(r"(?i)[『「]([^『』「」]+)[』」]\s*vol[.]\s*(\d+),\s*no[.]\s*(\d+),\s*"+_EXTENT,x)
    if p and key(p[1])==s:
        return p[1].strip(),dict(volume=p[2],issue=p[3],pages=p[4])
    return _serial(tail)


def _item(flow,r,band,text,proof):
    from printed.complete_references import _enclosed,title_ok,_balanced
    old=key(r["title"])
    raw=key(r["raw"])
    q=key(text)
    old_y=str(r["year"])
    old_s=key(r.get("source"))
    n=r["page"]
    # A bilingual original and its printed translation may appear in the same entry.
    m=re.fullmatch(r'([^()]+)\s*\(([^()]{3,56}),\s*((?:19|20)\d{2}),\s*"([^"]+)",\s*([^,]+),\s*Vol\.\s*(\d+)\)',text)
    if m:
        if (len(proof["ocr"])<2 or old_y!=m[3]or key(m[5])!=old_s or not key(m[4]).startswith(old)
              or len(old)<6 or key(m[4])==old or not q.startswith(key(r.get("authors_raw"))+old_y)
              or q.replace(key(m[4]),old)!=raw or len(band)<2 or "-" not in m[4]):return
        t=_bind(m[4],band,flow,proof)
        if t==m[4]or not title_ok(t)or not _balanced(t):return
        proof.update(attestation="bilingual_translation_and_publisher",printed_title=t,printed_source=m[5])
        return NAMES[6],dict(title=t,volume=m[6]),proof
    signed=text
    num=r.get("num")
    if r["style"]=="numbered" and num:
        if not (m:=re.fullmatch(r"(\d+)[.]\s+(.+)",text)) or str(num)!=m[1]:return
        signed=m[2]
    a=_START.fullmatch(signed)
    if not a:return
    name,y,b=a.groups()
    author=_credit(name,r.get("authors_raw"),r.get("authors"),r)
    translator=bool(re.fullmatch(r"[가-힣]{2,5}\.\s*[가-힣]{2,5}\s*역",name))
    if author is None and not translator:return
    if author and (len(proof["ocr"])<2 or key(name).isdigit()):return
    if not (pair:=_enclosed(b)):return
    t,tail=pair
    k=key(t)
    if (k==old or len(k)<6 or not tail or len(k)>230 or not title_ok(t)or not _balanced(t)
            or key(t+tail)not in q or re.search(r"(?:\ufffd|\x00)",t)or t.count('"')%2):return
    fields={}
    code=None
    s=tail.strip(" .,")
    if y!=old_y and not (num and old_y in t and re.search(r"\d{4}[.]\s*\d+[.]\s*\d+[.]\s*선고",t)):return
    if author and y!=old_y:return
    if (num and old in old_s and (m:=re.fullmatch(r"[\uf000『]([^『』\uf000]+학술대회)[\uf000』],\s*"+_EXTENT,s))
          and key(m[1])==old and raw==q and len(proof["ocr"])>=2):
        code=3
        s=m[1];fields.update(container_title=s,pages=m[2])
    elif serial:=_volume(s,old if old and old in old_s else old_s):
        s,fields=serial
        if not s or key(s) not in q:return
        t=_bind(t,band,flow,proof)
        if author:
            if (key(s)!=old or old!=old_s or raw.replace(key(r.get("authors_raw")),key(name),1)!=q):return
            code=10
            fields.update(author)
        elif num and y!=old_y and key(s)==old and old in old_s and q==raw and len(proof["ocr"])>=2:
            code=4
            fields["year"]=y
        elif (raw.startswith(q)and len(raw)>len(q)+8 and q.endswith(raw[len(q):]) and k.endswith(old)
               and r.get("pages")and len(proof["ocr"])>=2):
            code=0
        elif (q.startswith(raw) and k.startswith(old)and len(k)>len(old)+6 and not old_s and
              len(band)>1 and raw==key(band[0]["text"])and y==old_y):
            first=flow.ocr(n,raw)
            extra=flow.ocr(n,q[len(raw):])
            if min(len(first),len(extra))<2:return
            proof.update(heading=first,continuation=extra)
            code=11
        elif (k.endswith(old) and len(old)>=6 and key(s)==old_s and r.get("pages") and not author
                and "\ufffd"in r["raw"]and len(proof["ocr"])>=2 and q[:10]==raw[:10]and q[-14:]==raw[-14:]):
            code=9
        elif old_s and old in old_s and r.get("pages") and not author and key(s)not in k:
            if q!=raw and not (q.startswith(raw[:9]) and q.endswith(raw[-6:])
                    and (abs(len(q)-len(raw))<=2 and key(s)in (old,old_s) or
                         k in raw and key(s)[:2]==old[:2] and len(q)==len(raw))):return
            if not (key(s)==old or (k in raw and len(key(s))==len(old) and
                   sum(x!=y for x,y in zip(key(s),old))==1)):return
            if len(proof["ocr"])<2 and not (len(flow.ocr(n,k))>=2 or len(flow.ocr(n,key(s)))>=2):return
            if key(s)!=old and len(flow.ocr(n,key(s)))<1:return
            code=2
        else:return
    elif author:return
    elif (k.startswith(old)and len(k)>len(old)+3 and q==raw and len(proof["ocr"])>=2 and
          re.fullmatch(r"[가-힣 ]+대학교\s+(?:석사|박사)학위\s*논문",s) and
          len(band)>1 and key(band[0]["text"]).endswith(old)):
        code=1
        t=_bind(t,band,flow,proof)
    elif (k.startswith(old) and q==raw and len(proof["ocr"])>=2 and len(k)>len(old)+5 and
          re.fullmatch(r"Ph\.D\. Diss\., [\w ]+ University",s) and "“"in t and "”"in t):
        code=12
    elif (len(proof["ocr"])>=2 and re.fullmatch(r":\s*[\w ]+ Press",s) and len(k)>=20 and
          key(name)==key(r.get("authors_raw")) and old.endswith(key(s)) and k.startswith(old[:-len(key(s))])
          and q.startswith(raw[:-len(key(s))])and q.endswith(key(s))and len(k)>len(old)):
        code=7
        s=s[1:].strip()
        t=_bind(t,band,flow,proof).replace(" :",":")
        fields["publisher"]=s
    elif (key(s)==old_s and key(r.get("container_title"))and key(s).startswith(key(r["container_title"]))
          and re.fullmatch(r"[^.:]{5,55}\s*[.]\s*[가-힣 ]+\s*:\s*[가-힣 ]+",s) and "," in t
          and len(k)>len(old)+2 and len(k)==len(t.replace(",","").replace(" ",""))
          and len(q)==len(raw) and sum(u!=v for u,v in zip(q,raw))==1 and len(flow.ocr(n,k))>=2):
        code=8
    elif (translator and "," in t and (m:=re.fullmatch(r"([가-힣]+)\s+"+_EXTENT,s))and
          r.get("pages")and key(s)==old_s and key(m[1])==key(r.get("container_title"))and
          len(q)==len(raw) and old and len(old)>9 and len(k)>len(old)+3
          and len(name)==len(plain(r.get("authors_raw")))and name[1:]==plain(r["authors_raw"])[1:]
          and sum(u!=v for u,v in zip(q,raw))<=4 and len(flow.ocr(n,key(s)))>=2):
        code=13
        s=m[1]
        if r.get("authors")and r["authors"][0]==r["authors_raw"].split(".")[0]:
            fields.update(authors_raw=name,authors=[name.split(".")[0]]+r["authors"][1:])
    else:return
    if author is None and code!=13:return
    if y!=old_y and code!=4:return
    if r.get("pages")and fields.get("pages") and key(r["pages"])!=key(fields["pages"]):return
    for h in ("issue","volume"):
        if r.get(h)and fields.get(h)and key(r[h])!=key(fields[h]):
            if not (h=="issue"and r[h]==fields.get("volume")and not r.get("volume")and
                     re.search(r"\d+(권|집)",tail)):return
    if key(t+s) not in q or not title_ok(t):return
    if key(s)!=old_s or not _balanced(str(r.get("source")or "")):fields["source"]=s
    fields["title"]=t
    proof.update(attestation="hanging_title_and_imprint",printed_title=t,printed_source=s,printed_year=y)
    return NAMES[code],fields,proof


def _report(flow,r):
    from printed.complete_references import _enclosed,_joined,title_ok
    n=r["page"]
    if (r.get("pages")or r.get("source") or not r["title"].startswith(("「","｢"))
            or not r.get("authors") or len(r["authors"])<2 or n>=flow.count):return
    t=key(r["title"])
    if len(t)<8 or not key(r["raw"]).endswith(t)or not (spot:=flow.locate(n,t))or spot[-1]:return
    c,i,j=spot[:3]
    if i!=j:return
    line=plain(flow.at(n)["columns"][c][i]["text"])
    a=_START.fullmatch(line)
    if not a or a[2]!=r["year"]or key(a[3])!=t:return
    changes=_credit(a[1],r.get("authors_raw"),r["authors"],r)
    if changes is None:return
    turn=flow.carry(n,line)
    if not turn or turn["style"]!="page"or len(turn["tail"])!=1:return
    end=plain(turn["tail"][0]["text"])
    first=flow.ocr(n,key(line))
    last=flow.ocr(n+1,key(end))
    if min(len(first),len(last))<2:return
    b=_joined(a[3],turn["tail"])
    if not(q:=_enclosed(b))or not key(q[0]).startswith(t)or not title_ok(q[0]):return
    title,s=q
    if not re.fullmatch(r"[가-힣]{2,9}:\s*[가-힣 ]+(?:진흥원|연구소|연구원|위원회)\.?",s):return
    if re.match(r"^[가-힣]\s",end):title=title.replace(a[3][1:]+" ",a[3][1:],1)
    proof=dict(turn,ocr_first=first,ocr_tail=last,full_text=line+" "+end,printed_title=title,
               printed_source=s.rstrip("."),attestation="open_report_and_publisher")
    return NAMES[5],dict(changes,title=title,source=s.rstrip(".")),proof


def revisit(flow,r):
    if (not r.get("title")or not r.get("year")or not r.get("authors_raw")
       or not re.search(r"[“”「『｢" + '"' + r"]",r["raw"]) and (r.get("source")or r.get("pages"))):return
    if item:=_report(flow,r):return item
    raw=plain(r["raw"])
    if len(raw)>700 or re.search("(?i)https?://",raw):return
    title=key(r["title"])
    if not title or len(title)<2:return
    if not (not r.get("source")or title in key(r["source"]) or not r.get("pages")or
            "\ufffd"in raw or raw.count("”")>=2 or raw.count('"')>=3 or "역."in raw or "|"in raw):return
    matches=[]
    for band,text,proof in _panels(flow,r["page"],r,raw):
        if x:=_item(flow,r,band,text,proof):matches.append(x)
    if len(matches)==1:return matches[0]
