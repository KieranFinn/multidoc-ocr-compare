"""Read consecutive reference numbers from independent page and column geometry.

Every unit is bounded by physical indentation, an explicit issue/locator or a
closed bibliographic production, and an independently witnessed sequence.
An omitted entry can be appended. Existing slots never move.
"""
from copy import deepcopy
import hashlib
import re
from printed import reference_numbered_bands as bands
from printed.reference_pages import key,plain

_HEAD=bands._HEAD
_KEY=re.compile(r"^(?:0+)?([1-9]\d{0,2})\.\s+(?=[^\W\d_])")
_STOP=re.compile(r"(?i)^(?:references?|bibliography|author contributions?|funding sources?|acknowledg[e]?ments?|conflicts? of interest|copyright|received|accepted)\b|[가-힣]{3,}|[|@]")
_CH=re.compile(r"[.]\s+In:\s+",re.I)
_YEAR=re.compile(r"\b(?:18|19|20)\d{2}\s*;\s*\d")
def _index(r):
    m=_KEY.match(re.sub(r"^0 (?=[1-9]\.)","",plain(r['text'])))
    if m:return int(m[1])

def _heads(f,pages):
    heads=[]
    for n in pages:
        p=f.at(n)
        for c,col in enumerate(p["columns"]):
            for i,t in enumerate(col):
                if (num:=_index(t)) and 5.8<t["size"]<13 and t["box"][1]<.92*p["height"]:
                    heads.append((num,n,c,i))
    return heads

def _near(prev,cur,sz):
    return (abs(cur["size"]-sz)<.78 and
            .63*sz<cur["baseline"]-prev["baseline"]<2.75*sz and not _STOP.search(cur["text"]))

def _front(col,i,stop):
    first=col[i];sz=first["size"];x=first["box"][0];a=[first]
    for t in col[i+1:min(i+12,stop)]:
        if not (_near(a[-1],t,sz)and .63*sz<t["box"][0]-x<4.8*sz and
                (len(a)==1 or abs(t["box"][0]-a[1]["box"][0])<.60*sz)):break
        a.append(t)
    return a

def _back(col,h,size):
    """Find continuation against the next number, excluding material before it."""
    end=col[h]
    if abs(end["size"]-size)>.76:return []
    b=[]
    for i in range(h-1,max(-1,h-12),-1):
        t=col[i]
        if (abs(t["size"]-size)>.78 or not .63*size<t["box"][0]-end["box"][0]<4.8*size or
            not _near(t,col[i+1],size) or _STOP.search(t["text"]) or
            b and abs(t["box"][0]-b[0]["box"][0])>.6*size):break
        b.append(t)
    return list(reversed(b))

def _reach(f,n,c,k,band,first):
    page=f.at(n)
    token=key(" ".join(q["text"]for q in band))
    if (len(token)<(6 if first else 5) or f.locate(n,token)!=(c,k,k+len(band)-1,0,0) or
            page["stream"].count(token)!=1):return
    proof=f.ocr(n,token.lstrip("0")if first else token)
    if proof:return proof

def _fold(f,n,m,first,tail):
    lines=first+tail
    text=plain(" ".join(t["text"]for t in lines));notes=[]
    # Hard hyphens survive unless the line junction is written continuously
    # by another channel or elsewhere in the article.
    for a,b in zip(lines,lines[1:]):
        z=re.search(r"([A-Za-z]+)-$",a["text"]);w=re.match(r"([A-Za-z]+)\b",b["text"])
        if not z or not w:continue
        x,y=z[1],w[1]
        before=x+"- "+y
        if before not in text:continue
        term=x+y
        refs={}
        if y[0].islower():
            pat=re.compile(r"\b"+re.escape(term)+r"\b",re.I)
            for page in dict.fromkeys((n,m)):
                for channel,parts in f.words(page).items():
                    for uid,u in parts:
                        if pat.search(u):refs[channel]=[page,uid];break
            if not refs:
                for page,words in f.spelling().items():
                    if pat.search(words):
                        refs["same_article"]=[page,term];break
        suffix=(a is first[-1]and tail and b is tail[0]and y in ("ing","tion","tions","ment","ments","able","ally","ity","ive")
                and len(x)>=5 and x.islower())
        after=term if len(refs)>=2 or "same_article" in refs or suffix else x+"-"+y
        notes.append(dict(from_lines=before,reading=after,support=refs))
        text=text.replace(before,after,1)
    return text,notes

