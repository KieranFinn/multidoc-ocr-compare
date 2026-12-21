"""Read a numbered bibliography independently when the old author-date
section is a career list.  Do not promote a profile date to a reference,
remove the legacy prefix or renumber its statements.
"""
from collections import Counter
from copy import deepcopy
import re
from printed.reference_pages import key,plain
from printed import reference_square_sequence as square
from printed import reference_strips as geom
from printed import reference_date_rows as groups
from printed import reference_publications as pub
from printed import reference_sequence as numeric

_BIO=re.compile(r"(?i)(?:\d{4}\s*년\s*\d{1,2}\s*월|교수|대학(?:교|원)|석사|박사|학사|관심\s*분야|연구원|현재\s*[:~]|received (?:his |her |the |a )|(?:s?he|they) joined (?:[A-Z]|\w+))")
_TAIL=re.compile(r"(?i)^[A-Za-z \-&]{3,42},\s*Vol\.\s*\d{1,3},\s*No\.\s*\d{1,3},\s*pp?\.\s*\d{1,5}[-–]\d{1,5},\s*(?:19|20)\d{2}\.$")
_END=re.compile(r"(?P<rest>.+?)(?:[,.]\s*|\s+)(?P<year>"+square._DATE+r")(?P<mo>\.\d{1,2})?\.?$")
_RANGE=re.compile(r"(?i)(?:[,.;]\s*|\s+|^)(?:pp?\.*\s*|(?=e\d{5,}))(?P<x>e?\d{1,7}(?:[-–]\s*\d{1,7})?)\.?$")
_VOLUME=re.compile(r"(?i)(?:[,.;]\s*|\s+)(?:vol\.*\s*(?P<v>\d{1,4}))?(?:[., ]*(?P<word>no|issue)[.,]*\s*(?P<i>\d{1,4}(?:-\d{1,3})?))?$")
_BARE=re.compile(r"(?P<base>.{4,147}?)[, ]+\s*(?P<v>\d{1,3})(?:\.(?P<i>\d{1,3})|\((?P<z>\d{1,3})\))$")
_URL=re.compile(r"https?://[A-Za-z\d.-]+\.[A-Za-z]{2,9}/[A-Za-z\d:%=_\-.?&/~+#]{3,182}$")
_AUTHOR=re.compile(r"(?:[A-Z]\.\s*){0,5}[a-zA-Z][A-Za-zÀ-ÿ ,.’'&‐\-]+")
_Q=re.compile(r'([^“”"]{2,354}?)(?:[,.]+\s*|\s+)["“]([^“”"]{6,540})["”“]\s*[,\.]?\s*(.+)$')
_PUNCT=re.compile(r"\s+")
NAMES=("lost_section_career_tail","lost_section_across_leaf","lost_section_across_gutter",
    "lost_section_url","lost_section_quoted_serial","lost_section_quoted_edition","lost_section_conference",
    "lost_section_report","lost_section_eid","lost_section_short_author","lost_section_single_page",
    "lost_section_printed_locator","lost_section_without_source","lost_section_solo_issue",
    "lost_section_publisher","lost_section_academic","lost_section_by_group","lost_section_no_byline",
    "lost_section_ocr_variant","lost_section_data","lost_section_repeated_number","lost_section_caption_first",
    "lost_section_dated_access","lost_section_inline_year")

def _sequence(f,rows):
    if not rows or not getattr(f,"read_units",None):return
    first=f.count;bios=[];tails=[]
    for j,r in enumerate(rows):
        if (r.get("num")or r.get("style")!="authoryear"or not r.get("raw") or
            r.get("source_review")or r.get("manual")or r.get("printed_structure")
            or not isinstance(r.get("page"),int) or not 1<=r["page"]<=f.count):return
        first=min(first,r["page"])
        if _TAIL.fullmatch(plain(r["raw"])):tails.append(j)
        elif _BIO.search(plain(r["raw"]))and not r.get("pages"):bios.append(j)
        else:return
    if len(bios)<2 or len(tails)>1 or first<.42*f.count:return
    pages=range(max(1,first-3),min(f.count,first+1)+1)
    heads=geom.labels(f,pages)
    # A quoted title may follow the ordinal directly, with no byline.
    for n in pages:
        pg=geom.sheet(f,n)
        for c,col in enumerate(pg["columns"]):
            for i,t in enumerate(col):
                if (m:=re.match(r'^\[([1-9]\d{0,2})\]\s*["“]',t["text"]))and 5.8<t["size"]<15 and .078*pg["height"]<t["baseline"]<.939*pg["height"]:
                    heads.append((int(m[1]),n,c,i))
    heads.sort(key=lambda h:h[1:])
    if len(heads)<4:return
    starts=[]
    for j,(u,n,c,i)in enumerate(heads):
        if u!=1 or not i:continue
        col=geom.sheet(f,n)['columns'][c]
        title=col[i-1]
        if (not groups.label(title["text"])or title["size"]<.76*col[i]["size"] or
                not .55< (col[i]["baseline"]-title["baseline"])/title["size"] <5.3):continue
        starts.append((j,title))
    if len(starts)!=1:return
    start,heading=starts[0];heads=heads[start:]
    if (heads[0][1]>first or len(heads)<4 or len(heads)>165 or
        sum(b[0]==a[0]+1 for a,b in zip(heads,heads[1:]))<max(3,.64*(len(heads)-1))):return
    stamp=dict(page=heads[0][1],column=heads[0][2],row=heading,career_slots=bios)
    return heads,stamp,tails

