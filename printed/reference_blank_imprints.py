"""Publications with an empty title and a complete imprint.
Read the printed byline before handling title-internal quotes or identifiers.
"""
import re
from printed.reference_pages import key,plain
from printed import reference_publications as publications
NAMES=("blank_quotes_in_article","blank_quotes_and_volume","blank_electronic_number",
       "blank_doi_suffix_confusion","blank_doi_colon_in_journal","blank_quotes_page_only",
       "blank_meeting_year_twice","blank_mixed_seriation","blank_source_in_angle",
       "blank_article_number_before_year","blank_type_and_issue","blank_type_and_volume",
       "blank_type_and_more_pages","blank_closing_quote_only","blank_volume_after_caption",
       "blank_italics_no_source","blank_report_year_repeated","blank_press_and_place",
       "blank_press_initials","blank_years_in_era","blank_unprinted_press",
       "blank_edition_marked","blank_annual_speech","blank_quoted_direction")
_BY=r"([A-ZÀ-Þ][^()\d;]{2,236}?)"
_YEAR=r"((?:18|19|20)\d{2})"
_LOC=r"(\d{1,5}\s*[-–‐]\s*\d{1,5}|e\d{4,10})"
_DOI=r"(10[.]\d{4,9}/[A-Za-z0-9_./\-]+)"
_EXTRAS=("issue","volume","pages","doi","publisher","container_title","notice_no","editor")
def _patch(r,p,k,x):
    if not x.get("title")or not key(x["title"])or r.get("et_al")and not x.get("et_al"):return
    if any(r.get(y)and key(r[y])!=key(x.get(y))for y in _EXTRAS if y not in p.get("unverified_prior_locator",{})):
        if not (k==7 and all(not r.get(y)or key(r[y])==key(x.get(y))for y in _EXTRAS if y!="container_title")):return
    if x.get("authors_raw")and key(x["authors_raw"])==key(r.get("authors_raw")):
        if r.get("authors") and (k==7 or len(r["authors"])==len(x.get("authors",[]))):x.pop("authors",None)
    line=key(p["full_text"])
    if any(not key(v)or key(v)not in line for a,v in x.items()if a not in ("authors","et_al")):return
    if any(key(a)not in key(x.get("authors_raw"))for a in x.get("authors",[])):return
    delta={a:v for a,v in x.items()if a in ("authors","et_al")and v!=r.get(a)
                       or a not in("authors","et_al")and key(v)!=key(r.get(a))}
    if "title"not in delta:return
    p.update(expected=x,comparison="empty_title_and_printed_source")
    return NAMES[k],delta

def _serial(r,p,full):
    if not (m:=re.fullmatch(_BY+r"\s*\("+_YEAR+r"\)[.]\s+(.+)",full)):return
    by,y,seq=m.groups()
    if not (names:=publications.names(by,p))or p.get("abbreviated_byline"):return
    a=key(r.get("authors_raw"));s=key(r.get("source"));old=r.get("year")
    if not a or not key(by).startswith(a):return
    same=key(by)==a
    loc=key(r.get("pages"))
    x=dict(authors_raw=by.rstrip(" ,"),authors=names,year=y)
    if same and old==y:
        if (m:=re.fullmatch(r"(.{17,173})[.]\s*In\s+(\d{4}\s+[A-Z][A-Za-z \-]{10,98}\s*\([A-Z]{2,16}\))\s*\(pp[.]\s*(\d+[-–]\d+)\)[.]\s*([A-Z]{2,10})\((\d{4})\)[.]?",seq)):
            if m[5]!=y or not m[2].startswith(y)or key(m[3])!=loc or s:return
            return _patch(r,p,6,dict(x,title=m[1],source=m[2],pages=m[3],publisher=m[4]))
        if (m:=re.fullmatch(r"(.{16,174})[.]\s*([가-힣 ]{3,37}(?:연구|학보|학회지))\s*(\d+),\s*(\d+),\s*"+_LOC+r"[.]?",seq)):
            if (m[4]!=s or r.get("volume")!=m[3]or key(m[5])!=loc or
                  key(r.get("container_title"))!=key(m[1]+m[2]+m[3])):return
            return _patch(r,p,7,dict(x,title=m[1],source=m[2],container_title=m[2],volume=m[3],issue=m[4],pages=m[5]))
    journal=r"([A-Z][A-Za-z&: \-‐]{3,103})"
    m=re.fullmatch(r"([^.!?]{15,290})[.]\s*"+journal+r",\s*(?:(\d{1,4})(?:\((\d{1,3})\))?,\s*)?"+_LOC+r"[.]?(?:\s*https://doi[.]org/"+_DOI+r")?",seq)
    if not m:return
    t,b,v,u,pg,doi=m.groups()
    if (loc and loc!=key(pg)or not loc and not pg.startswith("e")or not publications._sane(t)
         or t.count("(")!=t.count(")")or key(doi)!=key(r.get("doi"))):return
    x.update(title=t,source=b,pages=re.sub(r"\s+","",pg))
    if v:x.update(volume=v)
    if u:x.update(issue=u)
    if doi:x.update(doi=doi)
    if not same and doi and u and v and loc and a==key(by.split(",")[0])and len(names)>=2 and "&"in by:
        if old==y and "“"in t and t.count("“")==t.count("”")and not s:return _patch(r,p,0,x)
        if old!=y and doi.endswith("."+old)and r.get("year")not in t and (
            not s or (s in key(by)and len(s)>=3)):
            p["doi_misread_as_year"]=old
            return _patch(r,p,4 if ":"in b else 3,x)
    if not (same and old==y and s==key(seq)and r.get("grammar")=="ambiguous_quote"
            and ("“"in t or '"'in t)and "“"not in b and not doi):return
    if not v and loc and b.startswith("Journal of "):return _patch(r,p,5,x)
    if v and not u and loc:return _patch(r,p,1,x)
    if pg.startswith("e")and v and not u:return _patch(r,p,2,x)

