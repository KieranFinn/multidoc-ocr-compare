"""A hanging entry that resets column before the next author or ordinal.

Relocate the signed head, prove the reading order and reparse the whole article-local
reference. A conflicting OCR tail cannot supply a page range or identifier.
"""
import re

from printed.reference_pages import key,plain
from printed.reference_edges import _spacing

NAMES=("indented_end_of_range","indented_locator_after_imprint","indented_source_new_column",
       "indented_text_after_year","indented_title_after_reset","indented_title_mapped_syllable",
       "indented_header_byline","indented_first_article_number","indented_monthly_issue",
       "indented_hangul_issue","indented_id_after_volume","indented_under_folio_doi",
       "indented_interpunct_source","indented_word_hyphen")

_ORD=re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})[.)])\s*(?=[^\W\d_])")
_LEAD=re.compile(r"^(?:[A-ZÀ-Þ][a-zA-ZÀ-ÿ'’‐–-]{1,34}(?:[ ,.-]+[A-Z][. ,'-]|,\s*\w+)|"
                 r"[가-힣]{2,6}(?:[·ㆍ,․， ]|[.]?\s*\(?[12]\d{3}))")
_DOI=re.compile(r"(?i)https?\s*:\s*//(?:dx\.)?doi\.org/\s*(10\.\d{4,9}/[a-z\d_.;()/\s:-]+?)\s*[.]?$")
_END=re.compile(r"(?i)^\s*(?:accepted|received|references|copyright|abstract|funded|correspondence(?=\s*:))\b|"
                r"^\s*(?:게재|투고|심사|접수|원고접수|초록|주제어)|[@\ufffd]")


def _num(s):
    t=_ORD.match(plain(s))
    return int(t[1] or t[2])if t else None


def _across(first,second):
    """Do not treat a wrapped year or book chapter as the beginning of a new work."""
    a=_num(first);b=_num(second)
    if a or b:return bool(a and b and b==a+1)
    return bool(_LEAD.match(plain(second)) and not _END.search(second))


def _run(band,s):
    return (band and all(abs(t['size']-s)<.62 and not _END.search(t['text']) for t in band) and
           all(.72*s<b['baseline']-a['baseline']<2.45*s for a,b in zip(band,band[1:])))


def _spread(flow,r):
    n=r.get("page");raw=key(r.get('raw'))
    if (not n or n>flow.count or len(raw)<16 or not r.get("year")
            or (not r.get("authors_raw") and (r.get("authors")or not re.match(r"^[가-힣]{2,4}\s*\(\d{4}\)\.",plain(r["raw"]))))
            or (r.get("confidence")or{}).get("source")!="layoutx_region"):return
    pos=flow.locate(n,raw[:19])or flow.locate(n,raw[:11])
    if not pos:return
    c,i,_,pre,_=pos
    if pre:return
    page=flow.at(n);items=page['columns'][c]
    if len(items)-i>10:return
    first=items[i];s=first['size']
    if not 5<s<15 or first['baseline']<page["height"]*.46:return
    group=[first]
    for u in items[i+1:]:
        if (u['box'][0]-first['box'][0]<.33*s or abs(u['size']-s)>.62
                or u['baseline']-group[-1]['baseline']>=2.46*s):break
        group.append(u)
    last=group[-1]
    if last['baseline']<.63*page['height'] or not _run(group,s):return
    extra=items[i+len(group):]
    if extra and (len(extra)>2 or not all(
        (z["baseline"]>.846*page["height"] or abs(z["size"]-s)>.84) and
        (z["baseline"]-last["baseline"]>2.39*s or z["box"][0]>first["box"][0]+8*s) and
        re.search(r"(?i)^\s*(?:[-·]\s*\d|https?://|\d+\b|Journal\b)|\d{3,4}$",plain(z["text"]))
        for z in extra)):return
    m=n if c+1<len(page['columns'])else n+1
    if m>flow.count:return
    other=flow.at(m);dest=c+1 if n==m else 0
    rows=other['columns'][dest]
    if len(rows)<2:return
    j=0
    while j<len(rows)-1:
        row=rows[j]
        if row['baseline']>=.18*other['height']:break
        if (row['baseline']<.075*other['height'] or
               (rows[j+1]['baseline']-row['baseline']>2.4*s and
                (abs(row['size']-s)>.39 or not key(row["text"]).isdigit()))):j+=1
        else:break
    edge=rows[j]
    if (j>2 or edge['baseline']>.29*other['height'] or _num(edge['text'])
              or re.search(r"^\s*\((?:19|20)\d\d[a-z]?\)[.,]",edge["text"])):return
    body=[edge]
    for u in rows[j+1:j+10]:
        if (u['box'][0]<edge['box'][0]-.52*s or abs(u['size']-s)>.62
                or u['baseline']-body[-1]['baseline']>=2.45*s or _num(u['text'])):break
        body.append(u)
    if not _run(body,s) or j+len(body)>=len(rows):return
    nxt=rows[j+len(body)]
    reset=edge['box'][0]-nxt['box'][0]
    if (not .65*s<reset<5.8*s or abs(nxt["size"]-s)>.62 or
        any(abs(u['box'][0]-edge['box'][0])>.7*s for u in body[1:]) or
        not _across(first['text'],nxt['text']) or
        not .72*s<nxt['baseline']-body[-1]['baseline']<3.05*s):return
    if len(group)>1 and any(abs(u['box'][0]-first['box'][0]-reset)>.89*s for u in group[1:]):return
    if n!=m and len(page['columns'])==len(other['columns'])==1:
        if abs(first["box"][0]-nxt["box"][0])>5*s:return
    return dict(first_page=n,last_page=m,first_column=c,last_column=dest,first=group,tail=body,
                running_head=rows[:j],footer=extra,next_entry=nxt,reset=round(reset,2),
                style="column"if n==m else"page")


