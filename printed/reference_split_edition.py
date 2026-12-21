"""Match whole printed publications to their existing first or last fragment.
Only one structure can occupy a physical heading. All stored fragments stay put.
"""
from collections import Counter,defaultdict
from copy import deepcopy
import re
from printed.reference_pages import key,plain
from printed.reference_sequence import _provenance
from printed import reference_date_rows as rows
from printed import reference_closing as old
from printed import reference_publications as pub
from printed import reference_date_slots as slots
NAMES=("split_press_ending","split_named_people","split_shared_issue_tail",
       "split_ending_title_in_two_slots","split_ending_journal_in_two_slots",
       "split_italics_at_column","split_korean_enumeration",
       "split_span_behind_link","split_second_heading_over_gutter","split_journal_after_turn")
_BASE=("pages","year","volume","issue","doi","publisher","editor","container_title","notice_no")
_GRADE=r"[가-힣]{2,10}"
def _find_word(txt,t,anchor=""):
    s=plain(txt);u=key(s);w=key(t)
    if len(w)<2 or u.count(anchor+w)!=1:return
    start=u.index(anchor+w)+len(anchor);points=[i for i,z in enumerate(s)if z.isalnum()]
    if len(points)!=len(u):return
    value=s[points[start]:points[start+len(w)-1]+1]
    if re.sub(r"\s+","",plain(value))==re.sub(r"\s+","",plain(t)):
        return value
def _spaces(f,p,name,t,anchor=""):
    # Only choose spacing already seen in two stored transcriptions with the
    # same punctuation and graphemes. Never import new letters from OCR.
    if not t or not re.search("[가-힣]",t):return t
    by_ch=defaultdict(list)
    for n,us in ((p["page"],p.get("ocr")or p.get("ocr_first")),(p.get("last_page"),p.get("ocr_tail"))):
        if not us:continue
        for k,source in f.words(n).items():
            by_ch[k].append(" ".join(q for u,q in source if u in us.get(k,())))
    choices=defaultdict(list)
    for k,bands in by_ch.items():
        if a:=_find_word(" ".join(bands),t,anchor):choices[a].append(k)
    if len(v:=[k for k in choices if len(choices[k])>=2])==1:
        if v[0]!=t:
            p.setdefault("word_readings",[]).append(dict(field=name,old=t,reading=v[0],channels=choices[v[0]]))
        return v[0]
    return t

def _book(f,p,r):
    if not (p.get("rows")and not r.get("source")and r.get("year")==p["year"]):return
    if any(r.get(k)for k in _BASE if k!="year"):return
    h=p["rows"][0];a=key(r.get("authors_raw"));b=key(r.get("title"))
    if len(p["rows"])<2 or key(r["raw"])!=key(h["text"])or not b:return
    x=pub.parse(p)
    if not x or p["form"]!="book"or not re.fullmatch(r"[가-힣 ]{2,8}:\s*[가-힣 ]{2,20}",x["source"]):return
    if len(p["rows"])==2 and len(x["authors"])==1 and a==key(x["authors_raw"]):
        if not (re.search(r"[가-힣]{2,6}:\s*[가-힣]{1,3}$",h["text"])and
              re.fullmatch(r"[가-힣]{1,4}[.]",p["rows"][1]["text"].strip())and key(x["title"]+x["source"]).startswith(b)and
              b.startswith(key(x["title"]))):return
        imprint=_spaces(f,p,"publisher",x["source"],key(x["title"])[-8:])
        if not re.fullmatch(r"[가-힣]{2,8}:\s*[가-힣]{2,17}",imprint):return
        return 0,dict(title=x["title"],publisher=imprint,source=imprint)
    if (len(x["authors"])>=3 and len(p["rows"])>=3 and a==key(x["authors"][0])and b==key(x["authors"][1])
        and key(x["authors_raw"]+p["year"])==key(r["raw"])and not p.get("suffix")and
        p["rows"][-2]["text"].rstrip().endswith(":")and re.search(r"(?:연구소|연구원|출판사|출판부|출판원|연구센터)$",x["source"])):
        return 1,dict(title=_spaces(f,p,"title",x["title"]),source=x["source"],publisher=x["source"],
                    authors_raw=x["authors_raw"],authors=x["authors"])

