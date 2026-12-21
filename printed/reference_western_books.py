"""Take a Latin-script date-final heading as a second reading.
The input slot is bound to the complete physical statement, or to the only
imprint on the continuation of a chapter. No name vocabulary or match table.
"""
from collections import Counter,defaultdict
from copy import deepcopy
import re
from printed.reference_pages import plain,key
from printed.reference_sequence import _provenance
from printed import reference_publications as pub
from printed import reference_closing as core
from printed import reference_terminal_rows as bands

NAMES=("end_imprint_above_pageturn","end_editors_above_pageturn",
       "end_given_as_title","end_list_inside_title","end_person_before_book",
       "end_year_in_manual","end_quote_after_initials","end_group_inside_title",
       "end_native_marks_roman","end_date_after_editor","end_full_title_after_initial",
       "end_quoted_clause_before_article","end_german_initials","end_german_multi_clause",
       "end_german_edition","end_german_compilers","end_german_contributor",
       "end_native_elision","end_edition_imprint","end_italics_volume",
       "end_italics_part","end_chapter_in_collected_works","end_dissertation","end_edition_editors",
       "end_slashed_names","end_invited_author")
LATIN=re.compile(r"^[A-ZÀ-Ž][A-Za-zÀ-ž ’.\-']{0,57}[,.]")
_F=r"[A-ZÀ-Ž][a-zà-žA-Z’'\-]{1,26}"
_G=r"(?:"+_F+r"(?: "+_F+r"| [A-Z]\.)?|(?:[A-Z]\.\s?){1,3})"
_PERSON=r"(?:"+_F+r",\s*"+_G+r")"
_YEAR=r"(?:18|19|20)\d{2}"
_CITY=r"[A-ZÀ-Ž][A-Za-zÀ-ž /'\-]{1,40}"
_NAME=r"[A-ZÀ-Ž][A-Za-zÀ-ž &’./'\-]{1,75}"
_LOCAL=_CITY+r":\s*"+_NAME
_PRESS=r"[A-Za-zÀ-ž &.’'\-]+(?:Press|Books|Publishing|Publishers|Publication(?:s)?|Ltd[.]?|Verlag)"
def _one(s):
    return dict(authors_raw=s,authors=[s])
def _author(r):
    return (r.get("grammar")=="noquote"and r.get("layout")=="en_manual" and
        r.get("authors_raw")and r.get("authors")and len(r["authors"])==1 and
        key(r["authors"][0])==key(r["authors_raw"]))
def _turn(f,p,r):
    """The imprint on the second page is in hanging position. Earlier
    author, title, name of book and editorship must close without a gap.
    """
    m=p["page"];k=p["at"]
    if (m<2 or p["column"]!=0 or k!=1 or len(p.get("rows")or[])!=1 or r.get("source")
        or r.get('grammar')!='noquote'or r.get('layout')!='en_manual'or not r.get('authors_raw')or
        key(''.join(r.get('authors')or[]))!=key(r['authors_raw'])or not r.get("title")or p["heading_section"]["page"]>=m):return
    match=re.fullmatch(r"([A-Z][A-Za-z ]{2,91}?)\s*,\s*("+_LOCAL+r"),\s*("+_YEAR+r")\.?",p["full_text"])
    if not match or key(match[1])!=key(r["authors_raw"]) or key(match[2])!=key(r["title"])or match[3]!=r.get("year"):return
    a=f.at(m-1);b=f.at(m)
    if (len(a["columns"])!=1 or len(b["columns"])!=1 or
        max(abs(a[z]-b[z])for z in ("width","height"))>3):return
    col=a["columns"][0];current=b["columns"][0]
    if len(col)<6 or len(current)<5:return
    row=current[1];s=row["size"];nexthead=current[2]
    left=col[-2:];x=left[0]["box"][0]
    if (not .78*a["height"]<left[1]["baseline"]<.94*a["height"] or
        not (.06<current[0]["baseline"]/b['height']<.14 and current[0]["size"]<s*.96 and
             .11<row["baseline"]/b["height"]<.208)or
        not 1.2*s<row["box"][0]-x<5*s or abs(x-nexthead["box"][0])>.48*s or
        abs(left[1]["box"][0]-row["box"][0])>.42*s or
        max(abs(z["size"]-s)for z in [*left,nexthead])>.8 or
        not .6*s<left[1]["baseline"]-left[0]["baseline"]<2.5*s or
        not .6*s<nexthead["baseline"]-row["baseline"]<2.5*s or
        not re.search(r"[“‘]",nexthead["text"])or not re.search(_YEAR," ".join(u["text"]for u in current[2:7]))):return
    first=plain(" ".join(t["text"]for t in left));h=key(first)
    if f.locate(m-1,h)!=(0,len(col)-2,len(col)-1,0,0):return
    if len(votes:=f.ocr(m-1,h))<2:return
    if u:=re.fullmatch(r"("+_PERSON+r"),\s*“([^“”]{8,179})”,\s+In\s+("+_PERSON+r")\s*\(ed\.\),\s*([A-Z][A-Za-z\, :\-]{5,128})",first):
        people,title,ed,part=u.groups();book=part+" "+match[1];code=0
    elif u:=re.fullmatch(r"([A-Z]\. "+_F+r"),\s*(Chapter \d{1,3}:\s*[^.,]{5,185}),\s*in:\s*([a-zA-ZÀ-ž /-]{7,201})\s+\(eds\.\),",first):
        people,title,ed=u.groups();book=match[1];code=1
        if not all(2<=len(name.split())<=5 for name in ed.split("/"))or len(ed.split("/"))<2:return
    else:return
    occ=bands.sh._neighbours(col,len(col)-2,2,s)
    if not occ:return
    p.update(page=m-1,at=len(col)-2,first_page=m-1,last_page=m,next_column=0,next_at=k,style="page",
       first=left,tail=p.pop("rows"),ocr_first=votes,ocr_tail=p.pop("ocr"),relocated=True,
       full_text=first+" "+p["full_text"],left_peers=occ,neighbor=col[occ[-1]],right_peer=nexthead,
       following_header=current[0],partial_names=r["authors_raw"])
    return code,dict(_one(people),title=title,source=book,container_title=book,editor=ed.strip(),publisher=match[2])