def _passage(f,head,nxt):
    num,n,c,i=head
    page=f.at(n);col=page["columns"][c]
    more,m,d,h=nxt if nxt else (None,n,c,len(col))
    same=(n,c)==(m,d)
    first=_front(col,i,h if same else len(col))
    if not first:return
    text=plain(" ".join(z["text"]for z in first))
    if not _HEAD.match(text) or _STOP.search(text):return
    tail=[];size=first[0]['size']
    closed=(bands._END.search(text) or re.search(r"\[Epub\]\. https://doi\.org/10\.\S+$",text))
    if not same and not closed:
        if (more!=num+1 or not (m==n and d==c+1 or m==n+1 and d==0 and c==len(page["columns"])-1)
                or i+len(first)<len(col)-2 or any(t['box'][1]<.884*page['height']for t in col[i+len(first):])):return
        dest=f.at(m)["columns"][d]
        tail=_back(dest,h,size)
        if not tail or tail[0]["box"][1]<.077*f.at(m)["height"]:return
        if len(first)>1 and abs(tail[0]["box"][0]-dest[h]["box"][0]
                       -first[1]["box"][0]+first[0]["box"][0])>.90*size:return
    elif nxt is None and c+1<len(page["columns"]) and not closed:
        dest=page["columns"][c+1]
        if len(first)==1 and first[0]["text"].rstrip().endswith(",") and len(col)-i<=2:
            margin=first[0]["box"][0]+page["width"]/2
            for t in dest:
                if abs(t["size"]-size)>.65 or abs(t["box"][0]-margin)>4.8*size or _STOP.search(t["text"]):break
                if tail and (not _near(tail[-1],t,size)or abs(t["box"][0]-tail[0]["box"][0])>.6*size):break
                tail.append(t)
                if bands._END.search(plain(" ".join(x["text"]for x in tail))):break
            if not tail:return
            d=c+1;h=len(tail)
    if same and not tail and nxt and i+len(first)!=h and not closed:return
    left=_reach(f,n,c,i,first,True)
    if not left:return
    cert=dict(heading=_HEAD.match(text)[1],page=n,column=c,mode="ordinal_rows")
    if tail:
        right=_reach(f,m,d,h-len(tail),tail,False)
        if not right:return
        cert.update(first_page=n,last_page=m,first_column=c,last_column=d,first=first,tail=tail,
                    style="column" if n==m else "page",ocr_first=left,ocr_tail=right)
        if nxt:cert["next_entry"]=dest[h]
    else:cert.update(rows=first,ocr=left)
    text,folds=_fold(f,n,m,first,tail)
    cert.update(full_text=text,physical_text=plain(" ".join(x["text"]for x in first+tail)))
    if folds:cert.update(line_folds=folds)
    return text,cert


def _publication(f,n,body,cert):
    if fields:=bands._split(f,n,body,body,cert):return fields
    by=re.match(r"^([^.;]{3,280})\.\s+(.+)$",body)
    if not by or not (names:=bands._names(by[1])):return
    base=dict(authors_raw=by[1]+("."if by[1].endswith("et al")else""),authors=names[0])
    if names[1]:base["et_al"]=True
    chapter=re.fullmatch(r"(.{5,240})[.]\s+In:\s+(.+)",by[2])
    if chapter:
        t,q=chapter.groups()
        if v:=re.fullmatch(r"(.{6,198}?)[.]\s+([A-Z][^;]{3,120});\s*((?:19|20)\d\d)(?: [A-Z][a-z]{2} \d{1,2})?\.(?: (https://\S+))?",q):
            if v[4]:cert["access_locator"]=v[4]
            return dict(base,title=t,source=v[1],container_title=v[1],publisher=v[2],year=v[3])
        if v:=re.fullmatch(r"(.+?), editors[.] (.+?)[.] (\d+(?:th|st|nd|rd) ed\. .+?): ([^;]+); ((?:19|20)\d\d)[.] p[.] (\d+[-–]?\d*)[.]",q):
            return dict(base,title=t,source=v[2],container_title=v[2],editor=v[1],publisher=v[4],year=v[5],pages=v[6])
        if v:=re.fullmatch(r"(Proceedings of .+?); ((?:19|20)\d\d) [A-Z][a-z]{2} \d+-\d+; ([^:]+): (.+?); \2\. p\. unknown\.",q):
            cert["separate_note"]="p. unknown."
            return dict(base,title=t,source=v[1],container_title=v[1],year=v[2],publisher=v[4])
        return
    v=re.fullmatch(r"(.{7,420}[.?!])\s+([A-Z][A-Za-z \-]{1,70})\s+((?:19|20)\d\d) [A-Z][a-z]{2} \d{1,2} \[Epub\][.] https://doi.org/(10\.\d{4,8}/[\w. /-]+?)\.?(?: (Korean)\.)?",by[2])
    if v:
        if v[5]:cert["separate_note"]=v[5]
        doi=v[4].replace(" ","")
        if len(f.ocr(n,key(doi)))<2:return
        return dict(base,title=v[1].rstrip("."),source=v[2],year=v[3],doi=doi)
    if v:=re.fullmatch(r"(.{7,420}[.?!])\s+([A-Z][A-Za-z \-]{1,70})\s+((?:19|20)\d\d):([a-zA-Z]*\d+(?:-\d+)?)\.",by[2]):
        return dict(base,title=v[1].rstrip("."),source=v[2],year=v[3],pages=v[4])

