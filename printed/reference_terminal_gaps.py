"""Recover unrepresented works under an existing, printed reference heading.
Check independent row positions, signatures, and earlier OCR pointers, including
a previous multi-entry capture. Only absent physical publications may be added.
"""
import re
from collections import Counter
from copy import deepcopy
from printed.reference_pages import key,plain
from printed import reference_terminal_repairs as rt
from printed import reference_closing as closing

NAMES=("closing_lost_book","closing_lost_place_book","closing_lost_han_book",
       "closing_lost_han_edition","closing_lost_han_no_house","closing_lost_degree",
       "closing_lost_survey","closing_lost_proceedings","closing_lost_first_number",
       "closing_distinct_same_author_year","closing_degree_fused_to_pages",
       "closing_report_fused_to_pages","closing_marked_same_source","closing_marked_same_author",
       "closing_bare_second_journal","closing_bare_before_article","closing_before_foreign_section")

def _entries(a):
    return [(i,r,key(r.get("raw")),key(r.get("title")),key(r.get("authors_raw")),r.get("year"),
          key((r.get("printed_structure")or{}).get("full_text")))for i,r in enumerate(a)]

def _known(f,n,c,items):
    seen=[]
    for i,r,raw,t,h,y,b in items:
        if not (r.get("page")==n and t and h and y and t in raw and h in raw and y in raw):continue
        spot=f.locate(n,raw)
        if not spot or spot[0]!=c or spot[3:]!=(0,0):continue
        seen.append((i,spot[1],spot[2]))
    return seen

def _available(f,p,x,items):
    a=key(x["authors_raw"]);t=key(x["title"]);y=x["year"];whole=key(p['full_text'])
    w=key(x.get("publisher")or x.get("source"))
    conjoined=[]
    for idx,r,raw,old,h,year,stamp in items:
        if not raw:continue
        if whole==raw or stamp==whole or old==t or (len(t)>=10 and t in stamp):return
        if (len(raw)>=8 and (whole.startswith(raw)or whole.endswith(raw)))or (h==a and old and old in t):return
        if whole in raw:
            if (not closing._eligible(r)or r.get("num")or r.get("page")!=p["page"]or
                p["start_uid"]!=r["uid"]or not old or not h or raw.count(whole)!=1):return
            conjoined.append((idx,r,raw,old,h))
            continue
        if (a+t in raw or a+t in stamp or t in raw and len(t)>=8 or
            a in raw and t in raw or (a==h and y in raw and w and w in raw)
            or a+t[:8]in raw or w and w+y in raw and r.get("uid")==p["start_uid"] and raw[:2]==a[:2]):return
        if (h==a or a in raw)and (y==year or y in raw):
            if (not h==a or not old or y!=year or p["form"]!="quoted"or not p.get("marked_source")
                 or not x.get("issue")or not x.get("publisher")or r.get("page")!=p["page"]
                 or r.get("uid")==p["start_uid"]or not raw.startswith(a+old)or not raw.endswith(y)
                 or len(old)<9 or len(t)<9 or old[:6]==t[:6]or old[-6:]==t[-6:]):return
            pos=f.locate(p["page"],raw)
            if not pos or pos[3:]!=(0,0)or pos[0]!=p["column"]or pos[1]<=p["at"]+len(p["rows"]):return
            if len(f.ocr(p['page'],raw))<2:return
            p["distinct_work"]=dict(slot=idx+1,position=pos,uid=r["uid"],raw=r["raw"],title=r["title"])
        if (year==y and (old and len(t)>6 and (old[:6]==t[:6]or old[-6:]==t[-6:])or
             r.get("uid")==p["start_uid"]and w and raw.endswith(w+y)and r.get("page")==p['page']
             and (len(raw)==len(whole)and len(h)==len(a)or raw.startswith(a)))):
            located=f.locate(p["page"],raw)
            if not (located and located[3:]==(0,0)and located[0]==p["column"]and
                    (located[2]<p["at"]or p["at"]+len(p["rows"])<=located[1])):return
    if len(conjoined)>1:return
    if conjoined:
        if p.get("distinct_work"):return
        return _in_capture(f,p,x,*conjoined[0])
    return _absent(f,p,x)

def _absent(f,p,x):
    n=p["page"];c=p["column"];rows=p["rows"];i=p["at"];case=p["form"]
    prev=f.at(n)["columns"][c][i-1]["text"] if i else ""
    if case=="book"and key(prev)in ("단행본","도서","서적","국내단행본"):
        if not p.get("marked_title")or not x.get("publisher")or len(key(x["title"]))<5:return
        p["book_heading"]=prev
        # The publisher statement supplies the entire publication source.
        x["source"]=x.pop("publisher")
        return 1 if p.get("imprint_after_place")else 0
    if case in ("han_book","han_title_only"):
        if (len(p["left_peers"])<4 or len(rows)!=1 or len(p["ocr"])<3
            or not re.fullmatch(r"[一-龥]{3,6}",x["authors_raw"])or len(key(x['title']))<4):return
        col=f.at(n)["columns"][c]
        peers=[j for j in p["left_peers"] if re.match(r"^[一-龥]{2,6}\s*[,，]",plain(col[j]["text"]))
               and re.search(r"[,，]\s*(?:18|19|20)\d{2}\s*[.]?$",plain(col[j]["text"]))]
        if len(peers)<4:return
        p["han_peer_indices"]=peers
        if case=="han_title_only":
            if (i-1 not in peers or i+1 not in peers or not re.search(r"\([一-龥]{2,8}\)$",x["title"])
                or key(x["authors_raw"]+x["title"]+x["year"])!=key(p["full_text"])):return
            p["only_author_title_year"]=True
            return 4
        if not x.get("source"):return
        if re.search(r"(?:[IVX]+|第[0-9]+版)$",x["title"]):return 3
        return 2
    if case=="bare"and p.get("degree_clause")and len(rows)>=2 and len(key(x["title"]))>=15:
        return 5
    if case=="quoted"and p.get("marked_title"):
        if (re.fullmatch(r"[A-Z]{3,10}",x.get("source",""))and len(key(x["title"]))>=12
                 and len(p["ocr"])>=3 and not p.get("marked_source")):return 6
        if (p.get("marked_source")and p.get("separate_note")and len(rows)>=2 and
               re.search(r"(?:포럼|세미나|학술대회|심포지엄|학술발표회|국제회의)$",x["source"])):return 7
        if (p.get("marked_source")and x.get("issue")and p.get("printed_number_label")and
            x.get("publisher")and len(rows)>=2 and len(key(x["title"]))>=10):
            return 9 if p.get("distinct_work")else 8

