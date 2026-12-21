"""Complete a dated byline at the bottom of a column.

The first and subsequent column are read independently. The return to the
outer margin must introduce another date. Two OCR readings must attest to
each block through the printed page span. A DOI set on its own line is
handled separately if omitted by OCR and is never inferred from a year.
"""
import re
from collections import Counter
from printed.reference_pages import plain,key
from printed.reference_sequence import _provenance
from printed import reference_date_rows as cols
from printed import reference_publications as pub
from printed import reference_closing as old
NAMES=("vacant_title_turn","vacant_title_column","vacant_byline_across_gutter",
       "vacant_corporate_byline_suffix","vacant_dated_doi_volume","vacant_doi_preceding_date")
_DATES=re.compile(r"[(]((?:18|19|20)\d\d)([a-f]?)[)][.]?$")
_DOI=re.compile(r"https://doi\.org/(10[.]\d{4,9}/[A-Za-z0-9_./\-]+[A-Za-z0-9])")
_LAST=re.compile(r"(?P<title>[^.?!]{15,280})[.]\s+(?P<source>[A-Z][A-Za-z& :\-]{4,105}),\s*"
                 r"(?P<vol>\d{1,3})(?:[(](?P<issue>\d{1,3})[)])?,\s*(?P<pages>\d{1,5}[-–]\d{1,5})[.]"
                 r"(?:\s+https://doi\.org/(?P<doi>10[.]\d{4,9}/[A-Za-z0-9_./\-]+[A-Za-z0-9]))?")
def _printed_id(f,m,row,previous,following):
    url=row["text"].strip()
    if not (u:=_DOI.fullmatch(url)):return
    if not hasattr(f,"paint")or f.spelling().get(m,"").count(url)!=1:return
    size=row["size"];left,top,right,base=row["box"]
    if abs(left-previous["box"][0])>.72*size:return
    if not all(.72*size<delta<2.1*size for delta in (row["baseline"]-previous["baseline"],following["baseline"]-row["baseline"])):return
    runs=[(font,b)for text,font,b in f.paint(m)
        if url in text and b[0]<=left+1 and right<=b[2]+1 and b[1]<base and b[3]>top]
    if len(runs)!=1:return
    return dict(page=m,row=row,url=url,doi=u[1],font=runs[0][0],region=runs[0][1],ocr=f.ocr(m,key(url)))

def _range(f,n,c,i,block):
    s=key(cols._body(block))
    if len(s)>5 and f.locate(n,s)==(c,i,i+len(block)-1,0,0):
        return f.ocr(n,s)
    return {}