def _publishers(f,p,r):
    """Surname in the author field and a forename in the title. Require a
    second title before a closed imprint, not just two neighboring commas.
    """
    by=key(r.get("authors_raw"));t=key(r.get("title"));s=key(r.get("source"))
    if not t or not s or not _author(r):return
    u=p["full_text"]
    if q:=re.fullmatch(r"("+_F+r"),\s*("+_G+r")(\s*\(eds?\.\))?,\s*([A-Z][a-zA-ZÀ-ž ,&?:’'!\-]{5,160}?)(?:,\s+|\.\s+)("+_LOCAL+r"[.]?|"+_PRESS+r"),\s*("+_YEAR+r")[.]?",u):
        last,given,eds,title,press,_=q.groups()
        lead=given.strip()+(eds or"")
        if (by!=key(last)or t!=key(lead) or s not in (key(title),key(title+press)) or
            not pub._sane(title)or title.endswith((","," "))or title.startswith(("In ","In: "))or
            not title[0].isupper() or len(title.split())<2):return
        if ","in title and not (", and"in title or " and "in title and ":"in title):return
        unit=last+", "+given.strip()
        x=dict(_one(unit),title=title,source=press,publisher=press)
        if eds:p["separate_note"]=eds.strip();x["editor"]=unit
        if ","in title:return 3,x
        return 2,x
    if q:=re.fullmatch(r"("+_F+r"),\s*("+_F+r")\.\s*([A-Z][A-Za-z \-]{8,97})\.\s*("+_PRESS+r"),\s*"+_YEAR+r"\.",u):
        if by==key(q[1])and t==key(q[2])and s==key(q[3]+q[4]):
            return 2,dict(_one(q[1]+", "+q[2]),title=q[3],source=q[4],publisher=q[4])
    if q:=re.fullmatch(r"("+_F+r", [A-Z]\.) ("+_YEAR+r")\. ([A-Z][a-zA-Z &\-]{6,150})\. ("+_PRESS+r"|[A-Z][A-Za-z &\-]{3,52} Corp), ("+_CITY+r", [A-Z]{2}), ("+_YEAR+r")",u):
        if by==key(q[1].split(",")[0])and q[2]==q[6]and t==key(q[1].split(",")[1]+q[2]+q[3]+q[4])and s==key(q[5].split(",")[0]):
            p["publication_place"]=q[5]
            return 5,dict(_one(q[1]),title=q[3],source=q[4]+", "+q[5],publisher=q[4])
    if q:=re.fullmatch(r"((?:Ministry|Department|Office) of [A-Za-z ]{3,25}), ([A-Za-z ]{3,41} & [A-Za-z ]{3,39}), ([A-Z][A-Za-z ]+ "+_YEAR+r")\. (Government of [A-Za-z ]+), ("+_YEAR+r")\.",u):
        if by==key(q[1])and t==key(q[2])and s==key(q[3]+q[4])and q[3].split()[0]==q[4].split()[-1]:
            p["reference_period"]=q[3].split()[-1];p["group_byline"]=True
            return 7,dict(_one(q[1]+", "+q[2]),title=q[3],publisher=q[4],source=q[4])
    if q:=re.fullmatch(r"("+_F+r"),\s*("+_G+r")(\(\d{4}[a-f]\))?,\s*([『「\uf000\U000f0854])([^「」『』\uf000\U000f0854\U000f0855]{3,121})([』」\uf000\U000f0855]),\s*([가-힣 ]{2,24}(?:역|옮김)(?:\([가-힣 ]{2,10}\))?),\s*([가-힣 ]{2,7}: [가-힣 ]{2,22}),\s*("+_YEAR+r")\.",u):
        a,b,c,left,title,right,trans,place,year=q.groups()
        if left+right not in ("『』","「」","\uf000\uf000","\U000f0854\U000f0855"):return
        if not (by==key(a)and t==key(b+(c or ""))and s==key(title)and re.search(r"[가-힣]",title)):return
        if c:
            if year not in c:return
            p["printed_year_suffix"]=c
        p["outer_brackets"]=[left,right];p["translator_statement"]=trans
        return 8,dict(_one(a+", "+b.strip()),title=title,source=place,publisher=place)
    if q:=re.fullmatch(r"("+_PERSON+r"),\s+([A-Z][A-Za-zÀ-ž ,]{14,182}),\s*(Dissertation [A-Z][A-Za-zÀ-ž \-]{2,30})\s+"+_YEAR+r"\.",u):
        if by==key(q[1].split(",")[0])and t==key(q[1].split(",")[1])and s==key(q[2].split(",")[0])and " "in q[2]:
            return 22,dict(_one(q[1]),title=q[2],source=q[3])

