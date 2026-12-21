"""Locate a bracketed citation before the first stored slot or between two slots."""
from copy import deepcopy
import re
from printed.reference_pages import key,plain
from printed import reference_sequence as numeric
from printed import reference_strips as geom

_HEAD=re.compile(r"^\[([1-9]\d{0,2})\][.]?\s*")
_QUOTED=re.compile(r'^(.{2,600}?)[,.]\s+["“](.{4,630})["”“]\s*[,\.]?\s+(.+)$')
_DATE=r"(?:18|19|20)\d{2}"
_PAGE=r"\d{1,7}(?:[-–]\d{1,7})?"
_MONTH=r"(?:[A-Z][a-z]{2,8}\.?\s+)?"
_END=re.compile(r"(?i)(.+?)(?:,\s*|\s+)(?:vol[.]?\s*(\d{1,3})[,\s]+)?(?:(No|Vol)\.\s*(\d+[a-z]?)[,\s]+)?"
                 r"(?:pp?\.\s*|article\s*)("+_PAGE+r"(?:,\s*\d{1,3})?)[,.]\s*"+_MONTH+"("+_DATE+r")\.?$")
_BEFORE=re.compile(r"(.+?)[,.]\s*"+_MONTH+"("+_DATE+r"),\s*pp\.\s*("+_PAGE+r")\.?$")
_GIVEN=re.compile(r"(?:(?:[A-ZÀ-Þ][.]\s*)+(?:[a-z]{2,4} )?(?:[A-Z][a-z]{2,6} )?[A-ZÀ-Þ][^\W\d_]+(?:[- ][^\W\d_]+){0,2}|"
                  r"[A-ZÀ-Þ][^\W\d_]+(?: [A-Z][.])? [A-ZÀ-Þ][^\W\d_]+)")
_CONFERENCE=re.compile(r"(?i)\b(?:proc\.|papers|conference|conf\.|symp\.|symposium|proceedings)\b")
_CREDIT=re.compile(r"(?:[A-Z]\.\s*){1,4}(?:[A-Z][a-z]+\s+)?[A-Z][A-Za-z'-]{1,24}$")
_DENY=re.compile(r"(?i)received the|received his|received a |professor|received:\s*|accepted:\s*|@|\bdoi:|[{}]|\[\s*\d+\s*\]")
def pages(f,rows):
    a=[r for r in rows if r.get("style")=="bracketed"and r.get("page")and 0<r["page"]<=f.count and
       _HEAD.match(plain(r.get("raw")))and not (r.get("printed_structure")or{}).get("appended")]
    if len(a)<2:return ()
    lo=min(q["page"]for q in a);hi=max(q["page"]for q in a)
    return tuple(range(max(1,lo-1),min(hi+1,f.count)+1))


def _final(f,n,c,i,first,later):
    # If the last citation runs onto the next leaf, the continuation must
    # also be present as a stored end fragment or end before a profile.
    if not later or n==f.count or len(geom.sheet(f,n)["columns"])!=c+1:return
    if i+len(first)!=len(geom.sheet(f,n)["columns"][c]):return
    end=geom.sheet(f,n+1)["columns"][0]
    if len(end)<3 or end[0]["box"][1]>.22*geom.sheet(f,n+1)["height"]:return
    s=first[0]["size"];tail=[]
    for t in end[:5]:
        if (abs(t["size"]-s)>1.45 or _HEAD.match(t['text'])or _DENY.search(t["text"]) or
                (tail and (abs(t["box"][0]-end[0]["box"][0])>s or t["baseline"]-tail[-1]["baseline"]>2.53*s))):break
        tail.append(t)
        if re.search(r"\b"+_DATE+r"\.$",t["text"]):return tail


def _vote(f,n,rows):
    if not rows:return
    token=key("".join(z["text"]for z in rows))
    if len(token)<11 or (len(token)<13 and not re.search(r"(?:18|19|20)\d\d\.$",rows[-1]["text"])):return
    vote=f.ocr(n,token)
    if len(vote)<2 or (len(token)<13 and len(vote)<3):return
    view=geom.sheet(f,n)
    col=rows[0]["col"]
    if sum(key("".join(u["text"]for u in part)).count(token)for part in view["columns"])!=1:return
    return vote


