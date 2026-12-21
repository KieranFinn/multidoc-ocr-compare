"""Check the spelling across actual physical folds. Never alter a letter or a printed hyphen."""
import re
from printed.reference_pages import key,plain

_AVOID=set("a an the to on in of for or and are have has do by ii iii iv if all as is at can were be so new you with from your his one its our they this their use between studies over after before we".split())
_BEG=re.compile(r"^([a-z]{1,16})\b")
_END=re.compile(r"\b([A-Za-z]{1,21})$")


def _spelling(f):
    if f.word_index is None:
        table={}
        for n,p in f.spelling().items():
            for m in re.finditer(r"\b[A-Za-z]{1,37}\b",p):
                t=m[0].lower()
                if t not in table:table[t]=[0,[]]
                table[t][0]+=1
                if len(table[t][1])<3:table[t][1].append((n,p[max(0,m.start()-12):m.end()+12]))
        f.word_index=table
    return f.word_index


def _attest(f,n,m,a,b,before,after):
    # The word has to occur in context in an OCR channel. A match elsewhere
    # alone can merge perfectly good pairs such as "health care".
    word=a+b
    pattern=re.compile(r"\b"+word+r"\b",re.I)
    sources={}
    for p in {n,m}:
        for name,units in f.words(p).items():
            for uid,unit in units:
                for v in pattern.finditer(unit):
                    if (before and key(unit[:v.start()]).endswith(before) or
                            after and key(unit[v.end():]).startswith(after)):
                        sources[name]=dict(page=p,unit=uid,context=unit[max(0,v.start()-18):v.end()+18])
                        break
    return sources


def joins(f,proof,body):
    if not body or not re.search(r"[A-Za-z] [a-z]",body):return body,[]
    n=proof.get("page")or proof.get("first_page")
    u=proof.get("rows",[])or proof.get("first",[])
    v=proof.get("tail",[])
    band=[(x,n)for x in u]+[(x,proof.get("last_page",n))for x in v]
    out=[]
    for (x,p),(y,q) in zip(band,band[1:]):
        i=plain(x["text"]);j=plain(y["text"])
        left=_END.search(i);right=_BEG.match(j)
        if not left or not right:continue
        a,b=left[1],right[1]
        w=a+b;h=a+" "+b
        if (len(w)<5 or a.lower()in _AVOID or b in _AVOID or
                not 1<=min(len(a),len(b))<=6 or
                (len(a)==1 and a.isupper()) or a.isupper() and len(a)>1 or
                len(re.findall(r"\b"+h+r"\b",body))!=1):continue
        table=_spelling(f)
        at=table.get(w.lower(),[0,[]])
        c1=table.get(a.lower(),[0,[]])[0];c2=table.get(b,[0,[]])[0]
        if c1>1 and c2>1:continue
        if re.search(r"\b"+h+r"\b",i+" "+j) is None:continue
        lead=key(i[:left.start()])[-8:];trail=key(j[right.end():])[:8]
        votes=_attest(f,p,q,a,b,lead,trail)
        if (len(votes)<2 and not (len(votes)==1 and c1<=1 and c2<=1 and a.istitle() and len(b)>3 and j.startswith(b+":")) and not (at[0]>0 and (votes or at[0]>=2 and max(len(a),len(b))>=5 and
                len(w)>=7 and c1<=1 and c2<=1))):continue
        if len(w)==5 and not (at[0]and votes):continue
        if not at[0] and min(len(a),len(b))>4:continue
        if any(re.search(r"\b"+h+r"\b",page,re.I)for page in f.spelling().values()):continue
        result=re.sub(r"\b"+h+r"\b",w,body)
        if key(result)!=key(body)or result==body:continue
        out.append(dict(fragment=h,term=w,page=p,next_page=q,pdf=at[1],units=votes))
        body=result
    return body,out

NAMES=("joined_on_verified_turn","joined_wrapped_serial","word_before_doi",
       "name_before_quoted_doi","web_heading_at_wrap","broken_chapter_and_imprint",
       "city_name_across_lines","press_after_broken_title","word_before_locator",
       "word_in_book_heading","word_before_serial_number","letters_between_imprint_and_issue")


def _body_prefix(r,t):
    from printed.complete_references import _AUTHOR_YEAR
    m=_AUTHOR_YEAR.fullmatch(t)
    if not m or key(r["authors_raw"])!=key(m["names"]):return
    return m["year"],m["body"]