def _book_as_author(p,r):
    if (r.get("grammar")!="noquote"or r.get("source")or r.get("layout")!="en_manual"or
        not r.get("title")or not r.get("authors_raw")or not r.get("authors")):return
    u=p["full_text"];t=key(r['title']);a=key(r["authors_raw"])
    if q:=re.fullmatch(r"("+_F+" "+_F+r")\. ([A-Z][a-zA-Z \-]{12,114}), ("+_PRESS+r"), "+_YEAR+r"\.",u):
        if a==key(q[1]+q[2])and t==key(q[3]) and q[1].split()==r["authors"][:2]and len(r["authors"])>=6:
            return 4,dict(_one(q[1]),title=q[2],source=q[3],publisher=q[3])
    if q:=re.fullmatch(r"([A-Z][a-zA-Z., &\-]{4,159}),\s*‘([^‘’]{9,212})’\s*\(("+_YEAR+r")\)\.",u):
        names=re.split(r", | and ",q[1])
        if not (2<=len(names)<=12 and key(names[0])==a and key(names[1])==t and
                all(re.fullmatch(r"(?:[A-Z]\. ?){1,3}"+_F,z)for z in names)):return
        return 6,dict(authors=names,authors_raw=q[1],title=q[2])
    if q:=re.fullmatch(r"("+_F+r"), ((?:"+_F+r"|[A-Z]\.) [A-Z]\.) ([A-Z][A-Za-z0-9 :\-–]{4,130})\. ("+_LOCAL+r"), "+_YEAR+r"\.",u):
        if key(q[1])==a and key(q[2]+q[3]+q[4])==t and len(r["authors"])==1:
            return 10,dict(_one(q[1]+", "+q[2]),title=q[3],source=q[4],publisher=q[4])