def _packet(f,head,prev,nxt):
    num,n,c,i=head
    first,tail=geom.strips(f,head,nxt)
    if not first or len(first)+len(tail)>14:return
    m=nxt[1] if tail else n
    if not tail and not nxt:
        part=_final(f,n,c,i,first,prev)
        if part:tail=part;m=n+1
    if not (v:=_vote(f,n,first)):return
    if tail and not (w:=_vote(f,m,tail)):return
    text,folded=numeric._fold(f,n,m,first,tail)
    if re.search(r"\b(?:received the|received a)\b|@|[{}]|\[\d+\]",_HEAD.sub("",text),re.I):return
    # A physical hyphen can split a compound across rows.
    text=re.sub(r"(?<=[A-Za-z0-9])-\s+(?=[A-Za-z0-9])","-",text)
    text=re.sub(r"\s+([,.])",r"\1",text)
    body=_HEAD.sub("",text)
    if len(body)>850 or len(key(body))<19 and not (
        not tail and len(v)>=3 and re.fullmatch(r"www\.[A-Za-z][\w-]{3,36}\.[a-z]{2,4}",body)):return
    p=dict(page=n,mode="square_sequence",heading=str(num),column=c,full_text=text,
           physical_text=plain(" ".join(t["text"]for t in first+tail)),gutter=geom.sheet(f,n)["gutter"],
           adjacent_ordinals=[v for v in (prev,head,nxt) if v])
    if folded:p["line_folds"]=folded
    if tail:
        p.update(first_page=n,last_page=m,first_column=c,last_column=tail[0]["col"],first=first,tail=tail,
                 style="column" if m==n else "page",ocr_first=v,ocr_tail=w,gutter_last=geom.sheet(f,m)["gutter"])
        if nxt:p["next_entry"]=geom.sheet(f,m)["columns"][nxt[2]][nxt[3]]
        else:p["final_tail"]=True
    else:p.update(rows=first,ocr=v)
    if "(주)" in body:
        variants={}
        for ch,parts in f.words(n).items():
            for uid,t in parts:
                match=re.search(r"\["+str(num)+r"\]\s*([^,]{5,88}),\s*(\(주\)\s*[가-힣 ]{2,20})[.]",t)
                if match and key(match[1]+match[2])==key(body):
                    variants[ch]=(match[1],match[2])
        if len(variants)>=2:
            p["manual_variants"]=variants
            common=max(variants.values(),key=list(variants.values()).count)
            if list(variants.values()).count(common)>=2:p["manual_reading"]=list(common)
    if " - "in body or " -"in body:
        for t in re.finditer(r"(\w+)\s+([A-Za-z]{1,5})\s+(-[A-Z][a-z]+)",body):
            seen={}
            for u in f.read_units(n)if f.read_units else ():
                for r in u.get("readings",()):
                    z=r.get("text")or""
                    if key(t[0])not in key(z):continue
                    mark=re.search(r"<sub>"+t[2]+r"</sub>|_\{"+t[2]+r"\}",z)
                    if mark:seen[r["ch"]]=[u["uid"],mark[0]]
            glyph=[s for s in f.style(n)if s[0]==t[2] and s[3][3]-s[3][1]<.8*first[0]["size"] and
                      any(row["box"][0]<=s[3][0]<=row["box"][2]and row["box"][1]<s[3][1]<row["box"][3]for row in first)]
            if len(seen)>=2 and len(glyph)==1:
                p["subscript"]=dict(glyph=glyph[0],ocr=seen,before=t[0])
                body=body.replace(t[0],t[1]+t[2]+t[3])
    return body,p


def _names(a,cert):
    etal=bool(re.search(r"\s+et\.? al[.]?$",a))
    by=re.sub(r",?\s+et\.? al[.]?$","",a)
    parts=re.split(r",? (?:and|&) |[,;] ",by)
    if all(_GIVEN.fullmatch(q)for q in parts):return parts,etal
    if len(parts)>3 and sum(bool(_GIVEN.fullmatch(q))for q in parts)>=len(parts)-1:
        if min(map(len,parts))<3 or not all(_GIVEN.fullmatch(q)or re.fullmatch(r"[A-Z][.](?:[a-z]{2,3} ){1,3}[A-Z][a-z]+",q)for q in parts):return
        return parts,etal
    surname=r"(?:[A-Z][a-z]{1,22}, [A-Z][.])"
    if re.fullmatch(surname+r"(?:, "+surname+r")*(?: and "+surname+r")?",a):
        return [w.replace(", "," ").rstrip(".")for w in re.findall(surname,a)],etal
    if (re.fullmatch(surname+r", [A-Z][a-z]+ [A-Z]\. [A-Z]\. [A-Z][a-z]+ and [A-Z]\. [A-Z][a-zA-Z]+",a)):
        name,rest=a.split("., ",1)
        return [name.replace(", "," ")]+rest.split(" and "),etal
    if re.fullmatch(r"(?:[A-Z][A-Za-z]+(?: (?:[A-Z][a-z]+|of|and|for)){1,5}(?:\(Eds\))?|[A-Z]{3,8}\.?)",a):
        cert["group_byline"]=True
        return [a],False