def _marked(r,item,y,dt,evidence):
    from printed.complete_references import _enclosed
    p=_enclosed(item)
    if not p or key(p[0])!=key(r["title"]):return
    t,rest=p
    m=re.fullmatch(r"(.+?)\s+(\d{1,3})\s*\((\d{1,3})\)(?:,\s*(\d{1,5}[-–]\d{1,5}))?;\s*"
                   r"<?\s*(?:https?://doi\.org/|DOI:\s*)(10\.\d{4,9}/[a-zA-Z0-9._/\- ]+)>?"
                   r"(?:\s*(\((?:최종)?검색일[: ]+[./\d ]+\)))?[.]?",rest,re.I)
    if m and key(m[5])==key(r.get("doi")):
        s=m[1]
        if len(key(s))<5 or len(s)>105 or re.search(r"\d+\(|\w+[.]\s",s)or not key(r.get("source")).startswith(key(s)):return
        fields=dict(title=t,source=s,volume=m[2],issue=m[3])
        if m[4]:fields['pages']=m[4]
        if m[6]:evidence["separate_note"]=m[6]
        if y!=str(r.get("year")):
            # A date inside a DOI suffix must not supersede the byline date.
            if (not re.search(r"[./]"+re.escape(str(r["year"]))+r"[./]",m[5])or y in t or not m[4]
                    or not all(x['pdf'] for x in dt)):return
            fields["year"]=y
            idx=3
        else:idx=2
        fields["doi"]=m[5].replace(" ","")
        return idx,fields
    if (y==str(r["year"]) and key(rest)==key(r.get("source")) and
          re.match(r"(?:Retrieved from )?https?://",rest)and "검색"in rest):
        from printed.reference_locator import _locator
        prefix="Retrieved from "if rest.startswith("Retrieved from ") else ""
        if loc:=_locator(rest[len(prefix):]):
            address,note=loc
            if not note:return
            s=prefix+address+" "+re.sub(r"(?<=\d) (?=\d[/.)])","",note)
            if key(s)!=key(r["source"]):return
            evidence["access_locator"]=address
            return 4,dict(title=t,source=s)


def _chapters(r,item):
    from printed.complete_references import _special
    if (m:=re.fullmatch(r"(.+)\.\s+(https?://\S+)[.]?",item)):
        chapter=_special(m[1])
        if chapter and chapter[0]=="carry_chapter":
            fields=chapter[1]
            if fields.get("pages") and key(fields["pages"])==key(r.get("pages"))and key(r["title"]).startswith(key(fields["title"]+" In")):
                return 5,fields
    if (m:=re.fullmatch(r"(.{6,250}?)\.\s+([A-Z][\w -]{1,25}(?:,\s*[A-Z][\w .-]{1,24})?):\s*([^:]{3,75}?)\.",item)):
        if re.search(r"[.]\s|[;{}]",m[1]) or re.search(r"(?i)\b(?:vol|no)[.]",m[3]):return
        if r.get("source")and not key(item).endswith(key(r["source"])):return
        idx=6 if ","in m[2]else 7
        return idx,dict(title=m[1].strip(),source=m[2]+": "+m[3],publisher=m[3])
    m=re.fullmatch(r"(.{10,150}?)\.\s+((?:In|Ins)\s+[A-Z][A-Za-z ]{2,56}),\s*(\d+[-–]\d+)\.",item)
    if m and key(m[3])==key(r.get('pages'))and key(r["title"])==key(m[1]+m[2]):
        return 9,dict(title=m[1],source=m[2])
    m=re.fullmatch(r"(.+?)\.\s+([A-Z][A-Za-z ]{3,65}),\s*(\d{1,3})\((\d+)\)(?:,\s*(\d{1,5}-\s*\d{1,5})[.])?\s*(https?://doi[.]org/\S+)",item)
    if m and key(r["title"])==key(m[1]+m[2]) and key(r["source"]).startswith(m[3]+m[4]):
        if key(r.get("doi"))!=key(m[6].split("doi.org/")[1]):return
        fields=dict(title=m[1],source=m[2],volume=m[3],issue=m[4])
        if m[5]and key(r.get("pages"))==key(m[5]):
            return 10,fields
        if not m[5]:return 8,fields