def _editor(p,r):
    by=key(r.get("authors_raw"));t=key(r.get("title"));s=key(r.get("source"))
    if not (by and t and s):return
    u=p["full_text"]
    if r.get("grammar")=="quoted":
        q=re.fullmatch(r"(("+_F+r", "+_F+r") & ("+_F+r", "+_F+r")),\s*(“([^“”]{5,130})”:\s*([a-z][A-Za-z ’\-]{7,179})), in: ([A-Z][A-Za-z &\-]{7,85}), (\d{1,3})\((\d{1,2})\), ([A-Z][a-z]{2,10}) "+_YEAR+r"\.",u)
        if (q and r.get("layout")=="en_journal"and by==key(q[1])and t==key(q[5])and
            s==key(q[6]+u[u.index(", in:"):].split(p["year"])[0])and
            key("".join(r.get("authors")or[]))==key(q[1])and not r.get("volume") and not r.get("issue")):
            p.update(separate_note=q[10],inner_quote=q[5])
            return 11,dict(title=q[4],authors=[q[2],q[3]],source=q[7],volume=q[8],issue=q[9])
        return
    if not _author(r):return
    if m:=re.fullmatch(r"("+_F+r"), ("+_F+r") (\(eds?\.\)), ([A-Z][a-zA-ZÀ-ž !?:'\-0-9]{9,191}), ("+_LOCAL+r"), "+_YEAR+r"[.]",u):
        if by!=key(m[1])or t!=key(m[2]+m[3])or s!=key(m[4]):return
        author=m[1]+", "+m[2];p["separate_note"]=m[3]
        return 9,dict(_one(author),editor=author,title=m[4],publisher=m[5],source=m[5])
    if m:=re.fullmatch(r"("+_F+r"), ((?:[A-Z]\.\s?){1,3})외,\s*([A-Z][A-Za-z ’‘\-]{8,146}),\s*([A-Z][A-Za-z &\-]{3,75}),\s*(\d{1,3}),\s*"+_YEAR+r"\.",u):
        if not(by==key(m[1])and t==key(m[2]+"외")and s==key(m[3])and not r.get("volume")):return
        a=m[1]+", "+m[2].strip()
        p["abbreviated_byline"]=True
        return 17,dict(authors_raw=a+" 외",authors=[a],et_al=True,title=m[3],source=m[4],volume=m[5])
    if m:=re.fullmatch(r"("+_F+r"), ((?:[A-Z]\. ?){2,4}), ([A-Z][a-zA-ZÀ-ž \-]{6,90}), in ([\wÀ-ž. ]{8,118} \d{1,2}), ("+_F+r": "+_F+r"\.), "+_YEAR+r"\.",u):
        if by!=key(m[1])or t!=key(m[2])or s!=key(m[3])or not key(m[4]).startswith(t+by):return
        return 21,dict(_one(m[1]+", "+m[2].strip()),title=m[3],source=m[4],container_title=m[4],publisher=m[5])

def _balanced(t):
    if "„"in t:
        if not re.fullmatch(r"[^“”„]*„[^“”„]{1,91}“[^“”„]*",t):return
        t=t.replace("„","“").rsplit("“",1)
        return pub._sane("”".join(t))
    return pub._sane(t)
