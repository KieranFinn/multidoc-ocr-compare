"""Reference fragments split at a printed page end, or by a floating folio."""
import re
from printed.reference_register import _linegroup
from printed.reference_pages import key,plain

NAMES=("indented_locator_after_folio","author_list_continues_at_top","carried_title_after_single_line",
       "carried_degree_after_title","author_year_inside_numbered_region","next_leaf_instead_of_page_origin",
       "title_inside_running_folio","running_folio_before_imprint")


def _aligned(tail,size):
    return (bool(tail)and all(abs(x["size"]-size)<1 for x in tail)and
         all(abs(q["box"][0]-tail[0]["box"][0])<.75*size and
             .64*size<q["baseline"]-p["baseline"]<2.6*size for p,q in zip(tail,tail[1:])))


def _interval(flow,n,s):
    if len(s)<46 or n>=flow.count:return
    if not (x:=flow.locate(n,s[:15]))or x[3]:return
    if not(y:=flow.locate(n+1,s[-15:]))or y[4]or y[0] or y[2]>10:return
    a=flow.at(n);b=flow.at(n+1)
    h=a["columns"][x[0]][x[1]:]
    t=b["columns"][0][:y[2]+1]
    if len(h)>11 or h[0]["baseline"]<a["height"]*.58:return
    if x[0]<len(a["columns"])-1 and not(h[0]["box"][2]>a["width"]*.66 and
            all(v["baseline"]<h[0]["baseline"]for v in a["columns"][-1])):return
    size=h[0]["size"];footer=[]
    if len(h)>1 and h[-1]["baseline"]>.87*a["height"]and (
           key(h[-1]["text"]).isdigit() or h[-1]["size"]<.79*size and
           re.search(r"^\s*[0-9]{1,5}\b",h[-1]["text"])):
        footer=[h[-1]];h=h[:-1]
    if (h[-1]["baseline"]<a["height"]*.74 or not _linegroup(h) or
            len(h)>1 and h[0]["box"][0]>=h[1]["box"][0]):return
    head=key("".join(r["text"] for r in h))
    if len(head)<16 or not s.startswith(head):return
    results=[]
    for j in range(min(len(t),3)):
        if j and any(v["baseline"]>b["height"]*.17 for v in t[:j]):continue
        if j and t[j]["baseline"]-t[j-1]["baseline"]<1.75*size:continue
        tail=t[j:]
        if tail[0]["baseline"]>.24*b["height"]:continue
        visible=[]
        for p in tail:
            if visible and abs(p["baseline"]-visible[-1]["baseline"])<.21*size:
                if abs(p["size"]-size)>=.85 or p["box"][0]<visible[-1]["box"][2]-.2*size:break
                visible[-1]=dict(visible[-1],box=[*visible[-1]["box"][:2],*p["box"][2:]])
            else:visible.append(p)
        else:
            if not _aligned(visible,size):
                if not(len(visible)>1 and re.match(r"^https?://",visible[-1]["text"]) and
                   visible[0]["box"][0]-visible[-1]["box"][0]>.8*size and _aligned(visible[:-1],size)):continue
            visible=[]
        if visible:continue
        ending=key("".join(r["text"]for r in tail))
        if len(ending)<4:continue
        fst=flow.ocr(n,head);snd=flow.ocr(n+1,ending)
        if min(len(fst),len(snd))<1 or max(len(fst),len(snd))<2:continue
        if head+ending!=s:
            if not footer:continue
            folio=re.sub(r"^\d+","",key(footer[0]["text"]))
            if len(folio)<10 or not s.startswith(head+folio) or not ending.endswith(s[len(head+folio):]):continue
        if len(b["columns"][0])>y[2]+1:
            after=b["columns"][0][y[2]+1]
            if (tail[0]["box"][0]-after["box"][0]<.56*size
                    and not re.match(r"(?i)^(?:https?://|doi[:.]|www\.)",after["text"])):continue
        results.append(dict(first_page=n,first_column=x[0],first=h,
                            last_page=n+1,last_column=0,tail=tail,style="page",
                            ocr_first=fst,ocr_tail=snd,ignored_top=t[:j],ignored_foot=footer,
                            original_span=head+ending==s,mode="printed_page_interval"))
    if len(results)==1:return results[0]