def _pages(f,rows):
    group=[r for r in rows if r.get("style")=="numbered" and
           r.get("page") and 1<=r["page"]<=f.count and not (r.get("printed_structure")or{}).get("appended")]
    serials=[r for r in group if _YEAR.search(plain(r.get("raw")))]
    if len(serials)<2 or len(group)<3:return ()
    lo=min(x["page"]for x in group);hi=max(x["page"]for x in group)
    if lo>1 and not any(x.get("num")==1 for x in group):lo-=1
    return tuple(range(lo,min(hi+1,f.count)+1))

def _read(f,pages):
    heads=_heads(f,pages)
    found=[]
    for j,head in enumerate(heads):
        num,n,c,k=head
        prev=heads[j-1] if j else None
        nxt=heads[j+1] if j+1<len(heads)else None
        if not ((prev and prev[0]==num-1) or (nxt and nxt[0]==num+1)):continue
        result=_passage(f,head,nxt)
        if not result:continue
        text,cert=result
        fields=_publication(f,n,text[_HEAD.match(text).end():],cert)
        if not fields:continue
        cert["adjacent_ordinals"]=[v for v in (prev,head,nxt) if v]
        found.append((head,text,fields,cert))
    return found

def entries(f,rows):
    p=_pages(f,rows)
    if not p:return []
    if not hasattr(f,"ordinal_readings"):f.ordinal_readings={}
    if p not in f.ordinal_readings:f.ordinal_readings[p]=_read(f,p)
    return f.ordinal_readings[p]


NAMES=("numbered_reach_column","numbered_column_year","numbered_ordinal_continuation",
       "numbered_chapter_in_byline","numbered_epub_date","numbered_novol",
       "numbered_conference_crossing","numbered_tail_relocated","numbered_title_lost_at_column",
       "omitted_number_same_column","omitted_number_across_gutter","omitted_number_next_page",
       "omitted_chapter_in_run","omitted_epub_in_run","omitted_following_entry",
       "omitted_before_first_ordinal","omitted_repeated_article","omitted_repeated_ordinal")

def _linekey(cert):
    return key(" ".join(x["text"]for x in (cert.get("first")or cert["rows"]))).lstrip("0")

def _bodykey(text):
    return key(_HEAD.sub("",plain(text)))

def _who(x):
    return (x.get("year"),key(x.get("title")),key(x.get("source")))

def _neighbors(heads,proved):
    # Each consecutive run must connect to a reference in the input. Bare
    # ordered lists on a preceding page cannot start a second bibliography.
    out={}
    for i,v in enumerate(heads):
        for step in (-1,1):
            k=i
            while 0<=k<len(heads):
                if heads[k] in proved:
                    out[v]=proved[heads[k]];break
                j=k+step
                if not 0<=j<len(heads)or heads[j][0]!=heads[k][0]+step:break
                k=j
            if v in out:break
    return out

