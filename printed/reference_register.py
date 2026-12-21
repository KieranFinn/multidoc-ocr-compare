"""Confirm complete printed reference panels containing damaged OCR.

The same ordered characters must occur in the PDF and in saved OCR. Only use
the old structure to identify an interval by its two ends and a field grammar.
"""
import re
from printed.reference_pages import key,plain

NAMES=("printed_serial_title_run","printed_serial_divider","printed_heading_and_source",
       "quoted_heading_with_page_number","printed_report_and_imprint","printed_document_heading",
       "repeated_title_and_locator","recovered_numbered_heading","report_run_before_series")


def _linegroup(block):
    if not block:return False
    size=block[0]["size"]
    if len(block)==1:return 5<size<15
    # In a hanging list the first text starts at the margin. First-line indents
    # are also possible. Never cross a second return to either outer margin.
    return (5<size<15 and abs(block[1]["box"][0]-block[0]["box"][0])>.55*size
            and all(abs(t["size"]-size)<.75 and
                    abs(t["box"][0]-block[1]["box"][0])<.60*size and
                    .66*size<t["baseline"]-q["baseline"]<3.1*size for q,t in zip(block,block[1:])))


def _scope(flow,n,original):
    if len(original)<22 or not 1<=n<=flow.count:return
    values=[]
    for c,rows in enumerate(flow.at(n)["columns"]):
        for i,r in enumerate(rows):
            if not key(r["text"]).startswith(original[:8]):continue
            for j in range(i+1,min(len(rows),i+10)+1):
                if not key(rows[j-1]["text"]).endswith(original[-8:]):continue
                band=rows[i:j]
                if not _linegroup(band):continue
                p=key("".join(t["text"]for t in band))
                where=flow.locate(n,p)
                if where!=(c,i,j-1,0,0) and not (where is None and p==original):continue
                votes=flow.ocr(n,p)
                if not votes:continue
                values.append((band,p,{"page":n,"rows":band,"column":c,"ocr":votes,"mode":"bounded_printed_entry"}))
    if len(values)==1 and flow.locate(n,values[0][1]):return values[0]
    if len(values)>1 and all(v[1]==original and len(v[2]['ocr'])>=2 for v in values):
        values[0][2]["same_text_elsewhere"]=[v[0] for v in values[1:]]
        return values[0]


def _offsets(text):
    t=plain(text)
    coords=[i for i,ch in enumerate(t)for _ in key(ch)]
    return t,coords


def _replace_inside(text,printed):
    """Keep punctuation and word division around isolated typesetting errors."""
    from printed.complete_references import _closed_run
    before=key(text)
    if before==printed:return text
    s,at=_offsets(text)
    if len(at)!=len(before)or not printed:return
    if len(before)==len(printed):
        wrong=[i for i,(u,v)in enumerate(zip(before,printed)) if u!=v]
        if len(wrong)>4:return
        chars=list(s)
        for i in wrong:
            if (not re.fullmatch("[가-힣a-z]",printed[i])or before[i].isdigit()
                    or len(key(chars[at[i]]))!=1):return
            chars[at[i]]=printed[i]
        return "".join(chars)
    changed=_closed_run(before,printed)
    if not changed:return
    x,y=changed
    if max(len(x),len(y))>4 or not y:return
    if not re.fullmatch("[가-힣a-z]+",y):return
    start=next((i for i,(u,v)in enumerate(zip(before,printed))if u!=v),len(before))
    if not start or start+len(x)>=len(before):return
    if x and re.search(r"[^a-zA-Z가-힣\u3400-\u9fff0-9 ]",s[at[start]:at[start+len(x)-1]+1]):return
    if not x and y not in "fil" and len(y)!=1:return
    a=at[start];b=at[start+len(x)-1]+1 if x else a
    result=s[:a]+y+s[b:]
    if key(result)==printed:return result


def _corrected_areas(raw,p,title,source):
    """Find title and source in the old string without admitting an uncertain outer edge."""
    a=key(title);b=key(source)
    if len(a)<6 or len(b)<2 or raw.count(a)!=1 or raw.count(a+b)!=1:return
    x=raw.index(a+b);y=x+len(a+b)
    if x<3 or not p.startswith(raw[:x])or not p.endswith(raw[y:]):return
    center=p[x:len(p)-len(raw[y:])]
    if center.endswith(b):
        t=_replace_inside(title,center[:-len(b)])
        if t:return t,source
    elif center.startswith(a):
        s=_replace_inside(source,center[len(a):])
        if s:return title,s
    elif (len(b)>=4 and len(a)>=10 and center[-len(b):].startswith(b[:2]) and
            center[:-len(b)].endswith(a[-5:]) and center[-2:]==b[-2:]):
        t=_replace_inside(title,center[:-len(b)])
        s=_replace_inside(source,center[-len(b):])
        if t and s:return t,s