def _fresh(flow,r):
    from printed.complete_references import _joined,_print_ok,title_ok,_balanced
    if not r.get("year") or not r.get("title")or not r.get("authors_raw"):return
    t=plain(r["title"])
    if (not re.search(r"\b[A-Za-z]+ [a-z]+\b",t) or r["style"]!="authoryear"or len(t)>410 or
           re.search(r"(?i)https?|www[.]|[+=#]\S+|\ufffd",t)):return
    n=r["page"]
    p=flow.witness(n,r["raw"])or flow.across(n,r["raw"])
    if not p or not _print_ok(flow,p):return
    if p.get("left")or p.get("right"):return
    band=p.get("rows")or p.get("first",[])+p.get("tail",[])
    if len(band)<2:return
    _,main=joins(flow,p,t)
    if not main:return
    text=_joined(band[0]["text"],band[1:])
    if key(text)!=key(r["raw"]):return
    printed,details=joins(flow,p,text)
    if not details:return
    a=_body_prefix(r,printed)
    if not a:return
    y,h=a
    v=_marked(r,h,y,main,p)
    if not v and str(r["year"])==y:v=_chapters(r,h)
    if not v:return
    code,fields=v
    title=fields["title"]
    if not title_ok(title)or not _balanced(title):return
    if code==5:
        if key(title+" In "+fields["editor"]+" Eds "+fields["source"])not in key(h) and key(title+" In "+fields["editor"]+" Ed "+fields["source"])not in key(h):return
    elif key(title+fields["source"])not in key(h):return
    if not key(title)in key(t)or not all(key(w["term"])in key(title+fields["source"]+fields.get("publisher","")) for w in main):return
    for k in ("volume","issue","pages"):
        if fields.get(k)and r.get(k)and key(r[k]).lstrip("0")!=key(fields[k]).lstrip("0"):return
    p.update(full_text=printed,folded_words=details,mode="joined_at_wrap",
             printed_title=title,printed_source=fields["source"],attestation="word_boundary_inside_entry")
    return NAMES[code],fields,p


def _imprint(flow,r):
    from printed.complete_references import _joined,_imprint as serial,_body,_boundary
    from printed.reference_register import _scope
    if (not r.get("pages")or r.get("volume") or not r.get("title") or
            not re.search(r"\b[a-z] [a-z]{4,}|[a-z]{5,} [a-z]\b",plain(r["title"]))):return
    if not r.get("source")or key(r["source"])!=key(r["pages"]):return
    if s:=_scope(flow,r["page"],key(r["raw"])):
        band,k,proof=s
    else:
        from printed.reference_register import _linegroup
        n=r["page"]
        rows=list(flow.serial_panels(n,r["raw"],r["pages"]))
        if len(rows)!=1 or rows[0][1]or not _linegroup(rows[0][0]):return
        band=rows[0][0]
        k=key("".join(t["text"]for t in band))
        proof=flow.witness(n,k)
        if not proof or proof.get("mode")!="rows"or proof.get("left")or proof.get("right"):return
    if len(proof["ocr"])<2 or len(band)<3:return
    text,dt=joins(flow,proof,_joined(band[0]["text"],band[1:]))
    if len(dt)<2:return
    b=_body(r,text)
    if not b or not (m:=serial(b))or not(t:=_boundary(m[0])):return
    h,src,why=t
    if (not key(r["title"]).startswith(key(h))or not m[1].get("volume")or not m[1].get("issue")
        or key(m[1].get("pages"))!=key(r["pages"]) or
        not (key(r["title"])==key(h)+key(src)[:-1]+m[1]["issue"])):return
    proof.update(full_text=text,folded_words=dt,printed_title=h,printed_source=src,
                 attestation="two_folds_and_printed_volume")
    return NAMES[11],dict(title=h,source=src,**m[1]),proof


def choose(flow,row,base,fields,evidence):
    if not base:
        return _fresh(flow,row)or _imprint(flow,row)
    if (not fields.get("title")or not fields.get("source")or not fields.get("volume") or
            not fields.get("pages",row.get("pages"))or "http" in fields["title"].lower()or
            (not evidence.get("ocr")and not (evidence.get("ocr_first")and evidence.get("ocr_tail")))):return
    t,tw=joins(flow,evidence,fields["title"])
    if not tw:return
    s,sw=joins(flow,evidence,fields["source"])
    if key(t)!=key(fields["title"])or key(s)!=key(fields["source"]):return
    p=dict(evidence,base_rule=base,folded_words=tw+sw,printed_title=t,printed_source=s)
    patch=dict(fields,title=t,source=s)
    if "container_title" in patch and key(patch["container_title"])==key(s):patch["container_title"]=s
    return NAMES[0 if "first_page" in p else 1],patch,p