def _provenance(f,n,cert):
    first=cert.get('first')or cert["rows"];s=_linekey(cert)
    votes=cert.get("ocr_first")or cert.get("ocr")
    if not votes or not f.read_units:return
    # Citation position in OCR remains a provenance pointer. The original
    # print coordinates are held separately for each row.
    uids=[u[0]for u in votes.values()if u]
    units=[v for v in f.read_units(n) if v.get("uid")in uids and len(v.get("box")or[])==4]
    if not units:return
    units.sort(key=lambda v:(s[:min(16,len(s))]not in key(v.get("main_text")),
                             -uids.count(v["uid"])))
    best=units[0]
    if uids.count(best["uid"])<2 and len(votes)>1:return
    return best["uid"],best["box"]

def _quality(f,n,fields,cert):
    if cert.get("tail") and len(cert["ocr_tail"])<2:return
    votes=cert.get("ocr_first")or cert.get("ocr")
    if len(votes)>=2:return True
    if fields.get("editor"):
        a=key(fields["authors_raw"]+fields["title"])
        b=key(fields["publisher"]+fields["year"])
        left=f.ocr(n,a);right=f.ocr(n,b)
        if len(left)>=2 and len(right)>=2:
            cert.update(byline_and_title=left,confirmed_press=right)
            return True
    v=f.ocr(n,key(fields["title"])+key(fields["source"]))
    if len(v)<2:return
    cert["extra_title_confirmation"]=v
    a=key(fields.get("authors_raw"))
    if cert.get("transcribed_byline") and len(cert["transcribed_byline"])>=2:return True
    if len(f.ocr(n,a))<2:
        # Some embedded fonts encode dotless i with a Latin l. Keep the
        # exact letter run and expose the conflicting readings separately.
        if not a or not ("ll"in a or "lı"in a):return
        alt={}
        for ch,units in f.words(n).items():
            for uid,text in units:
                for m in re.finditer(r"\b0?"+str(int(cert["heading"]))+r"\.\s+(.{5,215}?)\.\s+",text):
                    t=key(m[1])
                    if (t!=a and len(t)==len(a) and len(a)>25 and
                            all(x==y or x=="l" and y in "iı"for x,y in zip(a,t))):
                        alt[ch]=dict(uid=uid,reading=m[1])
        if len(alt)<2:return
        cert["unverified_byline"]=alt
    return True

def _try_existing(r,fields,cert):
    if (r.get("printed_structure") or r.get("style")!="numbered" or r.get("manual")
            or r.get("source_review") or r.get("et_al")and not fields.get("et_al")
            or (r.get("confidence")or{}).get("source")!="layoutx_region" or
            any(r.get(k)and key(r[k])!=key(fields.get(k))for k in("editor","publisher","doi","container_title"))):
        return
    if r.get("issue")and key(r["issue"])!=key(fields.get("issue")):return
    if r.get("volume")and r["volume"]not in (fields.get("volume"),r.get("year")):return
    if cert.get("tail"):
        a=_linekey(cert);old=key(r["raw"]).lstrip("0")
        if (len(a)<20 or _who(r)==_who(fields)
                or r.get("source")and r.get("pages") and r.get("authors_raw")and r.get("title")):return
        if not old.startswith(a):
            if (len(cert["ocr_first"])<2 or len(a)<70 or a[:25]!=old[:25]or a[-38:]!=old[-38:]
                    or r.get("title")or r.get("year")):return
            cert["ocr_byline_variant"]=r["raw"]
        cert["displaced_suffix"]=r["raw"] if len(a)<len(old)else ""
        if fields.get("publisher"):rule=6
        elif r.get("year")and r.get("year")!=fields["year"]:rule=1
        elif not r.get("title")and not r.get("year"):
            rule=8 if key(fields["title"])not in old else 0
        else:rule=2
        return rule
    if r.get("pages")and key(r['pages'])!=key(fields.get("pages")):return
    if r.get("year")and r["year"]!=fields["year"]and not (
            r["year"] in (fields.get("pages")or"") or r["year"] in (fields.get("doi")or"")):return
    old=key(r["raw"]).lstrip("0");a=_linekey(cert)
    if not old.startswith(a):
        if (not fields.get("editor")or not cert.get("byline_and_title")or
            len(a)!=len(old)or a[:55]!=old[:55]or a[-40:]!=old[-40:]):return
        cert["source_variant"]=r["raw"]
    if fields.get("editor")and r.get("title")and key(r["title"])!=key(fields["title"]):return 3
    if fields.get("doi") and fields.get("doi")==r.get("doi")and not r.get("pages"):return 4
    if not fields.get("volume") and fields.get("pages") and str(r.get("title")or"").startswith(":"):
        if r.get("volume"):cert["unverified_prior_locator"]={"volume":r["volume"]}
        return 5