def _continental(p,r):
    if not _author(r)or not r.get("title")or not r.get("year"):return
    # A surname and a capital initial terminate before a colon.
    # A location and a separate publisher terminate before the closing year.
    u=p["full_text"];a=key(r["authors_raw"]);t=key(r["title"]);s=key(r.get("source"))
    if not key(u).startswith(a+t+s):return
    if m:=re.fullmatch(r"("+_F+r"), ([A-Z]\.): ([A-Z][A-Za-zÀ-ž \-:]{5,105})\. Hrsg\. v\. ((?:[A-Z]\. "+_F+r"/){1,6}[A-Z]\. "+_F+r")\. ([A-Z][a-zà-ž]{2,14}, [a-zà-ž]{4,17} Auflage)\. ("+_LOCAL+r") "+_YEAR+r"\.",u):
        if key(m[1])!=a or not s or s!=key(m[5].split(",")[1]+m[6]):return
        p["separate_note"]=m[5]
        return 23,dict(_one(m[1]+", "+m[2]),title=m[3],editor=m[4],publisher=m[6],source=m[6])
    if m:=re.fullmatch(r"(("+_F+r", [A-Z])/ ("+_F+r", [A-Z]\.) ("+_F+r", [A-Z]\.)): ([A-Z][A-Za-zÀ-ž :\-]{12,137})\. ("+_LOCAL+r") "+_YEAR+r"\.",u):
        if a!=key(m[2].split(',')[0])or t!=key(m[2].split(',')[1]+m[3].split(',')[0])or s!=key(m[3].split(',')[1]+m[4].split(',')[0]):return
        p["preserved_source_note"]=m[1]
        return 24,dict(authors_raw=m[1],authors=list(m.groups()[1:4]),title=m[5],publisher=m[6],source=m[6])
    m=re.fullmatch(r"("+_F+r"), ([A-Z]\.(?:-[A-Z]\.| [a-z]\.)?)(?:/("+_F+r", [A-Z]\.) (\(Hrsg\.\)))?: (.{7,334}?)\. ("+_LOCAL+r") ("+_YEAR+r")\.",u)
    if not m or m[7]!=r["year"]or a!=key(m[1])or not t.startswith(key(m[2])):return
    if r.get("source")and not s:return
    title=m[5];publ=m[6]
    if not key(u).startswith(a+t+s)or not re.fullmatch(r"[A-ZÀ-Ž\d][^/()]{5,334}",title)or not _balanced(title):return
    if re.search(r"(?i)(?:\bin: |\bs[.]\s*\d+|[.] [A-Z]\.|\b(?:Hrsg|hg|aufl)[.]?\s)",title):return
    original=m[1]+", "+m[2]
    x=_one(original)
    kind=13 if ". "in title or ","in title else 12
    if m[3]:
        if not m[4]or not s or not key(m[2]+m[3]).startswith(t):return
        editors=original+"/"+m[3]
        x=dict(authors=[original,m[3]],authors_raw=editors,editor=editors)
        p["separate_note"]=m[4];kind=15
    elif extra:=re.fullmatch(r"(.{6,282})\. ((?:\d{1,2}\. Aufl|Aufgezeichnet von "+_F+" "+_F+"))",title):
        title=extra[1];p["separate_note"]=extra[2]+"."
        kind=14 if extra[2][0].isdigit()else 16
    if not m[3]and not (t==key(m[2]+m[5]+publ)or key(m[2]+m[5]).startswith(t)and s):return
    if not title or title.endswith((",",":"))or "Aufl" in title or "Aufgezeichnet von"in title:return
    return kind,dict(x,title=title,source=publ,publisher=publ)

def _edition(p,r):
    u=p["full_text"];a=key(r.get("authors_raw"));t=key(r.get("title"));s=key(r.get("source"))
    if not (a and t):return
    if r.get("grammar")=="italic":
        if s or r["raw"].count("*")!=2 or key(r["raw"].split("*")[1])!=t:return
        if m:=re.fullmatch(r"("+_PERSON+r"),\s*([A-Z][A-Za-zÀ-ž ,\-&]{7,157}), Vol[.]\s*(\d{1,3}), ("+_LOCAL+r"), "+_YEAR+r"\.",u):
            if a!=key(m[1])or t!=key(m[2])or m[3]!=r.get("volume"):return
            return 19,dict(source=m[4],publisher=m[4])
        if m:=re.fullmatch(r"("+_F+r", "+_F+r" tr\.),\s*([A-Z][A-Za-zÀ-ž :\-&]{7,158}), (Part \d{1,2}, \d{1,2}(?:st|nd|rd|th) ed\.), ("+_LOCAL+r"), "+_YEAR+r"\.",u):
            if a!=key(m[1])or t!=key(m[2])or r.get("volume"):return
            p["separate_note"]=m[3];p["translator_statement"]=m[1]
            return 20,dict(source=m[4],publisher=m[4])
        return
    if not (_author(r)and s and key(u).startswith(a+t+s)):return
    if m:=re.fullmatch(r"("+_F+r", "+_F+r" [A-Z]\.), & ("+_F+" "+_F+r"), ([A-Z][a-zA-Z ]{5,128}), ("+_F+r", "+_CITY+r"), "+_YEAR+r"\.",u):
        if a==key(m[1].split(',')[0])and t==key(m[1].split(',')[1])and s==key(m[2]):
            p["preserved_source_note"]=m[4]
            return 25,dict(authors_raw=m[1]+", & "+m[2],authors=[m[1],m[2]],title=m[3],source=m[4])
    m=re.fullmatch(r"("+_F+r"), ((?:[A-Z]\. ?){1,3})(?: ?(외|\(Ed\.\))|, & ("+_F+r", (?:[A-Z]\. ?){1,3}))?, ([A-Z][^.,]{7,153}), (\d{1,2}(?:st|nd|rd|th) ed\.), ("+_NAME+r"), "+_YEAR+r"\.",u)
    if not m or a!=key(m[1])or t!=key(m[2]+(m[3]or "")):return
    who=m[1]+", "+m[2].strip()
    x=_one(who)
    if m[4]:
        if s!=key(m[4].split(",")[0]):return
        x.update(authors_raw=who+", & "+m[4],authors=[who,m[4]])
    elif s!=key(m[5]):return
    if m[3]=="외":
        p["abbreviated_byline"]=True
        x.update(authors_raw=who+" 외",et_al=True)
    elif m[3]:
        x["editor"]=who;p["editor_label"]=m[3]
    p["separate_note"]=m[6]
    return 18,dict(x,title=m[5],source=m[7],publisher=m[7])