def _in_capture(f,p,x,idx,r,raw,old,h):
    full=key(p["full_text"]);n=p["page"];c=p["column"];i=p["at"];rows=p["rows"]
    title=key(x["title"]);author=key(x["authors_raw"]);y=x["year"];col=f.at(n)["columns"][c]
    if old in full or title in old or not r.get("year"):return
    p["captured_by"]=dict(slot=idx+1,raw=r["raw"],uid=r["uid"],title=r["title"])
    if raw.endswith(full):
        prior=raw[:-len(full)]
        if (not prior.startswith(h)or old not in prior or not re.search(r"(?:18|19|20)\d\d",prior)or i==0 or len(p["ocr"])<3):return
        j=max((j for j in p["left_peers"]if j<i),default=None)
        if j is None or i-j>5:return
        prev=key(" ".join(t["text"]for t in col[j:i]))
        if old not in prev or not prev.endswith(prior[prior.index(old):])or f.locate(n,prev)!=(c,j,i-1,0,0):return
        if prev!=prior and not (len(prev)==len(prior)and p["form"]=="quoted"and
                         re.fullmatch("[A-Z]{3,10}",x.get("source",""))and old in prev):return
        p["captured_by"].update(rows=col[j:i],location=[n,c,j,i-1])
        if r.get("pages")and key(r["pages"])in prev and len(rows)>=2 and p.get("marked_title"):
            if p.get("degree_clause"):return 10
            if re.fullmatch("[A-Z]{3,10}",x.get("source","")):return 11
        if p.get("marked_source")and p.get("unlabeled_locator")and len(title)>=10:
            if (x["year"]in prev and key(x["source"])in prev and h!=author):return 12
            if (author==h and y not in prev and r.get("year")==y):return 13
        if (p["form"]=="bare"and x.get("issue")and x.get("volume")and x.get("publisher")
             and p.get("printed_number_label")and h!=author and y not in prev and r.get("year")==y):return 14
    if raw.startswith(full):
        rest=raw[len(full):]
        if old not in rest or key(r.get("authors_raw"))+y!=full or not x.get("source"):return
        j=i+len(rows)
        if j>=len(col):return
        after=col[j]
        if (abs(after["size"]-rows[0]["size"])>.8 or abs(after["box"][0]-rows[0]["box"][0])>3.0
            or not .8*after['size']<after['baseline']-rows[-1]['baseline']<3.5*after['size']
            or not rest.startswith(key(after['text']))or len(f.ocr(n,key(after["text"])))<2):return
        p["captured_by"].update(following=after)
        if (p["form"]=="bare"and r.get("year")in rest and key(r.get("source"))in rest and
             x["source"].endswith(("연구원","연구소","위원회"))and len(title)>=12):return 15
        if (p.get("marked_title")and x.get("issue")==r.get("issue")and r.get('year')==y and
            re.match(r"^[A-Z][.]",col[j]['text'])and old in key(col[j]['text'])
            and re.search("[가-힣]",x["title"])and not re.search("[가-힣]",r["title"])):return 16

def _offers(f,a):
    items=_entries(a);cache={};out=[]
    for x,p in rt.packets(f,a):
        if p.get("tail")or not p.get("rows")or len(p["ocr"])<2 or len(p["left_peers"])<2:continue
        n=p["page"];c=p["column"]
        if (n,c)not in cache:cache[n,c]=_known(f,n,c,items)
        anchors=cache[n,c]
        if len(anchors)<2:continue
        k=_available(f,p,x,items)
        if k is None:continue
        p.update(expected=x,heading=x["authors_raw"],vacant=True,independent_positions=anchors[:5])
        row=dict(num=None,style="authoryear",raw=p["full_text"],page=n,uid=p["start_uid"],box=list(p["start_box"]),
               source=None,et_al=False,lang="ko",grammar="quoted"if p.get("marked_title")else"noquote",layout=None,
               volume=None,issue=None,pages=None,doi=None,publisher=None,container_title=None,editor=None,notice_no=None,
               confidence=dict(level="mid",source="printed_author_date"))
        row.update(x)
        out.append((NAMES[k],row,p))
    same=Counter((key(x['authors_raw']),key(x['title']),x['year'])for _,x,p in out)
    return [(rule,x,p)for rule,x,p in out if same[key(x['authors_raw']),key(x['title']),x['year']]==1]

def route(f,a):
    if not getattr(f,"read_units",None)or not any(closing._eligible(r)for r in a):return []
    if not hasattr(f,"absent_from_closing"):f.absent_from_closing={}
    token=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("num"),r.get("raw"),
        tuple(repr(r.get(k))for k in closing._FIELDS),str((r.get("printed_structure")or{}).get("full_text")),
        bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in a)
    if token not in f.absent_from_closing:f.absent_from_closing[token]=_offers(f,a)
    return f.absent_from_closing[token]

