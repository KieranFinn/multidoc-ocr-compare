"""A physically repeated small footer was attached to a reference in OCR.

Require exact matching dated publication lines in the reference section,
two adjacent pages with the same complete running imprint, and two saved
readings at the original pointer. No names are enumerated. Legacy numeric
slots without a replacement remain annotated and are not cited as evidence.
"""
from collections import Counter
import re
from printed.reference_pages import key,plain
from printed.reference_sequence import _provenance
from printed import reference_date_rows as rows
from printed import reference_publications as imprint
from printed import reference_closing as old

NAMES=("footer_before_first_article","footer_and_real_issue","footer_title_contains_comma",
       "footer_serial_contains_comma","footer_abbreviated_byline","footer_before_chapter",
       "footer_before_book","footer_translated_book","footer_and_single_page",
       "footer_monthly_proceedings","footer_group_publication","footer_and_report_locator",
       "footer_unpublished_thesis","footer_unprinted_pagination","footer_with_editor_group","footer_ordinal_in_proceedings")
_HEAD=re.compile(r"^([A-Za-z][A-Za-z ,&.\-:]{3,80}?)[.]\s*((?:19|20)\d{2})\s+Vol(?:ume)?[.]?\s*(\d{1,3})[, ]+No[.]?\s*(\d{1,2})\s+",re.I)
_BODY=re.compile(r"^(.{2,250}?)\s*[(]((?:18|19|20)\d\d)(?:, ([A-Za-z]{3,10}))?[)][.]\s+(.+)$")
_SERIAL=re.compile(r"([A-Z][^.]{7,310})[.]\s*([A-Z][a-zA-Z&/:\- ]{2,125})[,.]\s*(\d{1,3})(?:\((\d{1,3})\))?,\s*(\d{1,5}[-–]\d{1,5}|\d{1,5})[.]?")
_PUBLISHER=r"[A-Z][A-Za-z '\-]{1,33}(?:, [A-Z]{2}|, [A-Z][a-z]{3,19})?:\s*[A-Z][A-Za-z0-9 .&'\-]{2,75}"
def _footer(f,n,h,s):
    pg=f.at(n)
    if not (where:=f.locate(n,key(h))) or where[1]!=where[2] or where[3:]!=(0,0):return
    c,i,*_=where;col=pg["columns"][c];v=col[i]
    if (len(col)-i>3 or not .84*pg["height"]<v["baseline"]<pg["height"] or
            not .45*s<v["size"]<.91*s or key(v["text"])!=key(h)):return
    return dict(page=n,column=c,row=i,line=v,relative_height=v["baseline"]/pg["height"])
def _ordinal(s):
    return re.sub(r"(?<=\d)\s*(?:\$\s*)?\^\s*\{\s*(?:\\(?:mathrm|mathsf)\s*)?\{?\s*([rtns])\s*([ddht])\s*\}\s*\}?\$?",
                  lambda m:m[1]+m[2]+" ",str(s or""))

def _raised(f,n,tail):
    col=f.at(n)["columns"][0]
    if len(col)<6 or not re.search(r"\^\s*\{",tail):return
    mark=col[1];base=col[2];s=base["size"]
    if (mark["text"] not in ("st","nd","rd","th") or not base["text"][-1:].isdigit()or
        not .37*s<mark["size"]<.8*s or not .19*s<base["baseline"]-mark["baseline"]<.8*s or
        abs(base["box"][2]-mark["box"][0])>.3*s):return
    box=base["box"][:2]+[mark["box"][2],base["box"][3]]
    first=dict(base,text=base["text"]+mark["text"],box=box)
    s0=key(_ordinal(tail))
    if f.at(n)["stream"].count(s0)!=1:return
    for j in range(3,min(len(col)-1,9)):
        if key(rows._body([first]+col[3:j+1]))==s0:
            return (0,2,j,0,0),first,dict(superscript=mark,base=base)