def _turn(f,r,scope,loc):
    n=r["page"];pg=f.at(n);c,i,end,_,_=loc;col=pg["columns"][c]
    raw=plain(r["raw"]);x=key(raw)
    if not (u:=_DATES.search(raw)) or u[1]!=r["year"] or key(r.get("source")):return
    if any(r.get(k) for k in ("pages","volume","issue","doi","publisher","container_title","et_al")):return
    first=i
    # The initial names can be stranded on the preceding line in the OCR slot.
    if i and i==end and .66*col[i]["size"]<cols._box(col[i])-cols._box(col[i-1])<4.5*col[i]["size"]:
        if not (col[i-1]["text"].endswith(",")and abs(col[i-1]["size"]-col[i]["size"])<.6):return
        first-=1
    block,edge=cols._remainder(col,first,pg["height"])
    if not edge or not block or not end<=first+len(block)-1<=end+1:return
    if not cols._valid(block[0],pg["height"])or any(abs(t["size"]-block[0]["size"])>.6 for t in block):return
    peers=cols._neighbours(col,first,len(block),block[0]["size"])
    if not peers or not (turn:=cols._leaf(f,n,c,block)):return
    m,k,j,tail,nexthead=turn
    if m>scope[1]or len(tail)<2 or cols._lead(cols._body(tail)):return
    votes=_range(f,n,c,first,block)
    if sum(r["uid"] in v for v in votes.values())<2:return
    full=cols._body(block+tail);lead=cols._lead(full)
    if not lead or (lead["when"]or lead["year"])!=u[1]or not re.search(r'[(]'+u[1]+u[2]+r'[)][.]',full):return
    by=lead["who"].strip(" ,.")
    if not key(by+u[1]+u[2]).endswith(x)or not key(r.get("authors_raw")):return
    if not (same:=key(by)==key(r["authors_raw"])):
        if first!=i:
            if not key(by).endswith(key(r["authors_raw"])) or not key(raw).startswith(key(r['authors_raw'])):return
        elif key(by.split(',')[0])!=key(r["authors_raw"]):return
    if (match:=_LAST.fullmatch(lead["body"]))is None or not pub._sane(match['title']):return
    if not re.fullmatch(r"[A-Z][a-zA-Z0-9(‘].*",match["title"]):return
    if not 0<int(match['pages'].replace("–","-").split("-")[0])<int(match["pages"].replace("–","-").split("-")[1]):return
    if match['issue']and int(match['issue'])==0 or int(match["vol"])==0:return
    if f.locate(m,key(cols._body(tail)))!=(k,j,j+len(tail)-1,0,0):return
    right=_range(f,m,k,j,tail);appendix=None
    if len(right)<2:
        if len(tail)<3 or not match["doi"]or not (appendix:=_printed_id(f,m,tail[-1],tail[-2],nexthead)):return
        if appendix["doi"]!=match["doi"]:return
        tail=tail[:-1]
        right=_range(f,m,k,j,tail)
    if len(right)<2:return
    p=dict(page=n,column=c,at=first,first_page=n,last_page=m,next_column=k,next_at=j,
        first=block,tail=tail,ocr_first=votes,ocr_tail=right,full_text=full,byline=by,year=u[1],suffix=u[2],
        heading=by,mode="vacant_turn",style="column" if n==m else "page",left_peers=peers,
        neighbor=col[peers[-1]],right_peer=nexthead,rest=lead["body"],comparison="stranded_byline")
    if appendix:p["printed_doi_line"]=appendix
    if not (where:=_provenance(f,n,p))or where[0]!=r["uid"]:return
    if not (names:=pub.names(by,p))or p.get("abbreviated_byline"):return
    if u[2]:
        if not (same and len(names)==1 and pub._ORG.search(by)and not match["doi"] and
                not re.search(r",",by) and first==i and match["issue"]):return
        p["printed_year_suffix"]=u[2];rule=3
    else:
        if len(names)<2 or "&"not in by or not match["doi"]:return
        if first!=i:
            fragment=key(cols._body(col[end+1:first+len(block)]))
            if n!=m or i==0 or len(fragment)<9 or not key(match["title"]).startswith(fragment):return
            p["partial_names"]=r["authors_raw"];rule=2
        elif len(block)!=end-first+1:return
        elif m!=n:rule=0
        else:rule=1
    data=dict(title=match["title"],source=match["source"],volume=match["vol"],pages=match["pages"])
    if match["issue"]:data["issue"]=match["issue"]
    if match["doi"]:data["doi"]=match["doi"]
    if not same:data["authors_raw"]=by
    if not same or len(names)!=len(r.get("authors")or[]) or key("".join(r.get("authors")or[]))!=key("".join(names)):
        data["authors"]=names
    return rule,data,p