def _trailing(f,rows,n,cert,x):
    if not (cert.get("tail") and n>1 and cert["last_page"]==n):return
    suffix=key(" ".join(t["text"]for t in cert["tail"]))
    if len(suffix)<32:return
    found=[]
    for i,r in enumerate(rows):
        if (r.get("page")!=n-1 or r.get("num")is not None or r.get("title") or
            r.get("source")or r.get("year")!=x["year"] or r.get("style")!="numbered"or
            r.get("manual")or r.get("source_review") or r.get("printed_structure")
            or (r.get("confidence")or{}).get("source")!="layoutx_region"):continue
        raw=key(r["raw"])
        if not raw.endswith(suffix):continue
        before=raw[:-len(suffix)];page=f.at(n-1)
        prev=next((t for col in page["columns"]for t in col if key(t["text"])==before and
                   len(before)>=8 and t["baseline"]>.89*page["height"]),None)
        if prev:found.append((i,prev))
    if len(found)==1:
        cert.update(previous_footer=found[0][1],printed_number=cert["heading"],relocated=True)
        return found[0][0]


def route(f,rows):
    if not rows:return {},[]
    pages=_pages(f,rows)
    if not pages:return {},[]
    seq=entries(f,rows)
    heads=_heads(f,pages)
    if len(heads)<3:return {},[]
    indexed={};proof={}
    for head in heads:
        num,n,c,k=head
        anchor=key(f.at(n)["columns"][c][k]["text"]).lstrip("0")[:16]
        hits=[i for i,r in enumerate(rows)if r.get("page")==n and r.get("style")=="numbered" and
              key(r.get("raw")).lstrip("0").startswith(anchor)]
        indexed[head]=hits
        if hits and len(anchor)>=12:
            signature=next((i for i in hits if rows[i].get("num")==num),hits[0])
            if not (rows[signature].get("printed_structure")or{}).get("appended"):
                proof[head]=dict(page=n,column=c,ordinal=num,record=signature+1,anchor=anchor)
    anchors=_neighbors(heads,proof)
    ext=[];changes={}
    for head,text,fields,orig in seq:
        if head not in anchors:continue
        num,n,c,k=head
        cert=deepcopy(orig);cert["connected_to"]=anchors[head]
        if not _quality(f,n,fields,cert):continue
        matches=indexed[head]
        if matches:
            main=[i for i in matches if rows[i].get("num")==num]
            if len(main)!=1:continue
            i=main[0]
            if (which:=_try_existing(rows[i],fields,cert))is not None:
                changes[i]=(NAMES[which],fields,cert)
                for j in matches:
                    if (j!=i and rows[j].get("num")is None and rows[j].get("uid")==rows[i].get("uid")and
                         (kind:=_try_existing(rows[j],fields,cert))is not None):
                        changes[j]=(NAMES[kind],fields,dict(cert,complete_on_record=i+1))
            continue
        if any(_who(r)==_who(fields)and (r.get("page")==n or r.get("num")==num)and
               key((r.get("authors")or[""])[0])==key(fields["authors"][0])and
               (r.get("num")==num or r.get("num")is None)for r in rows):continue
        if (slot:=_trailing(f,rows,n,cert,fields))is not None:
            changes[slot]=(NAMES[7],fields,cert);continue
        # A damaged stored label can already have a slot. A repeated number
        # is an independent occurrence only if both physical positions exist.
        if any((r.get("page")==n and (r.get("num") in (0,None)or sum(z.get("num")==r.get("num")for z in rows)>1)
                and _bodykey(r["raw"])[12:37]==_bodykey(text)[12:37] and
                _bodykey(text)[-18:] in key(r["raw"]))for r in rows):continue
        if any((r.get("printed_structure")or{}).get("printed_number")==cert["heading"]and
               (r.get("page")==n or (r.get("printed_structure")or{}).get("evidence_page")==n) for r in rows):continue
        same=[j for j,r in enumerate(rows)if r.get("num")==num or
              (r.get("printed_structure")or{}).get("printed_number")==cert["heading"]]
        repetitions=[j for j,r in enumerate(rows)if _bodykey(r["raw"])==_bodykey(text)]
        if same:
            # Two literal, separate occurrences of the same numeral. Never
            # assign an occupied numerical pointer to the second article.
            proved=[p for p in proof if p[0]==num and p!=head and p[1]!=n]
            if (len(proved)!=1 or len(same)!=1 or proof[proved[0]]["record"]!=same[0]+1 or
                    len(cert["adjacent_ordinals"])!=3 or cert["adjacent_ordinals"][0][0]!=num-1 or
                    cert["adjacent_ordinals"][-1][0]!=num+1):continue
            cert["number_in_use"]=proof[proved[0]]
            cert["printed_number"]=cert["heading"]
            rule=17
        elif repetitions:
            if any(rows[j]["num"]in (None,num)for j in repetitions):continue
            cert["reprinted_as"]=[rows[j]["num"]for j in repetitions];rule=16
        elif fields.get("container_title"):rule=12
        elif fields.get("doi"):rule=13
        elif cert.get("tail"):rule=10 if cert["first_page"]==cert["last_page"]else 11
        elif all((r.get("num")or num+1)>num for r in rows):rule=15
        elif all((r.get("num")or 0)<num for r in rows):rule=14
        else:rule=9
        if not (where:=_provenance(f,n,cert)):continue
        uid,box=where
        stored=cert["physical_text"]
        if cert["heading"].startswith("0"):
            pattern=re.compile(r"(?:^|\s)"+str(num)+r"\.\s+")
            seen={}
            for ch,units in f.words(n).items():
                for u,t in units:
                    if any(key(t[b.end():]).startswith(_bodykey(text)[:12])for b in pattern.finditer(t)):
                        seen[ch]=u;break
            if len(seen)>=2:
                stored=stored.lstrip("0")
                cert["ocr_label"]=seen
        row=dict(num=None if same else num,style="numbered",raw=stored,page=n,
             box=list(box),uid=uid,et_al=False,lang="en",grammar="noquote",layout=None,
             volume=None,issue=None,pages=None,doi=None,publisher=None,container_title=None,editor=None,notice_no=None,
             confidence=dict(level="mid",source="printed_ordinal_run"))
        row.update(fields)
        ext.append((NAMES[rule],row,cert))
    return changes,ext