def _numeric(t):
    s=re.sub(r"\s*[-–—‐‑−~]\s*","-",t)
    if not re.fullmatch(r"[A-Za-z]?\d{1,8}(?:-[A-Za-z]?\d{1,8})?",s):return
    pieces=re.findall(r"\d+",s)
    if len(pieces)==2 and int(pieces[0])>int(pieces[1]):return
    return s


def _parse(r,first,tail,joined,proof):
    from printed.complete_references import _balanced,_imprint,_body,_boundary,title_ok
    if (not key(tail) or len(joined)>650 or re.search(r"(?i)https?://|doi:|www\.",first)
            or _END.search(tail)or re.search(r"\((?:19|20)\d\d[a-z]?\)[.,;]",tail)
            or first.rstrip().endswith((".","?","。","!")) or _imprint(first)):return
    body=_body(r,joined)
    if not body:return
    if not (imp:=_imprint(body)):
        return _unusual(body,first,tail,r,proof)
    head,loc,_=imp
    if "․" in "".join(v['text']for v in proof["first"])and re.search(r"[가-힣] \. [가-힣]",head):
        head=re.sub(r"(?<=[가-힣]) \. (?=[가-힣])","․",head)
        proof["punctuation"]="one_dot_leader"
    if not (found:=_boundary(head)):return
    title,source,typ=found
    locator=_numeric(loc.get("pages",""))
    if not (loc.get("volume") and locator and _balanced(source) and title_ok(title) and
            7<=len(key(title))<=370 and 3<=len(key(source))<=75 and
            key(body).startswith(key(title+source)) and
            not re.search(r"[\ue000-\uf8ff\U000f0000-\U0010ffff]",title+source)):return
    loc["pages"]=locator
    if not all(not r.get(k) or loc.get(k) for k in ("volume","issue")):return
    if not key(re.split(r"(?i)https?\s*:",body)[0]).endswith(key(locator)):return
    if re.search(r"(?i)https?://",body):
        dm=_DOI.search(body)
        if not dm:return
        loc['doi']=re.sub(r"\s+","",dm[1]).strip(".")
    head_b=_body(r,first)
    if re.search(r"\(\d{4}[a-z]?\)$",first):head_b=None
    elif not head_b:return
    if head_b and not key(body).startswith(key(head_b)):return
    first_key=key(head_b);t=key(title)
    if re.search(r"\d+\s*[-–‐‑]\s*$",first)and re.match(r"^\d+\.?(?:\s|$)",tail):kind=0
    elif not first_key:kind=3
    elif len(first_key)<len(t):kind=4
    elif len(first_key)<len(key(title+source)):kind=2
    elif re.match(r"^[\d(]",tail):kind=1
    else:return
    if kind==0 and not (len(locator.split("-"))==2 and key(tail).startswith(locator.split("-")[1])):return
    return kind,dict(title=title,source=source,**loc)


def _different_head(s,h,z,proof):
    if not s.startswith(h) and s.endswith(z) and len(s)==len(h+z) and len(h)>=24:
        at=[i for i,(a,b)in enumerate(zip(s,h))if a!=b]
        if not at or len(at)>2 or at[-1]-at[0]!=len(at)-1:return
        i=at[0];end=at[-1]+1
        if (i>10 and end<len(h)-8 and re.fullmatch("[가-힣]+",s[i:end]+h[i:end])
                 and _num(proof['first'][0]['text']) and len(proof['ocr_first'])>=2):
            return dict(at=i,old=s[i:end],actual=h[i:end])