def _literal(f,h,prev,nxt):
    """All lines, including a printed journal spelling that another reader
    silently normalizes. Demand the entire typed span and transcript, plus
    separate redundant reads of the title and the year/locator line."""
    u,n,c,i=h
    if not (prev and prev[0]+1==u or nxt and nxt[0]==u+1):return
    lines,tail=geom.strips(f,h,nxt)
    if tail or not 4<=len(lines)<=9:return
    if nxt and (nxt[1:3]!=h[1:3]or i+len(lines)!=nxt[3]):return
    if not nxt and (not prev or prev[1:3]!=h[1:3]):return
    text=plain(" ".join(t["text"]for t in lines))
    whole=key(text);s=geom.sheet(f,n)
    if sum(key("".join(k["text"]for k in col)).count(whole)for col in s['columns'])!=1:return
    all0=f.ocr(n,whole)
    if len(all0)!=1:return
    body=square._HEAD.sub('',text)
    votes=[f.ocr(n,key(k["text"]))for k in lines]
    if not all(votes)or sum(len(v)==1 for v in votes)>1:return
    if not any(len(v)==3 for v in votes[:2]) or not any(len(v)>=2 for v in votes[-2:]):return
    detail=dict(every_line=votes)
    if m:=_Q.fullmatch(body):
        before=f.ocr(n,key(m[1]+m[2]));after=f.ocr(n,key(lines[-1]["text"]))
        if not _END.fullmatch(m[3])or not before or not after:return
    elif groups._lead(body)and " o C"in body:
        # Restore the actual masculine ordinal, whose NFKC form is 'o'.
        physical=f.at(n)["columns"][c]
        exact=[]
        for row in lines:
            alt=[t for t in physical if key(t["text"])==key(row["text"])and abs(t["baseline"]-row["baseline"])<1.1*row["size"]]
            if len(alt)!=1:return
            exact.append(alt[0]["text"])
        if "ºC"not in "".join(exact):return
        detail.update(unfolded_read=exact)
        body=square._HEAD.sub("",' '.join(exact))
        before,after=votes[0],votes[-1]
    else:return
    text=re.sub(r"(?<=[A-Za-z0-9])-\s+(?=[A-Za-z0-9])","-",text)
    body=re.sub(r"(?<=[A-Za-z0-9])-\s+(?=[A-Za-z0-9])","-",body)
    return body,dict(page=n,rows=lines,ocr=all0,mode="square_sequence",heading=str(u),column=c,
            full_text=text,physical_text=text,gutter=s.get("gutter"),
            adjacent_ordinals=[prev,h,nxt],line_checks=dict(byline_and_title=before,ending=after,
                single_full_channel=all0,scope="printed_spelling",**detail))