def _imprint(z,cert):
    if (m:=re.search(r"\s*\(in (Korean?)\)\s*\.?$",z,re.I)):
        cert["separate_note"]=m[0].strip();z=z[:m.start()].rstrip()
    if not z or _DENY.search(z):return
    if m:=re.fullmatch(r"Vol[.](\d{1,3}), No[.](\d+), pp[.]("+_PAGE+r"), ("+_DATE+r")\.",z):
        cert["missing_source"]=True
        return dict(volume=m[1],issue=m[2],pages=m[3],year=m[4])
    if m:=re.fullmatch("("+_DATE+r")\.",z):
        cert["missing_source"]=True
        return dict(year=m[1])
    if z in ("(n.d.)","Available online."):
        cert.update(separate_note=z,missing_source=True)
        return dict(source=None)
    if m:=_END.fullmatch(z):
        s=m[1].rstrip(",")
        if len(key(s))<4 or re.search(r"(?i)\b(?:vol|no|pp)\.\s*\d",s):return
        x=dict(source=s,year=m[6],pages=m[5])
        if m[2]:x["volume"]=m[2]
        if m[3]:
            if not m[2]:return
            if m[3].lower()=="vol":cert["repeat_volume"]=m[4]
            else:x["issue"]=m[4]
        return x
    if m:=_BEFORE.fullmatch(z):
        if len(key(m[1]))>=6:return dict(source=m[1].strip(),year=m[2],pages=m[3])
    if m:=re.fullmatch(r"(.+?), (\d{1,3})\((\d+)\), ("+_PAGE+r"), ("+_DATE+r")\.?",z):
        return dict(source=m[1],volume=m[2],issue=m[3],pages=m[4],year=m[5])
    if m:=re.fullmatch(r"In (.+?) \(Eds\.\), (.+), ([A-Z][a-z]+, [A-Z]{2}: .+?)[.] ("+_DATE+r")\.",z):
        return dict(editor=m[1],container_title=m[2],source=m[2],publisher=m[3],year=m[4])
    if m:=re.fullmatch(r"(.+?), (https?://.+?)(?:, ("+_DATE+r"))?\.",z):
        if " "in m[2] and not re.search(r"&[a-z]{1,4} [a-z]=",m[2]):return
        cert["access_locator"]=m[2].replace(" ","")
        return dict(source=m[1],year=m[3])
    if m:=re.fullmatch(r"([^,]+), ([A-Z][a-z]+ \d{1,2}, ("+_DATE+r"))[.] (https?://.+?), [A-Z][a-z]+ \d{1,2}, \3[.]",z):
        cert["access_locator"]=m[4].replace(" ","")
        return dict(source=m[1],year=m[3])
    if m:=re.fullmatch(r"(Press Release) on [A-Z][a-z]+ \d\d?, ("+_DATE+r")\.",z):
        return dict(source=m[1],year=m[2])
    if m:=re.fullmatch(r"(.{4,108})[,.] ("+_DATE+r")\.",z):
        if re.search(r"(?i)\b(?:vol|pp?|no|doi)\.\s*\d|https?:|[“”\"]",m[1]):return
        x=dict(source=m[1],year=m[2])
        if re.fullmatch(r"[A-Z][A-Za-z. ]+: [A-Z].{1,60}",m[1]):x["publisher"]=m[1]
        return x
    if m:=re.fullmatch(r"(.+?), (ISBN [0-9-]{10,22})",z):
        cert["access_locator"]=m[2];return dict(source=m[1],publisher=m[1])
    if m:=re.fullmatch(r"(.{5,42} Patent), ([A-Z]{2}\d{6,10}[A-Z]?)\.",z):
        cert["access_locator"]=m[2];return dict(source=m[1])
    if m:=re.fullmatch(r"accepted to (.+?)\.",z):
        cert["separate_note"]="accepted to";return dict(source=m[1])