def _block(f,scope,r,m,raw):
    (n0,c0,i0,_),stop=scope;n=r["page"]
    if not max(2,n0)<=n<=stop:return
    if (m[3]!=r.get("volume")or m[4]!=r.get("issue")or key(m[1])!=key(r.get("authors_raw"))):return
    head=m[0].rstrip();tail=raw[m.end():];body=key(tail)
    if len(body)<28:return
    raised=None
    where=f.locate(n,body)
    if not where:
        if not (changed:=_raised(f,n,tail)):return
        where,expanded,raised=changed
        body=key(_ordinal(tail))
    if where[3:]!=(0,0):return
    c,i,end,_,_=where;pg=f.at(n);col=pg["columns"][c]
    if c!=0 or len(pg["columns"])!=1 or i>8 or (n,c,i)<=(n0,c0,i0)or end>=len(col)-1 or end-i>8:return
    group=col[i:end+1];t=group[0];s=t["size"];x=t["box"][0]
    if not 6.5<s<14 or t["baseline"]>.34*pg["height"]:return
    if raised:group[0]=expanded
    if not raised and i>1 and not (n==n0 and c==c0 and i==i0+1):return
    if not (a:=_footer(f,n,head,s))or not (b:=_footer(f,n-1,head,s)):return
    if abs(a["relative_height"]-b["relative_height"])>.02 or abs(a['line']['size']-b['line']['size'])>.5:return
    if plain(a["line"]["text"])!=plain(b["line"]["text"]):return
    peers=rows._neighbours(col,i,len(group),s)
    nxt=col[end+1]
    if not peers or end+1 not in peers or abs(nxt['box'][0]-x)>.48*s:return
    if not all(abs(q['size']-s)<.92 and .62*s<q["baseline"]-z["baseline"]<2.48*s for q,z in zip(group[1:]+[nxt],group)):return
    dx=[q["box"][0]-x for q in group[1:]]
    if dx and (max(dx)-min(dx)>.72*s or any(abs(k)>4.4*s or abs(k)<.46*s for k in dx)):return
    if dx and max(dx)<0:
        # Some references have a first-line indent instead of a hanging indent.
        if end+2>=len(col)or abs(col[end+2]["box"][0]-group[1]["box"][0])>.62*s:return
    votes=f.ocr(n,body)
    if sum(r["uid"]in u for u in votes.values())<2:return
    text=rows._body(group).replace("\u200b","")
    text=plain(text)
    if (key(text)!=body or re.search(r"[\ufffd]|[\ue000-\uf8ff]",text)
        or not (lead:=_BODY.fullmatch(text))or lead[2]!=r["year"]):return
    who=lead[1].rstrip(" .,")
    if not who or key(who)==key(m[1])or re.search(r"[!?/(){};]|\d",who):return
    p=dict(mode="folio_before_citation",page=n,at=i,column=c,rows=group,ocr=votes,full_text=text,year=lead[2],
      heading=who,byline=who,month=lead[3],rest=lead[4],left_peers=peers,neighbor=nxt,
      repeated_footer=[b,a],header_in_ocr=head,heading_section=dict(page=n0,column=c0,at=i0,row=f.at(n0)["columns"][c0][i0]))
    if raised:p["raised_ordinal"]=raised
    if not (where:=_provenance(f,n,p))or where[0]!=r["uid"]:return
    return p

def _serial(p,r):
    by,y,t=p["byline"],p["year"],p["rest"]
    if p.get("raised_ordinal"):return
    if p["month"]:return
    if not (authors:=imprint.names(by,p)):return
    x=imprint.parse(p)
    if not x or not x.get("pages")or not x.get("volume"):
        if not (u:=_SERIAL.fullmatch(t)):return
        x=dict(authors=authors,authors_raw=by,year=y,title=u[1],source=u[2],volume=u[3],pages=u[5])
        if u[4]:x["issue"]=u[4]
    if key(x.get('doi'))!=key(r.get("doi")) or not imprint._sane(x["source"]):return
    if re.fullmatch(r"\d{1,5}",x["pages"]):
        if r.get("pages")or not re.search(r"\bJournal (?:for|of)\b",x["source"])or not t.endswith(x["pages"]+"."):return
        return 8,x
    if not r.get("pages")or key(r["pages"])!=key(x["pages"]):return
    if p.get("abbreviated_byline"):
        if len(authors)<4 or "..."not in by:return
        x["et_al"]=True
        return 4,x
    if ","in x["source"]:return 3,x
    if ","in x["title"]and key(x["title"]).startswith(key(r["title"]))and key(x["title"])!=key(r["title"]):return 2,x
    if x.get("issue"):return 1,x
    return 0,x


