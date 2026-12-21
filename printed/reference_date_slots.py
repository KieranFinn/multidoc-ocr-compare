"""Fill only empty author-date positions supported by separate physical,
OCR and bibliographic evidence. Never renumber or reuse an earlier slot."""
from copy import deepcopy
import re
from collections import Counter
from printed.reference_pages import key,plain
from printed import reference_dates as rd
from printed import reference_date_rows as paper
from printed import reference_publications as pub

NAMES=("date_new_hanging_page","date_new_hanging_column","date_new_journal_quoted",
       "date_new_journal_marked","date_new_journal","date_new_press_range",
       "date_new_degree","date_new_city_book","date_new_press","date_new_notice",
       "date_new_chapter","date_new_publisher","date_new_doi","date_new_website",
       "date_new_single","date_new_article","date_new_group","date_new_month",
       "date_new_quoted_subtitle","date_new_bilingual","date_new_meeting","date_new_issuing_series",
       "date_byline_before_turn")

def oldkeys(items):
    for i,r in enumerate(items):
        raw=key(r.get("raw"));mark=r.get("printed_structure")or{}
        if not raw:continue
        yield i,r.get("page"),raw,key(r.get("title")),key(r.get("source")),key(r.get("authors_raw")),key(mark.get("full_text"))

def _overlap(entries,p):
    """Find occupied positions. Require disjoint stored text and byline/date slots."""
    whole=key(p["full_text"]);year=p["year"];by=key(p["byline"]);body=key(p["rest"])
    for i,n,r,t,s,h,b in entries:
        if (whole in r or whole==b or (len(r)>13 and r in whole)
              or (h and by.endswith(h) and len(h)>=4 and r.startswith(h+year+body[:13]))
              or len(t)>=10 and t in whole and t not in s or s and t and len(s+t)>14 and t+s in whole
              or year in r and (by+year in r or by in r or h==by or len(s)>11 and s in body and len(by)>=3 and h[:3]==by[:3])
              or body in r or (len(r)>15 and (r[:18]==whole[:18] or r[-20:]==whole[-20:]))
              or (len(r)>24 and r[:9]==whole[:9] and r[-8:]==whole[-8:])):return True
    return False

def _late(entries,p,x):
    a=key(x["authors_raw"]);s=key(x.get("source"));t=key(x["title"]);loc=key(x.get('pages'));year=x["year"][:4]
    for i,n,r,old,src,h,b in entries:
        if (old==t and year in r or len(t)>=8 and t in r and year in r or
            x.get("doi")and key(x["doi"])in r or x.get("notice_no")and key(x['notice_no'])in r):return True
        if n not in (p["page"]-1,p["page"],p["page"]+1)or year not in r:continue
        if (loc and loc in r and s in r or not loc and s and s in r and a[:2]in r or
            old and len(t)>=8 and len(old)>=8 and (old[:7]==t[:7]or t[-8:]==old[-8:]) and
                 (h[:3]==a[:3]or src and src==s and not loc or loc and loc in r)
              or h and len(h)>=4 and a[:4]==h[:4] and len(a)==len(h)):return True
    return False

def _word(f,p,v,k):
    """Between two line-final Hangul syllables ask the attested units for spacing.
    Do not rewrite ordinary intra-line spelling, punctuation or morphology.
    """
    if not rd._KOREAN.search(v):return v
    parts=[]
    for n,rows,ch in ((p["page"],p.get("rows")or p.get("first"),p.get("ocr")or p.get("ocr_first")),
                       (p.get("last_page"),p.get("tail"),p.get("ocr_tail"))):
        if not rows:continue
        parts.extend([(n,t["text"],ch)for t in rows])
    for (n,a,c),(m,b,d) in zip(parts,parts[1:]):
        l=re.search(r"([가-힣]{1,8})\s*$",a);r=re.match(r"\s*([가-힣]{1,8})",b)
        if not l or not r:continue
        broken=l[1]+" "+r[1];joined=l[1]+r[1]
        if v.count(broken)!=1 or key(p["full_text"]).count(key(v))!=1:continue
        support={}
        if n==m:
            for channel,readings in f.words(n).items():
                for uid,z in readings:
                    if uid not in c.get(channel,())or joined not in z:continue
                    stream=key(z);target=key(v)
                    if stream.count(target)!=1:continue
                    ptr=stream.index(target)+len(key(v[:v.index(broken)]))
                    slots=[i for i,w in enumerate(z) if w.isalnum()]
                    if len(slots)!=len(stream)or z[slots[ptr]:slots[ptr]+len(joined)]!=joined:continue
                    support[channel]=uid;break
        if len(support)==1 and len(joined)>=3:
            if example:=next(((page,j)for page,text in f.spelling().items()if (j:=text.find(joined))>=0),None):
                support["same_document"]=list(example)
        if len(support)>=2:
            p.setdefault("hangul_wraps",[]).append(dict(field=k,old=broken,new=joined,units=support))
            v=v.replace(broken,joined,1)
    return v

def _occurrence(x):
    return key(x.get("authors_raw"))+key(x["year"])+key(x["title"])