def _authors(by,p):
    names=square._names(by,p)
    if names:return names
    by=by.replace(",, ",", ")
    if re.fullmatch(r"[A-Z]{3,11}",by):p["group_byline"]=True;return [by],False
    if re.fullmatch(r"[A-Z][a-z]+,\s*[A-Z]\.?",by):return [by],False
    if not _AUTHOR.fullmatch(by)or square._DENY.search(by):return
    short=bool(re.search(r" et al\.?$",by))
    who=re.sub(r" et al\.?$","",by)
    persons=re.split(r"(?:,?\s+(?:and|&)\s+|,\s+)",who)
    if not persons or len(persons)>30:return
    def good(r):
        return bool(re.fullmatch(r"(?:[A-Z]\.\s*){2,6}",r)
               or re.fullmatch(r"(?:[A-Z]\.){1,4}d[eai] (?:[a-z]{2,4} )?[A-Z][a-z]+ [A-Z][a-z]+",r)
               or re.fullmatch(r"(?:[A-ZÀ-Þa-z][.,]{1,2}\s*-?){1,5}(?:[A-Z]\s+)?(?:de |di |van )?[a-zA-ZÀ-ÿ]{2,27}(?:\s*[-‐]\s*[A-Za-zÀ-ÿ]+)?",r)
               or re.fullmatch(r"[A-ZÀ-Þ][a-zA-ZÀ-ÿ.\-]+(?: [A-ZÀ-Þ][A-Za-zÀ-ÿ.]+){1,4}",r))
    if not all(good(r)for r in persons):return
    return persons,short

def _press(s,p):
    s=s.strip(" ,")
    m=_END.fullmatch(s)
    if not m:return
    z=m["rest"].strip(" ,");x=dict(year=m["year"])
    if m['mo']:p["month_notation"]=m["mo"]
    if a:=_RANGE.search(z):
        x["pages"]=_PUNCT.sub("",a["x"])
        z=z[:a.start()].strip(" ,.")
    if z and (v:=_VOLUME.search(z))and (v["v"]or v["i"]):
        if v["v"]:x["volume"]=v["v"]
        if v["i"]:x["issue"]=v["i"]
        z=z[:v.start()].strip(" ,.")
    elif z and (j:=_BARE.fullmatch(z))and x.get("pages"):
        x.update(volume=j['v'],issue=j["i"]or j["z"])
        z=j['base'].strip()
    elif (w:=re.fullmatch(r"([A-Z][a-zA-Z ]{2,66}),\s*(\d{1,3})",z))and x.get("pages"):
        z=w[1];p['unlabeled_locator']=w[2];p["separate_note"]=w[2]
    if not z:
        if not x.get("pages"):return
        p["missing_source"]=True
    else:
        if len(key(z))<3 or re.search(r'(?i)https?:|["“”]|(?:vol|no|pp|issue)\.?\s*\d|\d{4}\.$|[{}\[\]]',z):return
        if not (x.get("pages")or x.get("issue")or x.get("volume")or m["mo"] or re.fullmatch(r"[A-Z]{3,8}",z) or
            re.match(r"(?i)(?:in )?proceedings of ",z)or re.fullmatch(r"Journal of [A-Za-z ]{3,92}",z)):return
        x["source"]=z
    return {k:v for k,v in x.items() if v}

def _extra(body,p):
    if _URL.fullmatch(body)and not body.endswith((".","?",",")):
        p.update(missing_title=True,access_locator=body)
        return dict(source=body)
    if m:=re.fullmatch(r'["“]([^"“”]{9,290})["”],?\s+([A-Z][A-Za-z ,&]{2,107}), ('+square._DATE+r')\.?',body):
        p["heading_first"]=True
        return dict(title=m[1].strip(" ,"),source=m[2],year=m[3])
    if m:=_Q.fullmatch(body):
        by=m[1].strip(" ,");title=m[2].strip(" ,")
        if not (by and len(key(title))>=5 and pub._sane(title) and not square._DENY.search(title)):return
        if not (people:=_authors(by,p)):return
        if u:=re.fullmatch(r"pp\.(\d{1,5}[-–]\d{1,5}), ([A-Z]{2,12}), ("+square._DATE+r")\.(\d{1,2})\.?",m[3]):
            data=dict(pages=u[1],source=u[2],year=u[3]);p["month_notation"]="."+u[4]
        elif not (data:=_press(m[3],p)or square._imprint(m[3],p)):return
        data.update(title=title,authors_raw=by,authors=people[0])
        if people[1]:data["et_al"]=True
        return data
    if m:=re.fullmatch(r"([A-Z][A-Za-z ]{3,67}(?:Division|Department|Commission), [A-Z][A-Za-z ]{3,54}, [A-Z][A-Za-z ]{3,64}), \[([A-Za-z ]{5,87})\], ("+square._DATE+r")\.?",body):
        p["group_byline"]=True
        return dict(authors_raw=m[1],authors=[m[1]],title=m[2],year=m[3])
    if m:=re.fullmatch(r"((?:Comparison|Analysis|Study|Review|Overview) of [A-Za-z ]{16,124}, [A-Za-z ]{8,85}), ("+square._DATE+r")\.",body):
        p.update(unsigned_publication=True,missing_source=True)
        return dict(title=m[1],year=m[2])
    if "ºC"in body and (m:=re.fullmatch(r"([^()]+) \(("+square._DATE+r")\)\. (.{28,220}ºC)\. ([A-Z]{2,8} Journal of [A-Za-z \-]{5,111})\.",body)):
        by=m[1].rstrip(" .")
        if names:=pub.names(by,p):
            p["inline_year"]=True
            return dict(title=m[3],authors_raw=by,authors=names,year=m[2],source=m[4])
    if w:=groups._lead(body):
        q=dict(full_text=body,year=w["when"]or w["year"],rest=w["body"],byline=w["who"].strip("., "))
        if (x:=pub.parse(q))and x.get("pages")and q['form']=="period":
            p["inline_year"]=True
            return x