def _nonserial(p,r):
    t,by,y=p["rest"],p["byline"],p["year"]
    names=imprint.names(by,p)
    # Keep the literal comma between initials in the credited author string.
    if not names and re.fullmatch(r"[A-Z][a-z]{2,27}, [A-Z][.], [A-Z]",by):names=[by.replace(",","")]
    if not names or p.get("abbreviated_byline"):return
    meta=dict(authors_raw=by,authors=names,year=y)
    if p.get("raised_ordinal"):
        if (not p["month"] and not r.get("pages")and (g:=re.fullmatch(
               r"([A-Z][^.]{8,231}\d(?:st|nd|rd|th) [^.]{3,92})[.] (Conference of .{5,115}\d+(?:st|nd|rd|th) Conference), (.{3,95})[.]",t))
            and key(g[1]+g[2])==key(_ordinal(r["title"]))and key(g[3]).startswith(key(r.get("source")))):
            return 15,dict(meta,title=g[1],source=g[2]+", "+g[3])
        return
    if p["month"]:
        if r.get("pages") and (g:=re.fullmatch(r"([^.]{7,181})\. In (Proceedings of [^.]{7,166}) \(pp[.] (\d+[-–]\d+)\)[.]?",t)):
            if key(g[3])!=key(r["pages"]):return
            p.update(separate_note=p["month"])
            return 9,dict(meta,title=g[1],source=g[2],container_title=g[2])
        return
    if r.get("pages"):
        if (z:=imprint.parse(p))and p.get("form")=="chapter"and key(z.get("pages"))==key(r["pages"]):
            return 5,z
        return
    if (m:=re.fullmatch(r"([A-Z][^.]{9,228})[.] ("+_PUBLISHER+r")[.]?",t)):
        label=m[2].rstrip(".")
        if not re.match(r"[A-Z]",label)or ". "in label.split(":")[-1].replace("St. ",""):return
        return 6,dict(meta,title=m[1],source=label,publisher=label)
    if (m:=re.fullmatch(r"([A-Z][^.]{9,187})[.] ([^()]{6,140}\(Translation\))[.] ("+_PUBLISHER+r")[.]?",t)):
        p["translator_statement"]=m[2];label=m[3].rstrip(".")
        return 7,dict(meta,title=m[1],source=label,publisher=label)
    if (m:=re.fullmatch(r"([A-Z][^.]{11,208})\s+\((Unpublished (?:doctoral dissertation|master's thesis))\)[.] (University of .{3,107})[.]",t)):
        return 12,dict(meta,title=m[1],source=m[2]+". "+m[3])
    if (m:=re.fullmatch(r"([A-Z][^.]{12,172})[.] (Journal of [^.]{4,91})[.] (\+Volume and page range)",t)):
        p["separate_note"]=m[3]
        return 13,dict(meta,title=m[1],source=m[2])
    if (m:=re.fullmatch(r"([A-Z][^.]{8,144})[.] In (.{3,100}) \(Eds?[.]\), (.{8,170})[.] ("+_PUBLISHER+r")[.]?",t)):
        if not "&"in m[2]or re.search(r"[(]|[)]",m[2]):return
        return 14,dict(meta,title=m[1],editor=m[2],source=m[3],container_title=m[3],publisher=m[4].rstrip("."))
    if (m:=re.fullmatch(r"([A-Z][^.]{7,155})\s+\(([a-zA-Z ]{6,85}(?:Office|Division|Department)),\s*(\d{4})\)[.]",t)):
        if m[3]!=y or len(names)!=1 or not re.search(r"\[[A-Z]{2,8}\]$",by):return
        return 10,dict(meta,title=m[1],source=m[2])
    if re.fullmatch(r"[A-Z]{2,9}",by)and (m:=re.fullmatch(r"([A-Z][^.]{8,108})[.] ([A-Z]{2,9})[.]?",t))and by==m[2]:
        return 10,dict(meta,title=m[1],source=m[2])
    if (m:=re.fullmatch(r"([A-Z][^.]{7,200})[.] ("+_PUBLISHER+r")[.] (Retrieved from [^,]{4,29}, \d{4}, from (http[s]?://(?:dx[.])?doi[.]org/(10[.]\d{4,9}/[\w\-./]+)))[.]",t)):
        if not r.get("doi")or key(m[5])!=key(r["doi"]):return
        p.update(separate_note=m[3],access_locator=m[4])
        return 11,dict(meta,title=m[1],source=m[2],publisher=m[2])
    if (m:=re.fullmatch(r"([A-Z].{8,160}?)[.] (Web Report)[.] (Retrieved from [^/]{4,60} from (https?://\S+))",t)):
        if not re.search(r"\[[A-Z]{2,8}\]$",by)or "http"in m[1]:return
        p.update(separate_note=m[3],access_locator=m[4])
        return 11,dict(meta,title=m[1],source=m[2])