def _two(f,p,r,a,i):
    if not (p.get("rows")and r.get("title")and r.get("year")==p["year"]and
        key(p["byline"])==key(r.get("authors_raw"))and re.fullmatch(r"[가-힣 ,·]+",p["byline"])):return
    if any(r.get(k)for k in _BASE if k!="year"):return
    title=key(r.get("title"));s=key(r.get("source"));text=key(r["raw"]);block=p["rows"]
    if not 2<=len(block)<=5 or text!=key(block[0]["text"]):return
    z=key(rows._body(block[1:]))
    where=[j for j,v in enumerate(a)if key(v.get("raw"))==z and v.get("page")==r["page"]]
    if len(where)!=1 or where[0]==i:return
    k=where[0];other=a[k]
    if (not old._eligible(other)or r["uid"]!=other.get("uid")or other.get("title")or other.get("num")
        or other.get("year")!=r["year"]or not other.get('pages')):return
    p["other_work_index"]=k
    p["suffix_fragment"]=dict(uid=other["uid"],raw=other["raw"],page=other["page"],index=k)
    loc=key(other["pages"])
    if not other.get("doi"):
        m=re.fullmatch(r"([가-힣 ]{2,13}:\s*[가-힣 ]{2,29},\s*[가-힣 ]{5,54})[.]\s*([가-힣]{3,21}),\s*(\d{4})\((\d{1,2})\),\s*(\d{1,4}[-–]\d{1,4})[.]?",p["rest"])
        if (not m or m[3]!=r["year"]or key(m[5])!=loc or key(other.get("source"))!=loc
              or title!=key(m[1].split(",")[0]) or not s or not key(m[1]).startswith(title+s)):return
        p["annual_volume"]=m[3]
        return 2,dict(title=m[1],source=m[2],issue=m[4],pages=m[5])
    x=pub.parse(p)
    if not x or not x.get("volume")or not x.get("issue")or key(x.get("doi"))!=key(other["doi"])or key(x.get("pages"))!=loc:return
    t=key(x["title"]);journal=key(x["source"])
    if not re.fullmatch(r"[가-힣 ]{3,26}",x["source"]):return
    patch={k:x[k]for k in ("title","source","volume","issue","pages","doi")}
    if (s and t.startswith(title+s) and ","in x["title"]and key(x["title"].split(",")[0])==title
        and len(t)>len(title+s)and journal.endswith(("학회지","연구","학보","논집"))):return 3,patch
    if not s and title.startswith(t) and len(title)>len(t) and title+key(other.get("authors_raw"))==t+journal:
        printings=[]
        for n,v in f.spelling().items():
            if journal in v:printings.append(n)
        if not printings:return
        if not re.fullmatch(r"[가-힣]{3,26}",journal):return
        p["same_journal_print"]=dict(word=journal,pages=sorted(printings))
        return 4,dict(patch,source=journal)

def _verbatim(f,p,r):
    if not r.get("pages")or r["year"]!=p["year"]or key(p["byline"])!=key(r["authors_raw"]):return
    x=pub.parse(p)
    if not x or not x.get("issue")or not x.get("volume")or key(x.get("pages"))!=key(r["pages"]):return
    b=key(x["title"]);t=key(r.get("title"));s=key(r.get("source"));j=key(x["source"])
    if len(t)<5 or not b.startswith(t)or len(b)<=len(t)+4 or key(r.get("doi"))!=key(x.get("doi")):return
    patch={k:x[k]for k in ("title","source","volume","issue")}
    if (p.get("style")in ("page","column")and r.get("grammar")=="italic"and not r.get("volume")
           and r["raw"].count("*")>=4 and p.get("first")and
           t==key(p['first'][-1]["text"])and re.search(r"(?i)\b(?:of|the|with|from|and|for|or)$",r["title"])and
           s.startswith(b+j)and s.endswith(key(r["pages"]))):return 5,patch
    if (not p.get("tail")and r.get("doi")and s and s==b[len(t):]+j and re.fullmatch(r"[가-힣 ]+,\s*[가-힣 ]+",x["title"])
          and t==key(x["title"].split(",")[0])and "Journal"in x["source"]):
        return 6,dict(patch,title=_spaces(f,p,"title",x["title"]))