def _angle(r,p,full):
    m=re.fullmatch(r"([가-힣]{2,9})\s*\("+_YEAR+r"\)[.]\s*([^<>\n]{8,140})[.]\s*<([가-힣 ]{3,19})>[.,]\s*(.+)",full)
    if not m or key(r.get("authors_raw"))!=key(m[1])or r.get("year")!=m[2]:return
    x=dict(title=m[3],source=m[4]);s=key(r.get("source"))
    if w:=re.fullmatch(r"제(\d+)권\s*(\d+)호\((\d{4})\)[.]?",m[5]):
        if s or w[3]!=m[2]:return
        return _patch(r,p,8,dict(x,volume=w[1],issue=w[2]))
    if w:=re.fullmatch(r"(\d+)\((\d+)\)[.]?",m[5]):
        if ","not in m[3]or s!=key(m[3].split(",",1)[1]+m[4]):return
        return _patch(r,p,9,dict(x,volume=w[1],issue=w[2]))

def _type(r,p,full):
    m=re.fullmatch(r"([A-Z][a-zA-Z ]{3,41})[.]\s+(.{11,169}?)\s*\[(J(?:/OL)?)\][.]\s+([A-Z][A-Za-z &‐-]{4,78}),\s*"+_YEAR+
              r",\s*(\d{1,4})?\((\d{1,4})\):\s*(\d+[-–]\d+(?:\+\d+)?)[.]\s*((?:DOI-)?DOI|ISSN):\s*(\S+?)[.]?",full)
    if not m:return
    h,t,typ,src,y,v,u,g,tag,code=m.groups()
    if (key(r.get("authors_raw"))!=key(h+t+typ+src) or y!=r.get("year")or not publications._sane(t)
        or not re.fullmatch(r"[A-Z][a-zA-Z]{1,19}(?: [A-Z][a-zA-Z]{0,20}){1,4}",h)):return
    x=dict(title=t,source=src,year=y,issue=u,pages=g,authors=[h],authors_raw=h)
    if v:x["volume"]=v
    p["journal_designator"]=typ
    if tag=="ISSN":
        if not v or key(r.get("source"))!=key(v+u+g+tag+code)or "+"not in g or not re.fullmatch(r"\d{4}-\d{3}[\dX]",code):return
        p["separate_note"]=tag+":"+code
        return _patch(r,p,12,x)
    if r.get("source")or key(r.get("doi"))!=key(code)or not re.fullmatch(_DOI,code):return
    x["doi"]=code
    return _patch(r,p,11 if v else 10,x)

def _quoted(r,p,full):
    a=key(r.get("authors_raw"));s=key(r.get("source"));y=r.get("year")
    if m:=re.fullmatch(r"(.{5,110}?,\s*&\s*[^,]+,\s*[A-Z][.]),\s*([^”“]{12,174})”,\s*([A-Z][A-Za-z :&-]{3,98}),\s*"+_YEAR+r",\s*(\d{1,4})\((\d{1,3})\),\s*"+_LOC+r"[.]?",full):
        if not (names:=publications.names(m[1],p))or len(names)<2:return
        if a!=key(m[1]+m[2]+m[3])or y!=m[4]or s!=key(m[7]):return
        p["unpaired_marker"]="”"
        return _patch(r,p,13,dict(title=m[2],source=m[3],authors_raw=m[1],authors=names,volume=m[5],issue=m[6],pages=m[7]))
    if m:=re.fullmatch(r"(.{5,116}?)\.\s+"+_YEAR+r"[.]\s*(.+?) Vol[.]\s*(\d+)[.]\s*([A-Z][a-zA-Z ]+: [A-Z][A-Za-z ]+)[.]?",full):
        if key(m[1])!=a or s!=key(m[3])or y!=m[2]:return
        return _patch(r,p,14,dict(title=m[3],volume=m[4],source=m[5]))
    if m:=re.fullmatch(r"([A-Z][^,]{5,38})[.]\s*"+_YEAR+r"[.]\s*:\s*([^“,]{12,127}),\s*“\s*([A-Z][A-Za-z ]{5,75}) Vol[.]\s*(\d+)[.]\s*No[.]\s*(\d+),\s*"+_LOC+r"[.]?",full):
        if a!=key(m[1])or y!=m[2]or s!=key(m[3]+m[4])or not r.get("volume")or not r.get("issue"):return
        p["unpaired_marker"]="“"
        return _patch(r,p,23,dict(title=m[3],source=m[4],volume=m[5],issue=m[6],pages=m[7]))