def _witness(flow,proof,head,tail):
    n=proof['first_page'];m=proof['last_page']
    h=key(head);z=key(tail)
    if not z or len(h)<13 or h not in flow.at(n)['stream'] or z not in flow.at(m)['stream']:return False
    if not flow.locate(n,h) or (len(z)>7 and not flow.locate(m,z)):return False
    a=flow.ocr(n,h);b=flow.ocr(m,z)
    core=key(re.split(r"(?i)https?\s*:",tail)[0])
    votes=flow.ocr(m,core)
    if len(a)<2 or not b or len(votes)<2:return False
    proof.update(ocr_first=a,ocr_tail=b,ocr_imprint=votes)
    return True


def revisit(flow,rows,i):
    from printed.complete_references import _joined
    r=rows[i]
    if not (proof:=_spread(flow,r)):return
    a,b=proof['first'],proof['tail']
    head=_joined(plain(a[0]['text']),a[1:])
    tail=_joined(plain(b[0]['text']),b[1:])
    joined=_joined(head,b)
    h,z,s=map(key,(head,tail,r["raw"]))
    if h+z!=key(joined)or h+z in s or not _witness(flow,proof,head,tail):return
    peers=[(idx,t) for idx,t in enumerate(rows) if idx!=i and t.get("year")==r.get("year")and
           key(t.get("raw")).startswith(h[:min(24,len(h))])]
    if peers:return
    changed=_different_head(s,h,z,proof)
    if not (s.startswith(h)or changed):return
    if not (got:=_parse(r,head,tail,joined,proof)):return
    kind,fields=got
    if changed:kind=5
    if not r.get("authors_raw"):
        if (not proof['running_head'] or not (match:=re.match(r"^([가-힣]{2,4})\s*\(\d{4}\)\.",head))
               or h+key(''.join(x['text']for x in proof["running_head"]))+z!=s):return
        fields.update(authors=[match[1]],authors_raw=match[1]);kind=6
    if r.get("doi")and not fields.get("doi"):
        if not _footer_doi(r,proof):return
        kind=11
    if proof.get("punctuation"):kind=12
    spacing=_typography(flow,r,fields,proof)
    if proof.get("word_folds"):kind=13
    proof.update(mode="next_hanging_indent",full_text=joined,signed_prefix=len(h),
                 old_suffix=s[len(h):],spacing=spacing,changed_character=changed)
    return NAMES[kind],fields,proof


def _unusual(body,first,tail,r,proof):
    from printed.complete_references import _boundary,_body,_balanced,title_ok
    before=_body(r,first)
    if not before or not key(body).startswith(key(before)) or r.get("doi"):return
    dm=_DOI.search(body)
    extra={}
    if dm:
        body=body[:dm.start()].strip(" .")
        extra['doi']=re.sub(r"\s+","",dm[1]).strip(".")
    if re.search(r"(?i)https?://|www\.|\bdoi:",body):return
    m=re.fullmatch(r"(.+),\s*(\d{1,4}),\s*Article\s+([a-zA-Z]\d{6,9})",body)
    if m and extra:
        extra.update(volume=m[2],pages=m[3]);kind=7
    elif m:=re.fullmatch(r"(.+?)\s+(\d{1,4})\s+\(((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]{0,6})\):\s*([A-Z]\d{1,5}[-–][A-Z]\d{1,5})[.]",body):
        if len(set(re.findall("[A-Z]",m[4])))>1:return
        extra.update(volume=m[2],issue=m[3],pages=m[4]);kind=8
    elif m:=re.fullmatch(r"(.+?)\s+(\d{1,3})권\s+(\d{1,3})호,\s*(\d{1,5}[-–]\d{1,5})[.]",body):
        if not any(key(v["text"])in key(r["raw"])for v in proof["footer"]):return
        extra.update(volume=m[2],issue=m[3],pages=m[4]);kind=9
    elif (extra and not any(r.get(k)for k in ("volume","issue","pages"))and
               (m:=re.fullmatch(r"(.+\.\s+[A-Z][A-Za-z &-]{4,60}),\s*(\d{1,3})",body))):
        extra.update(volume=m[2]);kind=10
    else:return
    if (extra.get("pages")and not _numeric(extra["pages"]))or not (q:=_boundary(m[1])):return
    title,source,_=q
    if (not title_ok(title)or not _balanced(source)or key(title+source)!=key(m[1])
            or not (7<=len(key(title))<=370 and 3<=len(key(source))<=75)
            or not all(extra.get(k)or not r.get(k)for k in ("volume","issue","pages"))):return
    if kind==9:
        if not (re.fullmatch(r"[가-힣]+ [가-힣]+(?:회지|학보)",source) and
                key(before).endswith(source.split()[0]) and tail.startswith(source.split()[1])):return
        source=source.replace(" ","")
    elif not key(title).startswith(key(before)):return
    return kind,dict(title=title,source=source,**extra)