def _gutter(f,entries,a,oldraw):
    """A trailing byline and half a title occupy the end of a URL entry.
    The next column begins with an orphaned imprint, not a new byline.
    """
    for first,second in zip(entries,entries[1:]):
        if not(first.get("rows")and second.get("style")=="column"and first["page"]==second["page"]
           and first["column"]==second["column"]and first["at"]+len(first["rows"])==second["at"]and
           len(second["first"])==1 and first["year"]!=second["year"]):continue
        one=key(first["full_text"]);two=key(rows._body(second["first"]));last=key(rows._body(second["tail"]))
        if len(oldraw.get(one+two,[]))!=1 or len(oldraw.get(last,[]))!=1:continue
        j=oldraw[one+two][0];i=oldraw[last][0]
        left=a[j];right=a[i];n=first["page"]
        if not(left["page"]==right["page"]==n and left["uid"]!=right["uid"] and
               left.get("year")==right.get("year")==second["year"] and left.get("pages")and right.get("pages")
               and left.get("pages")!=right.get("pages") and left.get("layout")=="url" and
               key(first["byline"])==key(left.get("authors_raw"))and left.get("title") and
               key(left["title"])in two and not left.get("doi")and not right.get("title")and right.get("doi")):continue
        if any(r.get("num")or r.get("et_al")or r.get("source")or r.get("publisher")or r.get("editor")or r.get("container_title") for r in (left,right)):continue
        if not all(re.fullmatch(r"[가-힣]{2,5},\s*[가-힣]{2,5}",x["byline"]) for x in (first,second)):continue
        q=deepcopy(first);p=deepcopy(second)
        if (sum(left["uid"]in u for u in p["ocr_first"].values())<2
            or sum(right["uid"]in u for u in p["ocr_tail"].values())<2
            or sum(left["uid"]in u for u in q["ocr"].values())<2):continue
        m=re.fullmatch(r"([가-힣 :]{9,177})\.\s*([가-힣 ]{2,21}),\s*(\d{1,3})\((\d{1,3})\),\s*(\d+[-–]\d+)\.\s*(https://[\w?/.=&\-]{15,153})",q["rest"])
        if not m or key(m[5])!=key(left["pages"])or not (y:=pub.parse(p)):continue
        if (key(y.get("doi"))!=key(right["doi"])or key(y.get("pages"))!=key(right["pages"])
              or not y.get("issue")or not y.get("volume")or not y.get("title")or
              not key(y["title"]).startswith(key(left["title"]))or
              key(right["authors_raw"])!=key(y["title"]+y["source"])[len(key(left["title"])):]):continue
        t=_spaces(f,q,"title",m[1]);s=_spaces(f,q,"source",m[2],key(t)[-7:])
        if " "in s or len(t.split())<3:continue
        x=dict(title=t,year=first["year"],source=s,volume=m[3],issue=m[4])
        if not y.get("authors_raw")or not y.get("authors"):continue
        y["title"]=_spaces(f,p,"title",y["title"])
        if not y["title"].startswith(left["title"]):continue
        q.update(access_locator=m[6],original_year=left["year"],adjacent_work=dict(index=i,head=second["first"]))
        p.update(partial_names=right["authors_raw"],recovered_first_slot=dict(index=j,uid=left["uid"],head=second["first"]))
        yield j,7,x,q
        yield i,8,y,p

