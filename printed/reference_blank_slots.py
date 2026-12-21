"""Locate an unfilled title at its existing physical position.
A repeated OCR representation of one DOI is not a second physical work.
"""
from collections import Counter,defaultdict
from copy import deepcopy
import re
from printed.reference_pages import plain,key
from printed.reference_sequence import _provenance
from printed import reference_date_rows as page_rows
from printed import reference_terminal_rows as band
from printed import reference_closing as base
from printed import reference_blank_labels as short
from printed import reference_blank_imprints as publication
from printed import reference_blank_cross as cross
NAMES=short.NAMES+publication.NAMES+cross.NAMES

def _eligible(r):
    return (base._eligible(r)and not r.get("title")and r.get("year")and not r.get("num")and
        11<=len(r['raw'])<1100 and not any(r.get(k)for k in ("editor","notice_no")))

def _slot(f,r,scope):
    (start,b,j,label),end=scope;n=r["page"];s=key(r["raw"])
    if not start<=n<=end or not (pos:=f.locate(n,s)):return
    c,h,t,l,u=pos
    if l or u or t-h>7 or (n,c,h)<=(start,b,j):return
    pg=f.at(n);col=pg["columns"][c];group=col[h:t+1]
    size=group[0]["size"]
    if not (5.7<size<15.9 and .06*pg["height"]<group[0]["baseline"] and
               group[-1]['baseline']<.95*pg["height"]):return
    if any(not .58*size<z["baseline"]-q["baseline"]<3.25*size for q,z in zip(group,group[1:])):return
    peers=page_rows._neighbours(col,h,len(group),size)
    if not peers:return
    votes=f.ocr(n,s)
    if len(votes)<2 or sum(r["uid"]in x for x in votes.values())<2:return
    value=plain(" ".join(v["text"]for v in group))
    if (key(value)!=s or re.search(r"[\ufffd]|(?:게재|논문|원고)\s*(?:접수|승인|투고)|^[_◆▪▶]",value)):return
    full,joins=band._letter_breaks(f,value,n,n,group)
    p=dict(page=n,column=c,at=h,rows=group,ocr=votes,full_text=full,mode="empty_title",
        heading_section=dict(page=start,column=b,at=j,row=f.at(start)["columns"][b][j]),year=r["year"],
        left_peers=peers,neighbor=col[min(peers,key=lambda k:abs(k-h))],heading=r.get("authors_raw"))
    if not (w:=_provenance(f,n,p))or w[0]!=r["uid"]:return
    if joins:p["line_folds"]=joins
    return p

def _identical_slot(a,locations,i,r,p):
    if len(locations)==1:return True
    # Prefer the representation with its original typographic tags. Require
    # both locations to have the identical OCR pointer, DOI and unfilled title.
    if (len(locations)!=2 or not r.get("doi")or not r.get("pages")or "<sub>"not in r["raw"]):return
    j=next(j for j in locations if j!=i)
    v=a[j]
    if (not _eligible(v)or "<sub>"in v["raw"]or key(r["raw"])!=key(v["raw"])or
        any(r.get(k)!=v.get(k)for k in ("page","uid","pages","authors_raw","doi","year","volume","issue"))):return
    p["same_physical_edition"]=dict(slot=j+1,uid=v["uid"],raw=v["raw"])
    return True

def _interpret(f,a):
    scope=page_rows.section(f,a)
    if not scope:return {}
    positions=defaultdict(list);books=defaultdict(list);out={}
    for j,r in enumerate(a):
        if r.get("raw"):positions[key(r["raw"])].append(j)
        if r.get("title"):books[key(r["title"])].append(r)
    for i,r in enumerate(a):
        if not _eligible(r):continue
        offer=cross.propose(f,r,scope,i,a)
        if offer:
            out[i]=offer
            continue
        if not (p:=_slot(f,r,scope)):continue
        if not _identical_slot(a,positions[key(r["raw"])],i,r,p):continue
        v=short.propose(r,p)or publication.propose(r,p)
        if not v:continue
        rule,x=v
        if not x.get("title"):continue
        now=dict(r,**x)
        if not p.get("heading"):p["heading"]=now["authors_raw"]
        if x.get("year"):p.update(original_year=p["year"],year=x["year"])
        if any(t.get("year")==now.get("year")and
               (t.get("page")==r["page"]or key(t.get("authors_raw"))==key(now["authors_raw"]))for t in books[key(x["title"])]):continue
        if any(key(now[k])not in key(p["full_text"])for k in base._FIELDS if now.get(k)):continue
        if "authors"in x and any(not key(t)or key(t)not in key(now["authors_raw"])for t in x["authors"]):continue
        out[i]=(rule,x,p)
    def sig(i,v):
        old=a[i];x=v[1]
        return (old.get("page"),key(x["title"]),key(x.get("authors_raw",old.get("authors_raw"))),x.get("year",old.get("year")))
    repeats=Counter(sig(i,v)for i,v in out.items())
    return {i:v for i,v in out.items()if repeats[sig(i,v)]==1}

def route(f,a):
    if not getattr(f,"read_units",None)or not any(_eligible(r)for r in a):return {}
    if not hasattr(f,"empty_title_paths"):f.empty_title_paths={}
    token=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
          tuple(repr(r.get(k))for k in base._FIELDS+("authors","layout","grammar")),bool(r.get("printed_structure")),
          bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in a)
    if token not in f.empty_title_paths:f.empty_title_paths[token]=_interpret(f,a)
    return f.empty_title_paths[token]