def _book(r,p,full):
    a=key(r.get("authors_raw"));s=key(r.get("source"));y=r.get("year")
    if not a:return
    if m:=re.fullmatch(r"([A-Z][A-Za-z. &-]{2,60}?)\.\s*"+_YEAR+r"\.\s+([^<>*]{13,112})[.]",full):
        if y!=m[2]or a!=key(m[1]):return
        if (s==key(m[3])and r.get("grammar")=="italic"and
              re.fullmatch(r"[^*]+?\*\s*[^*]+\*[.]?",r['raw'].strip())and not re.search(r"(?:\bIn [A-Z]|ed[.]|[:;]/\s*/)",m[3])):
            p["old_source_is_title"]=True
            return _patch(r,p,15,dict(title=m[3]))
        if not s and m[3].endswith(y)and re.match(r"(?i)^(?:Speech|Address|Statement)\b",m[3]):
            return _patch(r,p,22,dict(title=m[3]))
    if (m:=re.fullmatch(_BY+r"\s*\("+_YEAR+r"\)[.]\s*([A-Z][A-Za-z &'-]{5,60}[Rr]eport \2)[.]?",full)):
        if (s or key(m[1].split(",")[0])!=a or m[2]!=y or not (authors:=publications.names(m[1],p))
               or len(authors)<2 or p.get("abbreviated_byline")):return
        return _patch(r,p,16,dict(title=m[3],authors_raw=m[1].strip(),authors=authors))
    if not r.get("layout")=="en_manual":return
    m=re.fullmatch(r"([A-Z][A-Za-z-]{2,24}),\s*((?:[A-Z][.]\s*){1,3}),\s*(.{11,247}?)(?:,|[.])\s*"+_YEAR+r"[.]?",full)
    if not m or key(m[1])!=a or m[4]!=y:return
    h=m[1]+", "+m[2].strip();t=m[3]
    x=dict(authors_raw=h,authors=[h])
    if (v:=re.fullmatch(r"([^,]{7,121}),\s*([A-Z][A-Za-z ]+Press,\s*[A-Za-z ]+,\s*[A-Z]{2})",t))and s==key(v[1]):
        return _patch(r,p,17,dict(x,title=v[1],source=v[2]))
    if (v:=re.fullmatch(r"([^,]{14,130}),\s*((?:[A-Z][.] ){2}[A-Z][a-zA-Z]+)",t))and s==key(v[1]):
        return _patch(r,p,18,dict(x,title=v[1],source=v[2]))
    if (v:=re.fullmatch(r"(.{9,126}\s(\d{3,4}-\d{4}) A[.] D[.]),\s*([A-Z][a-z]+ (?:[A-Z][.] ){2}[A-Z][a-zA-Z]+)",t)):
        if not s and key(v[2])==key(r.get("pages")):
            p.update(range_inside_book=r["pages"],unverified_prior_locator=dict(pages=r["pages"]))
            return _patch(r,p,19,dict(x,title=v[1],publisher=v[3]))
    if (v:=re.fullmatch(r"([^,]{8,100}),\s*(\d+[.]\s*Aufl[.])",t))and s==key(v[1]):
        p.update(separate_note=v[2],old_source_is_title=True)
        return _patch(r,p,21,dict(x,title=v[1]))
    if (s==key(t)and not re.search(r"[,;/{}<>]|ISBN|Retrieved|https?",t)and
           re.match(r"^[A-ZÀ-Þ][a-zà-ÿ]{1,21}\s+",t)and len(t.split())>=4):
        p["old_source_is_title"]=True
        return _patch(r,p,20,dict(x,title=t))

def propose(r,p):
    text=p["full_text"]
    if (r.get("title")or not r.get("year")or r.get("et_al")or r.get("manual")or r.get("source_review")
        or key(text)!=key(r["raw"])or len(text)>670 or r.get("num")):return
    return _serial(r,p,text)or _angle(r,p,text)or _type(r,p,text)or _quoted(r,p,text)or _book(r,p,text)