def _surname_page(f,scope,r):
    # A quotation ends with the publisher's acronym; the next sheet
    # continues the serial name before the year, issue and pages.
    n=r["page"];s=key(r["raw"]);q=key(r.get("authors_raw"))
    if (not r.get("pages")or r.get("title")or not q or not r.get("year")or not r.get("source")or
        r.get("doi")or not scope[0][0]<n<=scope[1]or r.get('num')or r.get("volume")or r.get("issue")):return
    if not s.startswith(q+str(r["year"]))or not s.endswith("pp"+key(r["pages"])):return
    if not (pos:=f.locate(n,s))or pos[0]!=0 or pos[1]!=1 or pos[2:]!=(1,0,0):return
    pg=f.at(n);before=f.at(n-1)
    if (len(pg["columns"])!=1 or len(before["columns"])!=1 or abs(pg["width"]-before["width"])>3
         or abs(pg["height"]-before["height"])>3):return
    now=pg["columns"][0];col=before["columns"][0]
    if len(now)<6 or len(col)<8:return
    row=now[1];size=row["size"];s0=now[0]
    if not (s0["baseline"]<.12*pg["height"]and row["baseline"]<.21*pg["height"]and
            re.search(r"제\s*\d+\s*권.*제\s*\d+\s*호",s0["text"])and
            .7*size<row["box"][0]-now[2]["box"][0]<5*size and
            .65*size<now[2]["baseline"]-row["baseline"]<2.4*size and
            re.search(r"[“\"]",now[2]["text"]) and re.search(r"(?:19|20)\d{2}",rows._body(now[2:7]))):return
    if not rows._border(before,col[-1],False):return
    h=len(col)-3;block=col[h:h+2]
    if not (abs(block[0]["box"][0]-now[2]["box"][0])<size*.43 and
            abs(block[1]["box"][0]-row["box"][0])<size*.43 and
            max(abs(t['size']-size)for t in block)<.74 and
            block[1]["baseline"]>.77*before["height"]and .65*size<block[1]["baseline"]-block[0]["baseline"]<2.4*size):return
    body=rows._body(block);joined=body+" "+row["text"]
    first=key(body);last=key(row["text"])
    if f.locate(n-1,first)!=(0,h,h+1,0,0)or last!=s:return
    left=f.ocr(n-1,first);right=f.ocr(n,last)
    if len(left)<2 or sum(r["uid"]in u for u in right.values())<2:return
    m=re.fullmatch(r"([A-Z][^“”\d]{12,216}?),\s*“([^“”]{8,131})”,\s*([A-Z]{2,8})",body)
    t=re.fullmatch(r"([A-Z][A-Za-z& \-]{6,79}),\s*(\d{4}),\s*(\d{1,3})\((\d{1,3})\),\s*pp\.\s*(\d+[-–]\d+)\.?",row["text"])
    if not m or not t or key(t[1])!=q or r["year"]!=t[2]or key(r["pages"])!=key(t[5])or key(r["source"])!="pp"+key(t[5]):return
    p=dict(page=n-1,column=0,at=h,first_page=n-1,last_page=n,first=block,tail=[row],
        ocr_first=left,ocr_tail=right,style="page",right_peer=now[2],following_header=s0,full_text=joined,
        year=t[2],heading=m[1],byline=m[1],partial_names=r.get("authors_raw"),relocated=True)
    name=pub.names(m[1],p)
    if not name or len(name)<4 or not p.get("abbreviated_byline"):return
    return 9,dict(authors_raw=m[1],authors=name,et_al=True,title=m[2],source=m[3]+" "+t[1],
                  volume=t[3],issue=t[4]),p


def _eligible(r):
    return (old._eligible(r) and r.get("year")and not r.get("num")and not r.get("et_al")and
        not any(r.get(k)for k in ("manual","source_review","editor","publisher","notice_no","container_title","issue","volume")))