def append(offers,rows,raw_b,selected,audit,*,version,disabled,locked):
    """Append after the last input slot. The original prefix is immutable."""
    for rule,row,proof in offers:
        muted=rule in disabled
        accepted=not locked and not muted
        i=len(rows)+sum(k>=len(rows)for k in raw_b)
        mark=dict(version=version,rule=rule,appended=True,uid=row["uid"],page=row["page"],
                  full_text=proof["full_text"],last_page=proof.get("last_page",row["page"]),
                  flow=proof.get("style","row"),source="printed_boundary_and_ocr",
                  fields=sorted(k for k,v in row.items()if v))
        for k in ("unverified_byline","printed_number","number_in_use","reprinted_as","access_locator",
                  "missing_title","missing_source","repeat_volume","inner_quote","subscript",
                  "unresolved_printed_page_range","unsigned_publication","reused_positions","printed_position","line_checks",
                  "unlabeled_locator","captured_by","distinct_work","only_author_title_year"):
            if proof.get(k):mark[k]=proof[k]
        if row.get("style")in ("bracketed","authoryear"):
            absent=[k for k in ("authors","year","title","source")if not row.get(k)]
            if absent:
                mark.update(unprinted_fields=absent)
        if proof.get("separate_note"):mark["citation_note"]=proof["separate_note"]
        if not muted:
            raw_b[i]=dict(row,printed_structure=mark)
            if accepted:selected[i]=deepcopy(raw_b[i])
        audit.append(dict(version=version,index=i,uid=row["uid"],page=row["page"],rule=rule,appended=True,
                     raw=row["raw"],raw_sha256=hashlib.sha256(row["raw"].encode()).hexdigest(),
                     before={},after=deepcopy(row),choice="B" if accepted else "A",
                     reason="disabled" if muted else "protected" if locked else "omitted_in_ordered_list",
                     proof=proof))