def _publication(body,cert):
    if m:=re.fullmatch(r"((?:The |A )\d+(?:rd|th|nd|st) .{18,150}?), ((?:Ministry|Agency|Department) of .+), ("+_DATE+r")\.",body):
        return dict(title=m[1],source=m[2],year=m[3])
    if m:=re.fullmatch(r"([가-힣 ]{4,22} [A-Za-z]+ [0-9]+ [가-힣 ]+), (\(주\) [가-힣 ]+)\.",body):
        if cert.get("manual_reading"):
            title,publisher=cert["manual_reading"]
            return dict(title=title,source=publisher,publisher=publisher)
    if m:=re.fullmatch(r"([^,]{3,50}), (.{10,120}?) \[Online\]\. Available: (https?://\S+)",body):
        cert["access_locator"]=m[3]
        return dict(authors_raw=m[1],authors=[m[1]],title=m[2],source=m[3])
    if m:=re.fullmatch(r"((?:[A-Z][A-Za-z]+ ?)(?: (?:of|and|[A-Z][A-Za-z]+)){0,7})(?: \[Internet\])? (https?://\S+)(?: (\(visited [A-Z][a-z]+\.? \d{4}\)\.))?",body):
        if not m[3] and "[Internet]"not in body:return
        cert.update(missing_title=True,access_locator=m[2])
        if m[3]:cert["separate_note"]=m[3]
        return dict(source=m[1])
    if re.fullmatch(r"www\.[A-Za-z][\w-]{3,36}\.[a-z]{2,4}",body)and len(cert.get("ocr",{}))>=3:
        cert.update(missing_title=True,access_locator=body)
        return dict(source=body)
    if m:=re.fullmatch(r'([^,”]{4,85}), “(.{20,135}\. \1, ".*? Notice no\. (\d{4}-\d+) Supplementary vol\. (\d+), \1)”, (.{4,80}), (\d{4})\.',body):
        if cert.get("style")=="page" and min(len(cert['ocr_first']),len(cert['ocr_tail']))>=3 and m[3].startswith(m[6]):
            cert.update(inner_quote=True,notice_no=m[3])
            return dict(authors_raw=m[1],authors=[m[1]],title=m[2],volume=m[4],source=m[5],year=m[6])
    if m:=_QUOTED.fullmatch(body):
        who,title,tail=m.groups()
        title=title.strip().rstrip(",").strip()
        if (not title or len(key(title))<5 or _DENY.search(title) or '"'in title or
                "“"in title or "”"in title or title.lower().endswith((" of"," the"," and"," for"))):return
        names=_names(who,cert)
        if not names and tail in ("(n.d.)","Available online.")and re.fullmatch(r"[A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+)?",who):
            cert["group_byline"]=True;names=([who],False)
        if not names and re.fullmatch(r"(?:[A-Z][a-z]+\s+){1,5}& [A-Z][a-z]+ (?:Center|Centre|Institute|Department|Foundation)[.]",tail):
            parts=who.split(", ")
            odd=[p for p in parts if " and "in p or not _GIVEN.fullmatch(p)]
            if len(parts)>=6 and len(odd)==1 and re.fullmatch(r"(?:[A-Z]\. ){1,4}and [A-Z][a-z]+",odd[0])and len(cert.get("ocr",{}))>=3:
                cert["unverified_byline"]=odd
                return dict(title=title,source=tail[:-1],authors_raw=who,authors=parts)
        if not names:return
        x=_imprint(tail,cert)
        if not x:return
        x.update(title=title,authors_raw=who,authors=names[0])
        if names[1]:x["et_al"]=True
        return x
    if m:=re.fullmatch(r"(.{2,40}), (.{20,225})[.] (Journal of .+)",body):
        if (names:=_names(m[1],cert))and (x:=_imprint(m[3],cert))and x.get("volume") and x.get("pages"):
            return dict(x,authors_raw=m[1],authors=names[0],title=m[2])
    if m:=re.fullmatch(r"(.{4,80}), (.{10,108}), ([^,]{4,64}), p\. (\d+), ("+_DATE+r")\.",body):
        if (names:=_names(m[1],cert)):
            return dict(authors=names[0],authors_raw=m[1],title=m[2],source=m[3],publisher=m[3],pages=m[4],year=m[5])
    if m:=re.fullmatch(r"([A-Z]\.[A-Z][a-z]+), (.{8,135}?)\.?,[”]?\s+([A-Z][a-z]+ [A-Z][a-z]+(?:, [A-Z]{2})?: .+?)[.,] ("+_DATE+r")\.",body):
        return dict(authors=[m[1]],authors_raw=m[1],title=m[2],source=m[3],publisher=m[3],year=m[4])
    if m:=re.fullmatch(r"([A-Z]{2,7})\. (.{19,203})\. ([A-Z]{3,12}(?: [A-Z]{2,14}){2,12})\. ("+_DATE+r")\.",body):
        return dict(authors=[m[1]],authors_raw=m[1],title=m[2],source=m[3],year=m[4])
    if m:=re.fullmatch(r"([가-힣 ,&]+)\. \(("+_DATE+r")\)\. (.+?)\. (.{4,42}), (\d+)\((\d+)\), ("+_PAGE+r")\. https?://doi\.org/(10\.\S+)",body):
        raw=re.sub(r"(?<=[가-힣]) (?=[가-힣])","",m[1])
        people=re.split(r", (?:& )?",raw)
        if not all(re.fullmatch(r"[가-힣]{2,4}",v)for v in people):return
        return dict(authors=people,authors_raw=raw,year=m[2],title=m[3],source=m[4],volume=m[5],issue=m[6],pages=m[7],doi=m[8])