def _nonserial(body,p):
    if m:=re.fullmatch(r"([A-Z][A-Za-z ]{3,57}(?:Agency|Office|Foundation)), [“]?([^“”]{5,124})[”.,]{1,2} (https?://[A-Za-z0-9_.:/?=-]+?)[,.] (\(visited [A-Z][a-z]+ \d{1,2}\. \d{4}\)\.?)",body):
        if _URL.fullmatch(m[3]):
            p.update(group_byline=True,access_locator=m[3],separate_note=m[4])
            return dict(authors=[m[1]],authors_raw=m[1],title=m[2].strip(" .”),"),source=m[3])
    if m:=re.fullmatch(r"([A-Z][A-Za-z0-9.-]{2,24}), \[Online\]\. Available: (https?://[A-Za-z0-9._-]+\.[a-z]{2,7}/)\.",body):
        p.update(heading_first=True,access_locator=m[2])
        return dict(title=m[1],source=m[2])
    if m:=re.fullmatch(r"([A-Z]\.\s*[A-Za-z]+), (.{12,170}?)\s*\[[Ii]nternet\], (https://[A-Za-z0-9 .?\-/]+)",body):
        url=m[3].replace(" ","")
        if not _URL.fullmatch(url)or not pub._sane(m[2]):return
        p.update(access_locator=url)
        return dict(authors=[m[1]],authors_raw=m[1],title=m[2].strip(),source=url)
    if m:=re.fullmatch(r"([A-Z][A-Za-z. ]{2,95}), ([^,]{7,184}), ([A-Z][A-Za-z ]{1,24}[:;] [A-Za-z ]{2,63})(?:, pp?\.\s*(\d{1,3}))?, ("+square._DATE+r")\.",body):
        persons=square._names(m[1],p)
        if not persons:
            if not re.fullmatch(r"[A-Z][a-zA-Z ]{3,60}",m[1]):return
            persons=[[m[1]]];p["group_byline"]=True
        x=dict(authors=persons[0],authors_raw=m[1],title=m[2],source=m[3],publisher=re.split("[:;] ",m[3])[1],year=m[5])
        if m[4]:x["pages"]=m[4]
        return x
    person=r"(?:[A-Z]\.\s*){1,4}[A-Z][A-Za-z\-]{1,28}"
    if m:=re.fullmatch(r"("+person+r"(?:, "+person+r")*(?:,? and "+person+r")?), ([A-Z].{9,174}?, (?:Revised, )?\d(?:st|nd|rd|th) ed\.) ([A-Z][A-Za-z ]+:\s+[^,]{2,43}), ("+square._DATE+r")\.",body):
        if persons:=square._names(m[1],p):
            if re.match(person+r",",m[2]):return
            return dict(authors_raw=m[1],authors=persons[0],title=m[2],publisher=m[3].split(": ")[-1],source=m[3],year=m[4])
    if m:=re.fullmatch(r"([A-Z][a-z]+, [A-Z][a-z]+), ([A-Z][A-Za-z ]{6,136}), ([A-Z][A-Za-z\- &]{3,44}), pp\.\s*(\d+[-–]\d+), ("+square._DATE+r")\.",body):
        return dict(authors=[m[1]],authors_raw=m[1],title=m[2],source=m[3],publisher=m[3],pages=m[4],year=m[5])
    if m:=re.fullmatch(r"([^()]{8,236})\s+\(("+square._DATE+r"), [A-Z][a-z]{2,10}\)\.\s+(.{10,266}?)\. In (\2 .{8,167}?(?:Conference|Congress|Symposium)[^.,]{0,40}) \(pp\.\s*(\d+[-–]\d+)\)\. ([A-Z]{2,9})\.?",body):
        raw=m[1].rstrip(" .")
        if names:=pub.names(raw,p):
            p["inline_year"]=True
            return dict(authors=names,authors_raw=raw,title=m[3],source=m[4],publisher=m[6],year=m[2],pages=m[5])