def _class(p,x):
    kind=p["form"]
    if p.get("tail"):return 0 if p["page"]!=p["last_page"]else 1
    if x.get("doi"):return 12
    if kind=="period"and pub._ORG.search(x["authors_raw"]):return 16
    if kind=="marked"and x.get("publisher"):return 11
    return {"quoted":2,"marked":3,"period":4,"press_range":5,"degree":6,"book":7,"press":8,"notice":9,
            "chapter":10,"official":16,"web":13,"single":14,"article":15,"month":17,"subtitle":18,
            "bilingual":19,"meeting":20,"issuing_series":21}.get(kind)

def _candidate(f,p,items):
    by=key(p["byline"]);n=p["page"];first=p.get("first")or p["rows"]
    if (len(by)<2 or len(p["left_peers"])<1 or _overlap(items,p) or
        len(p["left_peers"])<2 and (len(first)<3 or len(p.get("ocr",{}))<3)):return
    if not (where:=paper._provenance(f,n,p)):return
    p=deepcopy(p)
    if not (x:=pub.parse(p)) or _late(items,p,x) or (idx:=_class(p,x)) is None:return
    if p.get("tail")and not (x.get("pages")or x.get("doi")or p['form']in ('degree','book')):return
    if p["form"]=="web":
        url=p["access_locator"];letters=key(url)
        if len(f.ocr(n,letters))<2 or len(letters)<19:return
        if re.search(r"(?:[.#?]$|\bRetrieved\b)",url,re.I):return
    for k in ("title","source","container_title","publisher"):
        if x.get(k):x[k]=_word(f,p,x[k],k)
    p.update(mode="author_date_band",expected=x,heading=x["authors_raw"],vacant=True)
    uid,box=where;row=dict(num=None,style="authoryear",raw=p["full_text"],page=n,
               box=list(box),uid=uid,source=None,et_al=False,lang="ko"if rd._KOREAN.search(x["title"]+x["authors_raw"])else "en",
               grammar="quoted"if p["form"]in("marked","quoted")else"noquote",layout=None,
               volume=None,issue=None,pages=None,doi=None,publisher=None,container_title=None,editor=None,notice_no=None,
               confidence=dict(level="mid",source="printed_author_date"))
    row.update(x)
    return NAMES[idx],row,p

def _offers(f,items):
    rows=paper.entries(f,items)
    if len(rows)<2:return []
    old=list(oldkeys(items));out=[]
    anchors={k[2][:14]for k in old if len(k[2])>=15}
    # Require at least one independent stored position from this section or an
    # entire omitted first page followed by an existing entry on the next page.
    observed=[(v["page"],v["at"])for v in rows if key(v["full_text"])[:14]in anchors]
    for p in rows:
        if (not observed and (len(rows)<4 or p["page"]!=rows[0]["heading_section"]["page"] or
            not any(r.get("page")==p["page"]+1 and r.get("year")and r.get("title") for r in items))):continue
        if (v:=_candidate(f,p,old)):out.append(v)
    repeated=Counter(_occurrence(x)for _,x,p in out)
    return [v for v in out if repeated[_occurrence(v[1])]==1]

def route(f,items):
    if not getattr(f,"read_units",None):return []
    if not hasattr(f,"publication_offers"):f.publication_offers={}
    identity=tuple((y.get("page"),y.get("raw"),y.get("year"),y.get("title"),y.get("source"),
               y.get("authors_raw"),y.get("style"),(y.get("printed_structure")or{}).get("full_text"))for y in items)
    if identity not in f.publication_offers:
        f.publication_offers[identity]=_offers(f,items)
    return f.publication_offers[identity]


def extend(f,items,i,rule,x,proof):
    """An otherwise complete prior recovery started at only the last author.
    Match the same dated row AND the printed next-page tail. Fill byline in place.
    """
    r=items[i]
    if (not proof.get("tail")or not proof.get("first")or not x.get("title") or
        not x.get("source")or not x.get("pages") or r.get("style")!="authoryear"
        or not r.get("authors_raw")or not r.get("year") or "authors"in x):return
    h=key(r["authors_raw"]);y=key(r["year"]);raw=key(r["raw"])
    if (len(h)<4 or not raw.startswith(h+y+key(x["title"])[:13])
        or not raw.startswith(key(proof["first"][0]["text"]))):return
    if any(k!=i and key(v.get("title"))==key(x["title"])and v.get("year")==r["year"]for k,v in enumerate(items)):return
    candidates=[]
    for source in paper.entries(f,items):
        if (not source.get("tail")or source["page"]!=r["page"] or source["year"]!=y or
            source["last_page"]!=proof.get("last_page") or not key(source['byline']).endswith(h)
            or not source["byline"].count("...") or key(source["byline"])==h):continue
        p=deepcopy(source);alt=pub.parse(p)
        if not alt or any(key(alt.get(k))!=key(x.get(k))for k in ("title","source","volume","issue","pages")):continue
        if key(alt["authors"][-1])!=h or len(alt["authors"])<3 or not alt.get("et_al"):continue
        prior=key(source["byline"])[:-len(h)]
        if (i==0 or not key(items[i-1]["raw"]).endswith(prior)or
                items[i-1]["page"]!=r["page"]):continue
        p.update(expected=alt,mode="author_date_band",byline_previous_slot=i-1,
                 first_read=rule,heading=source["byline"])
        candidates.append((NAMES[22],dict(x,authors=alt["authors"],authors_raw=alt["authors_raw"],et_al=True),p))
    if len(candidates)==1:return candidates[0]