def _assign(f,p,r):
    return (_turn(f,p,r)or _editor(p,r)or _continental(p,r)or _edition(p,r)
        or _publishers(f,p,r)or _book_as_author(p,r))


def _eligible(r):
    return (core._eligible(r)and r.get("year")and r.get("authors_raw")and r.get("title")
        and r.get("authors")and not r.get("et_al")and not r.get("num")and not any(r.get(k)
             for k in ("pages","doi","publisher","container_title","editor","issue","notice_no"))
        and LATIN.match(plain(r["raw"])[:66])and not re.search(r"(?i)://|\bavailable\b|retrieved|accessed",r["raw"])
        and re.search(r"\b"+re.escape(str(r["year"]))+r"\b[).]*\s*$",r["raw"]))
def _check(items,i,x,p):
    r=items[i];s=key(p['full_text']);new=dict(r,**x)
    if not _balanced(new["title"])or len(key(new["title"]))<4:return
    if not new.get("authors_raw")or not new.get("authors")or not new.get("year"):return
    if any(key(new[k])not in s for k in core._FIELDS if new.get(k)):return
    if any(not key(v)or key(v)not in key(new["authors_raw"])for v in x.get("authors",[])):return
    # Preserve all complete alternate slots. A second occurrence number or
    # a year shared with another work does not by itself establish identity.
    if r.get("volume")and x.get("volume")and r["volume"]!=x["volume"]:return
    for j,t in enumerate(items):
        if i==j:continue
        if key(t.get("raw"))in (s,key(r["raw"])):return
        if key(new["title"])==key(t.get("title")) and (t.get("year")==new["year"]or t.get("page")==p["page"]):return
        if t.get("year")==new["year"]and key(t.get("authors_raw"))==key(new["authors_raw"])and key(new["title"])in key(t.get("title")):return
    if any(t!=t.strip()for k,t in x.items()if isinstance(t,str)):return
    return True
def _publications(f,items):
    scope=bands.sh.section(f,items)
    if not scope:return []
    if not hasattr(f,"roman_final_year"):f.roman_final_year={}
    if scope not in f.roman_final_year:f.roman_final_year[scope]=bands._read(f,scope,LATIN)
    return f.roman_final_year[scope]
def _read(f,items):
    raw=defaultdict(list);claims=defaultdict(list)
    for i,r in enumerate(items):raw[key(r.get("raw"))].append(i)
    for orig in _publications(f,items):
        indices=raw.get(key(orig["full_text"]),[])
        if len(indices)!=1:continue
        i=indices[0];r=items[i]
        if not (_eligible(r)and orig["year"]==r["year"]and r["page"]==orig["page"]):continue
        votes=orig.get('ocr')or orig.get("ocr_first")
        if sum(r["uid"]in ids for ids in votes.values())<2:continue
        loc=_provenance(f,r["page"],orig)
        if not loc or loc[0]!=r["uid"]:continue
        p=deepcopy(orig)
        if not (q:=_assign(f,p,r)):continue
        code,x=q
        if not _check(items,i,x,p):continue
        p.update(mode="western_imprint",heading=x.get("authors_raw",r["authors_raw"]),
          expected=x,comparison="closing_year_and_publication_boundaries")
        patch={k:v for k,v in x.items()if r.get(k)!=v}
        if patch:claims[i].append((NAMES[code],patch,p))
    return {i:u[0]for i,u in claims.items()if len(u)==1}

def route(f,items):
    if not getattr(f,"read_units",None)or not any(_eligible(r)for r in items):return {}
    if not hasattr(f,"western_imprints"):f.western_imprints={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
          tuple(repr(r.get(k))for k in core._FIELDS+("authors","layout","grammar")),bool(r.get("printed_structure")),
          bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.western_imprints:f.western_imprints[sig]=_read(f,items)
    return f.western_imprints[sig]