def _reprinted(f,h,prev,nxt):
    """If the tail also appears verbatim in a different numbered position,
    it is not unique by itself.  Verify both markers in physical column order
    and require a second, completely printed instance in this same section."""
    u,n,c,i=h
    if (not prev or not nxt or prev[0]!=u-1 or nxt[0]!=u+1 or
            nxt[1:3]!=(n,c+1) or prev[1:3]!=(n,c)):return
    pg=geom.sheet(f,n);left,right=pg["columns"][c:c+2]
    a,b=geom.strips(f,h,nxt)
    if len(a)!=1 or i!=len(left)-1 or b!=right[:nxt[3]] or len(b)<2:return
    ocr=square._vote(f,n,a)
    ocr2=f.ocr(n,key(''.join(w['text']for w in b)))
    if not ocr or not ocr2 or min(len(ocr),len(ocr2))<3:return
    full=plain(" ".join(t["text"] for t in a+b));body=square._HEAD.sub("",full)
    if not _Q.fullmatch(body):return
    earlier=[]
    for j,t in enumerate(left[:i]):
        if (m:=square._HEAD.match(t['text']))and int(m[1])<u and key(body)==key(square._HEAD.sub("",plain(" ".join(q["text"]for q in left[j:j+1+len(b)])))):
            earlier.append(dict(ordinal=m[1],first=j,lines=left[j:j+1+len(b)]))
    if len(earlier)!=1:return
    return body,dict(page=n,first_page=n,last_page=n,heading=str(u),column=c,mode="square_sequence",
       first_column=c,last_column=c+1,style="column",first=a,tail=b,ocr_first=ocr,ocr_tail=ocr2,
       full_text=full,physical_text=full,adjacent_ordinals=[prev,h,nxt],printed_twice=earlier[0],
       next_entry=right[nxt[3]],gutter=pg["gutter"],gutter_last=pg["gutter"])

def _slot(f,rowset,h,prev,nxt):
    packet=square._packet(f,h,prev,nxt)or _literal(f,h,prev,nxt)or _reprinted(f,h,prev,nxt)
    if not packet:return
    body,p=packet
    if (not body or "@"in body or re.search(r"\[\d+\]|[가-힣]{2,10}\s*(?:대학교|대학원|교수)",body)):return
    x=None
    for attempt in (_extra,_nonserial,square._fields):
        cert=deepcopy(p)
        if (x:=attempt(body,cert)):
            p=cert;break
    if not x:return
    if (not x.get("title")and not (p.get("missing_title") and x.get("source"))or
        x.get("title")and len(key(x["title"]))<3 or x.get("authors")and not x.get("authors_raw")):return
    if x.get("source"):
        v=x["source"]
        if m:=re.fullmatch(r"(.{3,124}), ((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(?:\.?\s+\d{1,2})?)",v):
            if key(m[1])==key(x.get("authors_raw")) and x.get("year"):
                p["separate_note"]=m[2]+" "+x["year"];v=m[1]
        if m:=re.search(r"([A-Za-z]{2,}) ([\ua800-\ua82f]) ([A-Za-z]{2,})",v):
            literal="".join(m.groups())
            if literal in f.spelling().get(h[1],""):
                p["source_variant"]=dict(literal=literal,from_columns=m[0])
                v=v.replace(m[0],literal,1)
        x["source"]=v
    if not x.get("source"):p["missing_source"]=True
    if not x.get("source")and not x.get("authors")and not p.get("unsigned_publication"):return
    if not x.get("title")and not p.get("access_locator"):return
    word=key(p["full_text"])
    if any(key(z)not in word for k,z in x.items()if k not in ("et_al","authors")):return
    if any(key(z)not in word for z in x.get("authors",())):return
    if any((word in key(r.get("raw"))or x.get("title")and key(x["title"])==key(r.get("title")))for r in rowset):return
    if x.get("pages")and (m:=re.fullmatch(r"(\d+)[-–](\d+)",x["pages"]))and int(m[2])<int(m[1]):
        p["unresolved_printed_page_range"]=x["pages"]
    if not (where:=numeric._provenance(f,h[1],p)):return
    uid,box=where;p.update(start_uid=uid,start_box=box)
    return x,p,uid,box