def read_head(flow,row,base,fields):
    from printed.complete_references import _joined,_internal,title_ok,_balanced
    old=key(row["raw"]);n=row["page"]
    if (row.get("style")not in ("authoryear","numbered") or not row.get("year")or not fields or
            not base or not fields.get("title")or not fields.get("source")):return
    seen=_scope(flow,n,old)
    if not seen:return
    band,p,proof=seen
    text=_joined(band[0]["text"],band[1:])
    if key(text)!=p:return
    title,source=fields["title"],fields["source"]
    # Avoid consuming a city, the lead-in to another citation or an incomplete source.
    if (re.search(r"(?i)\b(?:press|publishers?)$",source)and
                re.search(r", [A-Z][a-z]{3,16}$",title)):return
    if re.search(r"(?i)\b(?:doi|www)\b|https?://|[\ufffd\x00]",title):return
    patch=dict(fields)
    area=_corrected_areas(old,p,title,source)
    continuation=None
    if base=="city_after_title" and area is None:
        m=re.fullmatch(r"(.{10,120}:)\s+(\([^()]*\))",title)
        if m and all(key(x) in p for x in (m[1],m[2],source)):
            tail=r"\.\s+"+re.escape(source)+r"\.?$"
            a=re.search(re.escape(m[1])+r" ([A-Za-z '\-]{4,90}) "+re.escape(m[2])+tail,text)
            if a and len(proof['ocr'])>=2:
                continuation=(m[1]+" "+a[1]+" "+m[2],source)
    if continuation:
        t,s=continuation
    elif area:
        t,s=area
    else:
        again=_internal(dict(row,raw=text))
        if not again or not again[1].get("source") or not again[1].get("title"):return
        t,s=again[1]["title"],again[1]["source"]
        if key(t+s)not in p or not key(t)or not key(s):return
        if any(key(again[1].get(k))!=key(fields.get(k))for k in ("volume","issue","pages")):return
    if not title_ok(t)or not _balanced(t) or key(t+s) not in p:return
    if any(row.get(k)and key(row[k])!=key(fields[k])for k in ("volume","pages","issue")if k in fields):return
    if key(row.get("year"))not in p[:p.index(key(t+s))]:
        if (base!="nested_title_quotes"or not key(s).endswith(key(row["year"]))
                or re.search(r"\d{4}",t)or ","not in s):return
    if len(proof["ocr"])==1:
        # A complete secondary reading plus a localized second witness
        # for the corrected part. Never use a close spelling as a vote.
        for term,orig in ((t,title),(s,source)):
            if key(term)==key(orig):continue
            proof.setdefault("alternate_witness",{})[term]=flow.ocr(n,key(term))
            if len(proof["alternate_witness"][term])<2:return
        if not proof.get("alternate_witness"):return
    if continuation:
        idx=8
    elif proof.get("same_text_elsewhere"):
        if (not fields.get("volume") or not row.get("pages") or len(key(title))<28):return
        idx=6
    elif row["style"]=="numbered":
        if not row.get("pages") or not fields.get("volume")or not re.match(r"^\d+[.)]\s",text):return
        idx=7
    elif key(t)==key(title)and key(s)==key(source):
        return
    elif key(s)!=key(source) and key(t)==key(title) and base!="city_after_title":
        idx=5
    elif base=="explicit_title_before_imprint":
        if not ("“"in t and "”"in t and re.search(r"\bVol[.]?\s*\d+",s,re.I)):return
        idx=3
    elif base in ("city_after_title","title_before_press"):
        if not re.search(r"[A-Za-z]\s*[:,]\s*[A-Za-z]",s)or not _balanced(t):return
        idx=4
    elif base in ("marked_title_before_link","headline_before_url","comma_before_edition_date",
                  "bracketed_journal_delimiter","nested_title_quotes","academic_title_before_degree"):
        idx=2
    elif fields.get("volume")and (row.get("pages") or fields.get("pages")):
        idx=0 if key(row.get('title'))in key(title) else 1
    else:return
    if len(key(t))<8 or len(key(s))<2:return
    t=_words(t,band)
    s=_words(s,band)
    if not t or not s or key(t+s)not in p:return
    patch.update(title=t,source=s)
    for k in ("publisher","container_title"):
        if k in fields and key(fields[k])==key(source):patch[k]=s
    proof.update(full_text=text,base_rule=base,attestation="printed_title_imprint_and_two_readings",
                 printed_title=t,printed_source=s)
    return NAMES[idx],patch,proof



def _words(field,band):
    """Use printed word breaks inside lines, preserve unambiguous OCR spacing across wraps."""
    raw,order=_offsets(field)
    if len(order)!=len(key(field))or len(order)<2 or re.search("(?i)https?://",field):return field
    s,coords=_offsets(" ".join(t["text"]for t in band))
    needle=key(field)
    if key(s).count(needle)!=1 or len(coords)!=len(key(s)):return field
    start=key(s).index(needle)
    edges=set();length=0
    for r in band:
        length+=len(key(r["text"]));edges.add(length-start)
    out=[raw[:order[0]+1]]
    for i,(a,b) in enumerate(zip(order,order[1:]),1):
        old=raw[a+1:b];u,v=coords[start+i-1:start+i+1]
        printed=s[u+1:v]
        if i not in edges and ((not old.strip() and not printed.strip()) or
             old.strip()==printed.strip()=="-" and not printed.endswith(" ")):
            if (not re.search("[가-힣]",raw[a]+raw[b]) or
                  (s.count(" ")>len(s)/6.8 and not printed)or old.strip()=="-"):old=printed
        elif i in edges and not old and re.fullmatch("[a-z][A-Z]",raw[a]+raw[b]):
            old=" "
        out.append(old+raw[b])
    out.append(raw[order[-1]+1:])
    t="".join(out)
    return t if key(t)==needle else field