def _attached(f,r,scope,loc,items):
    if not (r.get("doi")and r.get("pages")and r.get("authors_raw"))or r.get("source"):return
    if any(r.get(k)for k in ("volume","issue","publisher","container_title","et_al")):return
    n=r["page"];c,i,z,_,_=loc
    if not (p:=cols._band(f,n,c,i,scope[1])) or not p.get("rows"):return
    if sum(r["uid"]in v for v in p["ocr"].values())<2:return
    if not (where:=_provenance(f,n,p))or where[0]!=r["uid"]:return
    clean=key(p["full_text"]);orig=key(r["raw"])
    if not orig.startswith(clean)or not (v:=_LAST.fullmatch(p["rest"])):return
    if not v["doi"]or key(v["doi"])!=key(r["doi"]) or key(v["pages"])!=key(r["pages"]):return
    if not pub._sane(v["title"])or not v["title"][0].isupper()or not v["source"][0].isupper():return
    if not (names:=pub.names(p["byline"],p))or len(names)<2 or p.get("abbreviated_byline"):return
    x=dict(title=v["title"],source=v["source"],volume=v["vol"])
    p.update(heading=p["byline"],mode="vacant_turn",comparison="doi_at_dated_paragraph_end")
    if orig==clean:
        if (not p["suffix"] or r["year"]!=p["year"] or key(p["byline"])!=key(r["authors_raw"])or
              v["issue"] or "&" not in v["source"] or r.get("layout")!="url"):return
        p.update(printed_year_suffix=p["suffix"])
        return 4,x,p
    if (p["suffix"]or r["year"]==p["year"]or not v["issue"]or
        key(r["authors_raw"])!=key(p["byline"].split(",")[0])or len(p["rows"])!=z-i):return
    col=f.at(n)["columns"][c];s=col[z];adj=key(s["text"])
    if not (remainder:=_DATES.search(plain(s["text"])))or remainder[1]!=r["year"]or not adj:return
    if clean+adj!=orig or abs(s["box"][0]-col[i]["box"][0])>s["size"]*.44 or z not in p["left_peers"]:return
    same=[q for q in items if q.get("uid")==r["uid"]and q.get("page")==n and
              key(q.get("raw"))==adj and q.get('year')==r["year"]and q.get("authors_raw")]
    if len(same)!=1 or len(f.ocr(n,adj))<2:return
    x.update(authors_raw=p["byline"],authors=names,year=p["year"],issue=v["issue"])
    p.update(original_year=r["year"],adjacent_work=dict(row=s,uid=r["uid"],ocr=f.ocr(n,adj)))
    return 5,x,p

def _other_doi(f,r,t,doi,p):
    # The same DOI can be printed after two different works. Never transfer a
    # number between them. Keep existing identifiers only, with both readings.
    if (p.get("also_printed_doi") or key(r.get("doi"))!=doi or not r.get("pages")or
        r["page"]!=t.get("page") or not t.get("year")or t["year"]==p["year"]or
        t.get("pages") or not t.get("authors_raw")or key(t["authors_raw"])==key(p["byline"])):return
    n=r["page"];position=f.locate(n,key(t.get("raw")))
    if not position or position[3:]!=(0,0)or position[0]!=p["column"]or position[2]>=p["at"]:return
    c,start,end,_,_=position
    pg=f.at(n);left=pg["columns"][c][start:end+1]
    if len(left)<2 or key(left[-1]["text"])!="httpsdoiorg"+doi:return
    v=f.ocr(n,key(t["raw"]))
    if len(v)<2 or key(cols._body(left))!=key(t["raw"]):return
    p["also_printed_doi"]=dict(page=n,uid=t["uid"],at=start,rows=left,ocr=v,identifier=t["doi"])
    return True

def _unique(f,items,i,r,x,p):
    expected=dict(r,**x)
    title=key(expected["title"]);doi=key(expected.get("doi"))
    if any(key(expected[k])not in key(p["full_text"])for k in old._FIELDS if expected.get(k)):return
    for j,t in enumerate(items):
        if i==j:continue
        if key(t.get("raw"))==key(r["raw"]):return
        if key(t.get("title"))==title and (t.get("year")==expected.get("year") or t.get("page") in
                 (r["page"],p.get("last_page"))):return
        if t.get("title")and doi and key(t.get("doi"))==doi and not _other_doi(f,r,t,doi,p):return
        if (t.get("title")and t.get("year")==expected["year"]and
            key(t.get("pages"))==key(expected["pages"])and
            (key(t.get("source"))==key(expected["source"])or key(t.get("authors_raw"))==key(expected["authors_raw"]))):return
    for a in x.get("authors",[]):
        if not key(a)or key(a)not in key(expected["authors_raw"]):return
    return True

def propose(f,r,scope,i,items):
    (start,firstcol,top,label),stop=scope;n=r["page"]
    if (not old._eligible(r)or r.get("title")or r.get("num")or not r.get("year")or r.get("et_al")
         or r.get("editor")or r.get("notice_no")or not start<=n<=stop):return
    if not (loc:=f.locate(n,key(r["raw"])))or loc[3:]!=(0,0)or (n,*loc[:2])<=(start,firstcol,top):return
    if loc[2]-loc[1]>10:return
    found=_turn(f,r,scope,loc)or _attached(f,r,scope,loc,items)
    if not found:return
    rule,x,p=found
    if not _unique(f,items,i,r,x,p):return
    p.update(expected=x,heading_section=dict(page=start,column=firstcol,at=top,row=f.at(start)["columns"][firstcol][top]))
    return NAMES[rule],x,p