def _decision(p,x):
    if p.get("line_checks"):return 18
    if p.get("unresolved_printed_page_range"):return 11
    if p.get("unsigned_publication"):return 17
    if p.get("access_locator"):
        if p.get("missing_title"):return 3
        return 22
    if p.get("inline_year"):return 23
    if p.get("heading_first"):return 21
    if p.get("tail"):return 1 if p['style']=="page"else 2
    if p.get("group_byline")and not x.get("source"):return 16
    if p.get("missing_source"):return 12
    if p.get("group_byline"):return 19
    if x.get("et_al"):return 9
    source=x.get("source")or""
    if x.get("publisher"):return 14
    if re.search(r"(?i)\b(?:ed\.|edition|press|publishing|publisher)\b",source):return 5
    if re.search(r"(?i)\b(?:thesis|dissertation|graduate school)\b",source):return 15
    if square._CONFERENCE.search(source):return 6
    if x.get("pages","").startswith("e"):return 8
    if x.get("pages") and x["pages"].isdigit():return 10
    if x.get("issue") and not x.get("volume"):return 13
    if not x.get("pages")and not x.get("volume"):return 7
    return 4

def _read(f,rows):
    seq=_sequence(f,rows)
    if not seq:return {},[]
    heads,stamp,tails=seq
    freq=Counter(h[0]for h in heads)
    corrected={};offers=[]
    for j,h in enumerate(heads):
        u,n,c,i=h
        prev=heads[j-1]if j else None
        nxt=heads[j+1]if j+1<len(heads)else None
        adjacent=(prev and u==prev[0]+1 or nxt and nxt[0]==u+1)
        reused=(freq[u]==2 and prev and nxt and n==prev[1]==nxt[1]and
            abs(prev[0]-u)==1 and abs(nxt[0]-u)<=2 and nxt[0]>prev[0])
        if not ((freq[u]==1 and adjacent)or reused):continue
        if not (packet:=_slot(f,rows,h,prev,nxt)):continue
        x,p,uid,box=packet
        p.update(heading_section=stamp,connected_to=dict(ordinal=heads[0][0],page=heads[0][1],
                  column=heads[0][2],record=None,anchor=stamp["row"]["text"]))
        if tails:
            k=tails[0];r=rows[k]
            old=key(r["raw"])
            if key(p["full_text"]).endswith(old):
                if (p.get("tail")and p.get("last_page")==r["page"]and
                    key("".join(y["text"]for y in p["tail"]))==old and
                    all(key(r.get(a))==key(x.get(a)) for a in ("volume","issue","year","pages"))and
                    (r.get("confidence")or{}).get("source")=="layoutx_region"):
                    p.update(printed_number=str(u),missing_head=True,relocated=r['page']!=n)
                    corrected[k]=(NAMES[0],x,p)
                continue
            if old in key(p["full_text"]):continue
        row=dict(num=u,style="bracketed",raw=p["full_text"],page=n,box=list(box),uid=uid,authors=[],
                 authors_raw=None,et_al=False,lang="ko"if re.search(r"[가-힣]",p["full_text"])else"en",
                 grammar="quoted"if _Q.fullmatch(square._HEAD.sub("",p["full_text"]))else"noquote",
                 layout=None,title=None,source=None,year=None,volume=None,issue=None,pages=None,doi=None,
                 publisher=None,container_title=None,editor=None,notice_no=None,
                 confidence=dict(level="mid",source="printed_bracket_run"))
        row.update(x)
        rule=_decision(p,x)
        if freq[u]>1:
            # A duplicated printed number cannot denote either physical slot uniquely.
            row["num"]=None
            p.update(number_in_use=True,printed_number=str(u),reused_positions=[z for z in heads if z[0]==u],
                     printed_position=list(h))
            rule=20
        offers.append((NAMES[rule],row,p))
    if len(offers)<3 or (tails and not corrected):return {},[]
    return corrected,offers

def route(f,rows):
    if not getattr(f,"read_units",None)or not rows or rows[0].get("style")!="authoryear":return {},[]
    if not hasattr(f,"profile_batches"):f.profile_batches={}
    signature=tuple((r.get("uid"),r.get("page"),r.get("raw"),r.get("title"),r.get("style"),
        r.get("num"),bool(r.get("printed_structure")),bool(r.get("manual")),bool(r.get("source_review")),
        r.get("volume"),r.get("issue"),r.get("year"),r.get("pages"),(r.get("confidence")or{}).get("source"))for r in rows)
    if signature not in f.profile_batches:f.profile_batches[signature]=_read(f,rows)
    return f.profile_batches[signature]