NAMES=("bracket_tail_byline","bracket_tail_title","bracket_tail_imprint","bracket_tail_across_leaf",
       "bracket_tail_before_profile","bracket_tail_subscript","bracket_contaminated_profile",
       "bracket_missing_early_run","bracket_missing_early_serial","bracket_listing_only_source",
       "bracket_missing_across_gutter","bracket_missing_across_leaf","bracket_missing_uncited_issue",
       "bracket_missing_conference","bracket_missing_chapter","bracket_missing_edition",
       "bracket_missing_report","bracket_missing_website","bracket_missing_limited_imprint",
       "bracket_missing_no_imprint","bracket_missing_facing_doi","bracket_nested_notice","bracket_irregular_byline")


def _existing(rows,head):
    num,n,c,i=head
    return [j for j,r in enumerate(rows)if
        (r.get("num")==num or ((m:=_HEAD.match(plain(r.get("raw"))))and int(m[1])==num)
         or (r.get("printed_structure")or{}).get("printed_number")==str(num))]


def _origin(f,heads,rows):
    proof={}
    for h in heads:
        u,n,c,i=h
        start=geom.sheet(f,n)["columns"][c][i]["text"]
        token=key(start)[:16]
        if len(token)<10:continue
        for j in _existing(rows,h):
            r=rows[j]
            if r.get("style")!="bracketed"or r.get("page")!=n or (r.get("printed_structure")or{}).get("appended"):continue
            if key(r.get("raw")).startswith(token):
                proof[h]=dict(ordinal=u,page=n,column=c,record=j+1,anchor=token)
                break
    return numeric._neighbors(heads,proof) if len(proof)>=2 else {}


def _fields(body,cert):
    x=_publication(body,cert)
    if x and cert.get("missing_title") and x.get("source")and cert.get("access_locator"):
        return x
    if (not x or not x.get("title") or len(key(x["title"]))<5 or
        not (x.get("source") or cert.get("missing_source")) or
        len(x.get("authors",[]))>64 or key(x["title"])not in key(body) or
        key(x.get("source"))not in key(body)):return
    if any(key(z)not in key(body) for z in x.get("authors")or()):return
    return {k:v for k,v in x.items()if v}


def _tail_slot(rows,cert):
    if not cert.get("tail"):return []
    t=key(" ".join(w["text"]for w in cert["tail"]))
    exact=[];extra=[]
    for j,r in enumerate(rows):
        if (r.get("page")!=cert["last_page"] or r.get("num")is not None or r.get("style")!="bracketed"or len(t)<14):continue
        text=key(r["raw"])
        if text==t:exact.append(j)
        elif (cert.get("final_tail") and len(t)>40 and text.startswith(t) and
              text[len(t):].count("receivedthe")>=1 and key(r.get("source"))in text[len(t):] and
              key(r.get("title"))in text[len(t):] and r.get("title")and r.get("source")and
              key(r.get("year"))in text[len(t):]):extra.append(j)
    if not exact and extra:
        cert["profile_suffix"]=rows[extra[0]]["raw"];return extra
    if extra:cert["same_ending_records"]=[i+1 for i in extra]
    return exact