def _footer_doi(row,proof):
    if (not proof["footer"] or proof["style"]!="column" or
            not _num(proof["first"][0]["text"]) or
            not any(re.fullmatch(r"\d+\s+https?://doi\.org/"+re.escape(row["doi"]),
                                 plain(x["text"])) for x in proof["footer"])):return
    proof["unverified_prior_locator"]={"doi":row["doi"]}
    proof["footer_identifier"]=True
    return True


def _compact(flow,proof,v,name):
    if not re.search("[가-힣]",v):return v,[]
    found=[]
    band=proof["first"]+proof["tail"]
    for a,b in zip(band,band[1:]):
        left=re.search("[가-힣]+$",a["text"].rstrip())
        right=re.match("[가-힣]+",b["text"].lstrip())
        if not left or not right:continue
        alpha=left[0];beta=right[0]
        broken=alpha+" "+beta;whole=alpha+beta
        if (v.count(broken)!=1 or len(whole)<3 or len(whole)>16):continue
        pages=[p for p,s in flow.spelling().items()if whole in s]
        source={}
        for n in sorted({proof["first_page"],proof["last_page"]}):
            for channel,units in flow.words(n).items():
                for uid,text in units:
                    if whole in text:
                        source[channel]=(n,uid)
        term=whole
        if (not pages and len(alpha)==1 and len(beta)>3 and beta[-1]in "을를가이의에와과로"):
            term=whole[:-1]
            pages=[p for p,s in flow.spelling().items() if term in s]
        sealed=(proof.get("punctuation") and name=="source" and
                re.fullmatch("[가-힣]{2,7}․[가-힣]{2,6} (?:연구|학보|학회지)",v))
        if ((len(source)>=2 or pages or sealed)and not any(broken in s for s in flow.spelling().values())):
            found.append(dict(field=name,term=term,pages=pages[:3],ocr=source,marked_serial=bool(sealed)))
            v=v.replace(broken,whole)
    return v,found


def _typography(flow,r,fields,proof):
    title,source,notes=_spacing(flow,r,fields["title"],fields["source"],proof)
    body=plain(r["raw"]).replace("*","")
    for name,text in (("title",title),("source",source)):
        if re.search("[가-힣]",text):
            seq=r"\s*".join(re.escape(c) for c in text if not c.isspace())
            form=re.search(seq,body)
            if form and form[0]!=text and len(form[0].split())>=len(text.split()) and key(form[0])==key(text):
                text=form[0];notes.append(dict(field=name,from_raw=text))
            if name=="title" and ","in text:
                bit=text.split(",",1)[0]
                same=re.search(r"\s*".join(re.escape(c)for c in bit if not c.isspace())+r"(?=,)",body)
                if same and len(same[0].split())>len(bit.split()):
                    text=same[0]+text[len(bit):];notes.append(dict(field=name,from_raw=same[0]))
            text,matches=_compact(flow,proof,text,name)
            notes+=matches
        else:
            band=proof["first"]+proof["tail"]
            for a,b in zip(band,band[1:]):
                x=re.search(r"\b([A-Za-z]{3,15})-$",a["text"].strip())
                y=re.match(r"([a-z]{2,9})\b",b["text"].strip())
                if not x or not y:continue
                united=x[1]+y[1];split=x[1]+"-"+y[1]
                if (len(united)<8 or text.count(split)!=1 or not united.isalpha() or
                       any(split.lower() in q.lower() for q in flow.spelling().values())):continue
                existing=[]
                for n,q in flow.spelling().items():
                    for m in re.finditer(r"\b"+united+r"\b",q,re.I):
                        existing.append([n,q[max(0,m.start()-14):m.end()+14]])
                if existing:
                    text=text.replace(split,united)
                    proof.setdefault("word_folds",[]).append(dict(split=split,term=united,examples=existing[:2]))
        if key(fields[name])!=key(text):raise ValueError("unexpected printed spelling")
        fields[name]=text
    return notes