def _register(out,items,i,v):
    if not v or not _eligible(items[i]):return
    idx,x,p=v
    r=items[i];new=dict(r,**x)
    if not new.get("title") or not new.get("source")or not new.get("authors_raw"):return
    if any(new.get(k)and key(new[k])not in key(p["full_text"])for k in old._FIELDS):return
    if any(not key(b)or key(b)not in key(new["authors_raw"])for b in x.get("authors",[])):return
    if any(r.get(k)and key(r[k])!=key(new[k]) for k in _BASE if not(k=="year"and idx==7)):return
    if len(key(new["title"]))<5 or not pub._sane(new["title"]):return
    for j,t in enumerate(items):
        if j==i:continue
        if key(t.get("raw")) in (key(r.get("raw")),key(p["full_text"])):return
        if t.get("title")and t.get("year")==new["year"]and key(t.get("authors_raw"))==key(new["authors_raw"])and key(new["title"]+new["source"])in key(t["title"]):return
        if key(t.get("title"))==key(new["title"])and (t.get("year")==new["year"] or t.get("page")==r["page"]):return
        if new.get("doi")and t.get("title")and key(t.get("doi"))==key(new["doi"]):return
        if t.get("title")and t.get("year")==new["year"]and new.get("pages")and key(t.get("pages"))==key(new["pages"])and key(t.get("authors_raw"))==key(new["authors_raw"]):return
    p.update(mode="split_edition",heading=new["authors_raw"],expected=x,comparison="physical_publication_and_fragment")
    patch={k:v for k,v in x.items()if r.get(k)!=v and (k in ("authors","et_al")or key(r.get(k))!=key(v))}
    if "title"not in patch:return
    out[i].append((NAMES[idx],patch,p))

def _proposals(f,a):
    entries=rows.entries(f,a)
    if not entries:return {}
    scope=rows.section(f,a)
    if not scope:return {}
    oldraw=defaultdict(list);out=defaultdict(list)
    for i,r in enumerate(a):
        if r.get("raw"):oldraw[key(r["raw"])].append(i)
        if _eligible(r)and not r.get("title")and r.get("pages")and r.get("source"):
            _register(out,a,i,_surname_page(f,scope,r))
    for original in entries:
        first=original.get("rows")or original.get("first")
        start=key(first[0]["text"]);whole=key(original["full_text"])
        candidates=set(oldraw.get(whole,[]))|set(oldraw.get(start,[]))
        for i in candidates:
            r=a[i]
            if not (_eligible(r)and r.get("title")and r.get("authors_raw")and r["page"]==original["page"]and
                    r["year"]==original["year"]and not original.get("suffix")):continue
            votes=original.get("ocr")or original.get("ocr_first")
            if sum(r["uid"]in z for z in votes.values())<2:continue
            if not (where:=_provenance(f,r["page"],original))or where[0]!=r["uid"]:continue
            p=deepcopy(original)
            if whole==key(r["raw"]):
                if v:=_verbatim(f,p,r):_register(out,a,i,(*v,p))
            else:
                if v:=(_book(f,p,r)or _two(f,p,r,a,i)):_register(out,a,i,(*v,p))
    for i,rule,x,p in _gutter(f,entries,a,oldraw):_register(out,a,i,(rule,x,p))
    chosen={i:v[0] for i,v in out.items()if len(v)==1}
    seen=Counter((v[2]["page"],v[2]["column"],v[2]["at"])for v in chosen.values())
    return {i:v for i,v in chosen.items()if seen[v[2]["page"],v[2]["column"],v[2]["at"]]==1}

def route(f,items):
    if not getattr(f,"read_units",None)or not any(_eligible(r)for r in items):return {}
    if not hasattr(f,"split_editions"):f.split_editions={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
          tuple(repr(r.get(k))for k in old._FIELDS+("authors","layout","grammar")),bool(r.get("printed_structure")),
          bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.split_editions:f.split_editions[sig]=_proposals(f,items)
    return f.split_editions[sig]

