"""Secondary parse from physical lines bounded by stable authors and explicit locators."""
import re

from printed.reference_pages import key, plain


NAMES=("serial_repeat_glyph","serial_foreign_ocr_token","serial_encoded_relation",
       "journal_from_page_and_issue","serial_parent_with_lost_volume","serial_sino_glyph")


def _clean_run(a,b):
    """Return the sole disagreeing run in an otherwise identical text."""
    left=0
    while left<min(len(a),len(b)) and a[left]==b[left]:
        left+=1
    end=0
    while end<min(len(a),len(b))-left and a[-1-end]==b[-1-end]:
        end+=1
    return a[left:len(a)-end],b[left:len(b)-end],left,end


def _reflow(text,base):
    """Use spaces from an OCR reading only for the exact same characters."""
    if key(base)==key(text) and "*" not in base and not re.search(r"[<>{}\ufffd]",base):
        return base
    return text


def _unit(rule,row,x,fields):
    from printed.complete_references import _body, _imprint, _boundary
    body=_body(row,x)
    if not body or not (imprint:=_imprint(body)):
        return
    head,loc,_=imprint
    if not loc.get("volume") or not loc.get("pages") or not (q:=_boundary(head)):
        return
    if any(val and key(val)!=key(loc.get(k)) for k in ("issue","volume","pages")
           for val in (row.get(k),fields.get(k))):
        return
    t,s,_=q
    if (not 9<=len(key(t))<=310 or len(key(s))<3 or re.search(r"(?i)(\bpubmed\b|[|]|[\ufffd]|[\x00-\x07]|"
            r"[,;][ ]*\d+\(\d+\)|\b(?:pp?|vol|no)[.]|\b(?:press|retrieved|published)\b)",t+s)):
        return
    title=plain(fields.get("title") or row["title"])
    source=plain(fields.get("source") or row.get("source"))
    if not source or not title:
        return
    kt,ks=key(t),key(s)
    a,b=key(title),key(source)
    rank=None
    if kt!=a and ks==b:
        u,v,l,r=_clean_run(a,kt)
        if l+r<10:
            return
        if (len(u)==len(v)==1 and re.fullmatch("[가-힣]{2}",u+v)):
            rank=0
        elif (re.fullmatch(r"[a-z]{2,8}|[가-힣][a-z]{2,4}",u)
                and re.fullmatch("[가-힣]{1,3}",v)
                and re.search("[가-힣]{3}",a)):
            rank=1
        elif (u in ("geq","leq","ge","le") and not v and ("≥"in t or "≤"in t)
                and re.search(r"\\(?:geq?|leq?)",str(row["raw"]))):
            rank=2
        elif (len(u)==len(v)<=2 and re.fullmatch("[一-龥가-힣]+",u+v) and re.search("[一-龥]",u+v)):
            rank=5
        else:
            return
        # Local spacing can be preserved when only a glyph inside an uninterrupted word changed.
        if len(u)==len(v)==1 and not re.search(r"[*<>{}\ufffd]",title):
            at=[i for i,ch in enumerate(title)for _ in key(ch)]
            if len(at)==len(a) and key(title[at[l]])==u:
                t=title[:at[l]]+v+title[at[l]+1:]
    elif kt==a and ks!=b:
        u,v,l,r=_clean_run(b,ks)
        if (not u and v and (l+r>=5 or len(b)>=6) and len(v)<=38 and
                not re.search(r"\d",ks) and len(s.split())<=14):
            rank=3
        elif (len(b)>8 and len(ks)>8 and not re.search(r"\d",ks)
              and len(ks)>len(b) and re.fullmatch(r"[a-z ]+",s.lower()) and
              b[0]==ks[0] and b[-5:]==ks[-5:] and len(ks)-len(b)<=3 and b[:2]==ks[:2]):
            # Broken letter groups in the middle of a Latin serial name.
            if not re.search(r"\b[a-z]{1,2}\s+[a-z]{2,6}\s+[a-z]",source,re.I):
                return
            rank=3
        elif (not row.get("volume") and not fields.get("volume") and len(b)>6
              and re.search(r"\d",b) and b.endswith(key(loc["pages"])) and
              ks.startswith(b[:-len(key(loc["pages"]))]) and len(ks)>len(b)):
            rank=4
        elif (re.fullmatch("[一-龥]{2}",u+v) and len(u)==1):
            rank=5
        else:
            return
    else:
        return
    return rank,_reflow(t,title),_reflow(s,source),loc


def from_rows(flow,row,rule,fields):
    from printed.complete_references import _joined, RULES
    if (not rule or not row.get("year") or not row.get("title") or not row.get("authors_raw")
            or not row.get("uid") or len(row["raw"])>800 or rule not in RULES[11:17]+(RULES[67],)
            or not (p:=fields.get("pages") or row.get("pages")) or len(key(p))<3):
        return
    n=row["page"]
    for h,tail,proof in flow.serial_panels(n,row["raw"],p):
        if tail or not 1<=len(h)<=12:
            continue
        x=_joined(h[0]["text"],h[1:])
        q=_unit(rule,row,x,fields)
        if not q:
            continue
        rank,title,source,loc=q
        ct=flow.ocr(n,key(title));cs=flow.ocr(n,key(source))
        full=flow.ocr(n,key(x))
        if not full or not ct or not cs:
            continue
        if rank in (3,4) and (len(cs)<2 or len(ct)<2):
            continue
        if rank==1 and len(ct)<2 and not re.search(r"[a-z]{3,7}[가-힣]",plain(row["raw"])):
            continue
        out=dict(loc,source=source)
        if "title" in fields or key(title)!=key(row["title"]):
            out["title"]=title
        if row.get("container_title") and key(row["container_title"])==key(row.get("source")):
            out["container_title"]=source
        proof.update(ocr=full,title_echo=ct,source_echo=cs,full_text=x,mode="second_serial_reading",
                     base_rule=rule,original_fields=fields)
        return NAMES[rank],out,proof


def following_leaf(flow,rows,index,fields):
    """A merged OCR unit may point at the preceding leaf. Require both neighbours."""
    if not fields.get("title") or index==0 or index+1>=len(rows):
        return
    selected=rows[index]
    n=selected["page"]
    if n>=flow.count:
        return
    text=key(selected["raw"])
    if len(text)<36 or text in flow.at(n)["stream"] or not flow.ocr(n,text):
        return
    before,after=rows[index-1],rows[index+1]
    if not all(r.get("page") in (n,n+1) for r in (before,after)):
        return
    q=[key(r.get("raw")) for r in (before,selected,after)]
    if not all(len(t)>28 for t in q) or len(set(q))!=3:
        return
    hits=[flow.locate(n+1,t)for t in q]
    if not all(hits) or len({v[0]for v in hits})!=1 or any(a[3:]!=(0,0) for a in hits):
        return
    if any(b[1]!=a[2]+1 for a,b in zip(hits,hits[1:])):
        return
    if any(v and key(v) not in text for k,v in fields.items() if k in ("title","source","year")):
        return
    c,i,j=hits[1][:3]
    region=flow.column(n+1,c)[0][i:j+1]
    if len(region)>9 or not (readings:=flow.ocr(n+1,text)):
        return
    if len(readings)<2 and not all(v.get("page")==n+1 for v in [before,after]):
        return
    return dict(page=n+1,column=c,rows=region,mode="adjacent_page",ocr=readings,
                full_text=plain(selected["raw"]),style="adjacent_page",last_page=n+1,prior_page=n,
                neighbors=[dict(uid=v.get("uid"),page=v.get("page"),where=u)
                           for v,u in zip((before,after),(hits[0],hits[2]))])