def _one(f,items,scope,i,r):
    if not old._eligible(r)or not r.get("title")or not r.get("year")or not r.get("volume")or not r.get("issue"):return
    if not r.get("authors")or r.get("num")or r.get("et_al")or any(r.get(k)for k in ("publisher","container_title","editor","notice_no")):return
    raw=plain(r["raw"])
    if not (m:=_HEAD.match(raw)):return
    if not (p:=_block(f,scope,r,m,raw)):return
    if not (candidate:=_serial(p,r)or _nonserial(p,r)):return
    rule,x=candidate
    if x.get("year")!=r["year"] or not x.get("source")or not x.get("authors") or not x.get("title"):return
    if not imprint._sane(x["title"])or key(x["source"])==key(x["title"]):return
    if any(not key(n)or key(n)not in key(x["authors_raw"])for n in x["authors"]):return
    if len(key(x["title"]))<6 or key(x["title"])not in key(p["full_text"]):return
    if any(j!=i and (key(v.get("raw"))==key(r["raw"])or (
           key(v.get("title"))==key(x["title"])and (r["year"]==v.get("year")or v.get("page")==r["page"])))for j,v in enumerate(items)):return
    if r.get("pages")and x.get("pages") and key(x["pages"])!=key(r["pages"]):return
    if x.get('pages')and r.get("pages"):x.pop("pages")
    keep={k:r[k]for k in ("volume","issue")if k not in x}
    if keep:p.update(unverified_prior_locator=keep,footer_values=keep)
    now=dict(r,**x)
    if any(key(now[k])not in key(p["full_text"])for k in old._FIELDS if k not in keep and now.get(k)):return
    # Do not let an author's name move into the title or remove a sentence
    # that has no place either in the title, imprint or printed notes.
    a=key(_ordinal(r["title"]))if p.get("raised_ordinal")else key(r["title"]);b=key(x["title"]);core=key(p["full_text"])
    if len(a)<4 or a not in core or not (a.startswith(b)or b.startswith(a)or
        rule==9 and a.startswith(key(p["month"])+b)):return
    if r.get("source")and key(r["source"])not in core:return
    p.update(expected=x,comparison="repeated_imprint_is_not_a_byline",printed_locator_values={k:x[k]for k in ("volume","issue")if k in x})
    return NAMES[rule],{k:v for k,v in x.items()if r.get(k)!=v},p

def _possible(r):
    return bool(r.get("style")=="authoryear"and r.get("volume")and r.get("issue")and not r.get("num") and
          r.get("raw")and not r.get("printed_structure")and _HEAD.match(plain(r["raw"][:125])))

def _offers(f,items):
    if not (scope:=rows.section(f,items)):return {}
    found={}
    for i,r in enumerate(items):
        if not _possible(r):continue
        if v:=_one(f,items,scope,i,r):found[i]=v
    freq=Counter((v[2]["page"],v[2]["at"])for v in found.values())
    return {i:v for i,v in found.items()if freq[v[2]["page"],v[2]["at"]]==1}

def route(f,items):
    if not getattr(f,"read_units",None)or not any(_possible(r)for r in items):return {}
    if not hasattr(f,"folio_citations"):f.folio_citations={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
          tuple(repr(r.get(k))for k in old._FIELDS+("authors","layout","grammar")),bool(r.get("printed_structure")),
          bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.folio_citations:f.folio_citations[sig]=_offers(f,items)
    return f.folio_citations[sig]