def _restore(r,fields,cert):
    if (r.get("printed_structure")or r.get("manual")or r.get("source_review")
          or r.get("et_al")and not fields.get("et_al")
          or (r.get("confidence")or{}).get("source")!="layoutx_region"
          or any(r.get(k)and key(r[k])!=key(fields.get(k))and not (k=="year" and cert.get("profile_suffix")) for k in
                 ("year","pages","volume","issue","editor","container_title","doi","publisher"))):return
    cert.update(evidence_page=cert["page"],relocated=cert["page"]!=r["page"],
                printed_number=cert["heading"],missing_head=True)
    # An existing reading with exactly the same letters is retained verbatim.
    for k in ("source","title","authors_raw"):
        if r.get(k)and key(r[k])==key(fields.get(k)):fields[k]=r[k]
    if cert.get("inner_quote"):return 21
    if cert.get("profile_suffix"):return 6
    if cert.get("subscript"):return 5
    if cert.get("final_tail"):return 4
    if key(r.get("title"))==key(fields["title"]):return 0
    if not r.get("title"):return 2
    if cert["style"]=="page":return 3
    return 1


def _rule(rows,u,x,p):
    if p.get("missing_title"):return 9
    if p.get("unverified_byline"):return 22
    if x.get("doi"):return 20
    if p.get("missing_source"):return 19
    if p.get("access_locator")and "://"in p["access_locator"]:return 17
    if x.get("editor"):return 14
    if x.get("publisher"):return 15
    if not x.get("year"):return 18
    if p.get("repeat_volume"):return 12
    if _CONFERENCE.search(x.get("source")or""):return 13
    if p.get("tail"):return 10 if p["style"]=="column"else 11
    if not x.get("pages")and p.get("group_byline"):return 16
    if all((r.get("num")or u+1)>u for r in rows):return 8 if x.get("volume")else 7
    return 8 if x.get("pages") else 7


def route(f,rows):
    pgs=pages(f,rows)
    if not pgs:return {},[]
    heads=geom.labels(f,pgs)
    if len(heads)<3:return {},[]
    ok=_origin(f,heads,rows)
    marked=set();out=[];changes={}
    for j,h in enumerate(heads):
        u,n,c,i=h
        if h not in ok or u in marked or _existing(rows,h)or sum(t[0]==u for t in ok)!=1:continue
        prev=heads[j-1]if j else None
        nxt=heads[j+1]if j+1<len(heads)else None
        if not ((prev and prev[0]==u-1)or (nxt and nxt[0]==u+1)):continue
        if not (result:=_packet(f,h,prev,nxt)):continue
        body,p=result
        p["connected_to"]=ok[h]
        if not (x:=_fields(body,p)):continue
        if p.get("missing_title")and len(key(body))<19 and not (prev and prev[0]==u-1):continue
        where=numeric._provenance(f,n,p)
        if not where:continue
        uid,box=where
        p["start_uid"]=uid;p["start_box"]=box
        slots=_tail_slot(rows,p)
        if slots:
            if len(slots)!=1:continue
            k=slots[0]
            if (rule:=_restore(rows[k],x,p))is not None:
                changes[k]=(NAMES[rule],x,p)
                marked.add(u)
            continue
        if p.get("final_tail"):continue
        text=key(body)
        if any(key(r.get("raw"))==text or x.get("title") and key(r.get("title"))==key(x["title"])and
               (r.get("year")==x.get("year")or r.get("page")==n)and r.get("num")is None
               for r in rows):continue
        rule=_rule(rows,u,x,p)
        record=dict(num=u,style="bracketed",raw=p["full_text"],page=n,box=list(box),uid=uid,
               authors=[],authors_raw=None,et_al=False,lang="ko"if re.search("[가-힣]",body)else"en",
               grammar="quoted"if _QUOTED.match(body)else"noquote",layout=None,
               title=None,year=None,source=None,volume=None,issue=None,pages=None,doi=None,publisher=None,
               container_title=None,editor=None,notice_no=None,confidence=dict(level="mid",source="printed_bracket_run"))
        record.update(x)
        out.append((NAMES[rule],record,p));marked.add(u)
    return changes,out