def _folio(fields,part,year):
    from printed.complete_references import _joined
    head=part["first"];tail=part["tail"]
    if len(tail)!=1 or len(part["ignored_foot"])!=1:return
    a=_joined(head[0]["text"],head[1:]);b=plain(tail[0]["text"])
    if a.endswith(",")and re.match(r"^and [A-Z]",b):
        val=a+" "+b
        m=re.fullmatch(r".+?\b"+re.escape(str(year))+r"[.]\s+(.{8,220})[.]\s+([^:]{2,49}:\s+[^:]{3,59})[.]",val)
        if not m or key(m[2])!=key(fields.get("source"))or not re.search(r"\band [A-Z][A-Za-z -]{3,52}$",m[1]):return
        if not m[1].startswith((fields.get("title")or"-").split(",")[0]):return
        return 7,dict(fields,title=m[1]),val
    m=re.fullmatch(r"[^.]{2,28}[.]\s+"+re.escape(str(year))+r"[.]\s+“\s*(.{6,200})",a)
    g=re.match(r"^([가-힣]{1,7})\.[”]\s*[\U000f0854『]\s*([^』\U000f0855]+)[』\U000f0855]\s*제\s*(\d+)\s*권\s*(\d+)\s*호,\s*(\d+\s*[-–]\s*\d+).?$",b)
    if (m and g and key(g[2])==key(fields.get("source"))and not m[1].endswith(" ")and
        re.search(r"[가-힣]$",m[1])):
        return 6,dict(fields,title=m[1]+g[1],source=g[2],volume=g[3],issue=g[4],pages=g[5]),a+b


def read_span(flow,row,base,fields):
    if (row.get("style")not in ("authoryear","numbered")or not fields.get("source") or not row.get('year')
            or not row.get('authors_raw')or not row.get('title')):return
    n=row["page"];raw=key(row["raw"]);pn=key(row['authors_raw'])
    if not pn or not raw.startswith(pn) or not key(row["year"])in raw[len(pn):len(pn)+6]:return
    off=False
    if not (evidence:=_interval(flow,n,raw)):
        if (base!="serial_comma_in_title" or not row.get("pages") or
                flow.locate(n,raw[:12]) or n+1>=flow.count or
                not (evidence:=_interval(flow,n+1,raw)) or
                not evidence["original_span"]or len(evidence['first'])!=1 or
                not evidence["first_column"]):return
        off=True
    head=key(''.join(r['text']for r in evidence['first']))
    patch=dict(fields)
    text=plain(row['raw'])
    if not evidence["original_span"]:
        if off or not (result:=_folio(patch,evidence,row["year"])):return
        idx,patch,text=result
    elif "thesis"in base:
        if not (re.search("[석박]사학위논문",patch["source"]) and
                raw.startswith(pn+key(row["year"])+key(patch["title"]+patch["source"]))):return
        idx=3
    else:
        title=patch.get("title",row["title"])
        if not (len(key(title))>=10 and len(key(patch["source"]))>=3 and
              key(title+patch["source"])in raw and
              patch.get("pages",row.get("pages")) and patch.get("volume",row.get("volume"))):return
        if re.search(r"(?i)https?://|[{}]|\(\d{4}\)\.",title):return
        if row["style"]=="numbered":
            if not re.match("[A-Z][a-z]",text) or "(" + str(row["year"]) + ")" not in text:return
            idx=4
        elif off:idx=5
        elif len(head)<len(pn):idx=1
        elif key(patch["source"]) in head or key(title)in head:idx=0
        elif len(evidence["first"])==1:idx=2
        else:return
    if any(row.get(k) and key(row[k])!=key(patch[k])for k in ('volume','issue','pages')if k in patch):return
    evidence.update(base_rule=base,full_text=text,attestation="physical_page_end_and_indented_continuation")
    return NAMES[idx],patch,evidence

