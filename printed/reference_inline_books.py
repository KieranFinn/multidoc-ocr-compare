"""Read a complete non-serial statement before interpreting interior commas.
Requires a physical author-date band, an exact existing raw record at this
location, independent transcriptions, and a closed publishing statement.
"""
from copy import deepcopy
from collections import defaultdict,Counter
import re
from printed.reference_pages import key,plain
from printed.reference_sequence import _provenance
from printed import reference_date_rows as bands
from printed import reference_publications as pub
from printed import reference_split_edition as frag

NAMES=("inline_type_run","inline_repeat_agency","inline_quoted_collection",
       "inline_legacy_book_marks","inline_repeated_release",
       "inline_chapter_comma","inline_chapter_intro","inline_chapter_pages_at_end",
       "inline_chapter_editor","inline_chapter_place","inline_chapter_proceedings",
       "inline_chapter_without_editor","inline_editor_edition",
       "inline_translator_original","inline_translator_collection",
       "inline_translator_journal","inline_translator_before_date")
_LOC=r"[A-Z][A-Za-z'&+\-, ]{1,58}:\s*[A-Z][A-Za-z'&+\-, ]{1,81}"
_PRESS=r"[A-Z][A-Za-z'&+\-, ]{1,85}"
_PAGES=r"[1-9]\d{0,3}[\-–~][1-9]\d{0,3}"
_EDITION=r"(?i:(?:(?:\d+(?:st|nd|rd|th)|Updated|Rev[.]) ed[.]))"
_IND=r"[A-ZÀ-Ž][\wÀ-ž.\- ,&’'Å]{1,165}?"
_CUE=re.compile(r"(?P<t>[A-ZÀ-Ž].{4,338}?)\.\s+In\s+(?P<ed>"+_IND+r")\s*\((?i:E\s?ds?\.)\)[,.]?\s+(?P<end>.{5,475})$")
def _style(f,p,t,s):
    # One closed, nonempty type run, bounded by the same face on both sides.
    block=p.get("rows")
    if not block or len(block)!=1 or not getattr(f,"style_reader",None):return
    a,b,c,d=block[0]["box"];e=block[0]["size"]*.25
    spans=[v for v in f.style(p["page"]) if abs(v[3][1]-b)<e and v[3][0]>=a-e and v[3][2]<=c+e and key(v[0])]
    spans.sort(key=lambda v:v[3][0])
    if len(spans)!=3:return
    x,y,z=spans
    if (key(y[0])!=key(t)or key(z[0])!=key(s)or key(x[0])!=key(p["byline"]+p["year"])or
        x[2]!=z[2] or x[2]==y[2]or not y[2]or
        max(abs(x[3][2]-y[3][0]),abs(y[3][2]-z[3][0]))>e*3):return
    return spans
def _native(f,p,r):
    if r.get("pages")or not r.get("source")or r.get("grammar")!="noquote":return
    u=p["rest"];t=key(r["title"]);s=key(r["source"])
    if not t or not s or ","not in u or key(u.split(",")[0])!=t or not key(u).startswith(t+s):return
    if m:=re.fullmatch(r"([가-힣 ]{3,40},\s*[가-힣 ]{2,44})\.\s+([가-힣]{2,15})[.]",u):
        if not (spans:=_style(f,p,m[1],m[2])):return
        p.update(contrasting_type=spans)
        return 0,dict(title=m[1],source=m[2],publisher=m[2])
    if m:=re.fullmatch(r"([가-힣 ]{3,26},\s*[가-힣\d ]{6,68}\s*\([가-힣 ]{1,15}\))\.\s+(\d{4}[.]\d{1,2}[.]\d{1,2}[.])\s+([가-힣]{2,28})[.]",u):
        if m[2][:4]!=p["year"]or key(m[3])!=key(p["byline"]):return
        p.update(separate_note=m[2])
        return 1,dict(title=m[1],source=m[3],publisher=m[3])
    if m:=re.fullmatch(r"([가-힣 ]{3,24},\s*[가-힣 ]{5,67}[?])\.\s+([가-힣 ]{3,35}),\s*<([가-힣 ]{3,64})>\.\s*([가-힣]{2,7}:\s*[가-힣 ]{2,20})\.",u):
        if not s.endswith(key(m[2])):return
        name=frag._spaces(f,p,"container_title",m[3])
        p.update(preserved_source_note=m[2])
        return 2,dict(title=m[1],source=name,container_title=name,publisher=m[4])
    if m:=re.fullmatch(r"([\ue000-\uf8ff\U000f0000-\U000ffffd])([가-힣 ]{2,32},\s*[가-힣 ]{2,43})([\ue000-\uf8ff\U000f0000-\U000ffffd])\.\s+([가-힣]{2,8}:\s*[A-Za-z가-힣 ]{2,29})\.",u):
        if not (ord(m[3])==ord(m[1])+1 and p["byline"].endswith("역")and "저." in p["byline"]):return
        if not p.get("rows"):return
        def printed_pairs():
            for z in f.at(p["page"])["columns"][p["column"]]:
                if z in p["rows"]:continue
                if re.search(re.escape(m[1])+r"[^.]{2,80}"+re.escape(m[3])+r"[.]\s*[가-힣]{2,9}:",z["text"]):yield z
        if not (examples:=list(printed_pairs())):return
        p.update(outer_brackets=[m[1],m[3]],same_style_example=examples[0])
        return 3,dict(title=m[2],source=m[4],publisher=m[4])
    if r.get("layout")=="url":
        m=re.fullmatch(r"([A-Z][A-Za-z ]{2,26},\s*[A-Za-z’' \-]{18,108})\.\s+(Retrieved [A-Z][a-z]+ \d{1,2}, (\d{4}), from [a-z]+): \1(%0[Aa]Read more [a-z]?https?://\S{24,350})",u)
        if not m or m[3]!=p["year"]or u.count(m[1])!=2:return
        p.update(access_locator=m[4],separate_note=m[2])
        return 4,dict(title=m[1],source=m[4].split("Read more ")[1])


def _clean(t):
    return (pub._sane(t)and len(key(t))>=4 and not re.search(r"(?i)(?:\b(?:and|with|via|to|as|in|of|or|the)|[,:/;])$|[.] In |[.] [A-Z][.]",t))
def _chapter(p,r,standalone=False):
    """Return chapter, book, credits and imprint as different roles.
    An existing title exactly naming a containing book is handled only in
    the separate review path. The extraction result keeps that reading.
    """
    u=p["rest"]
    if u.count(". In ")+u.count(". in ")!=1 or "retrieved"in u.casefold():return
    if locator:=re.search(r"\s+(https?://[a-z.A-Z0-9/=?_&%\-]+)$",u):
        p["access_locator"]=locator[1];u=u[:locator.start()]
    t=key(r["title"]);s=key(r.get("source"))
    if not t or t not in key(u)or (s and s not in key(p['full_text'])):return
    m=_CUE.fullmatch(u)
    if not m:
        if r.get("grammar")!="noquote"or not r.get("pages"):return
        k=re.fullmatch(r"([A-Z][a-zA-Z’' \-]{9,256})\.\s+[Ii]n\s+([A-Z][A-Za-z \-]{4,176}),\s*pp[.]\s*("+_PAGES+r")\.\s+("+_PRESS+r")\.",u)
        if (not k or t!=key(k[1]+"in"+k[2])or s!=key("pp"+k[3]+k[4])or
             key(k[3])!=key(r["pages"]) or not (_clean(k[1])and _clean(k[2]))):return
        return 11,dict(title=k[1],container_title=k[2],source=k[2],publisher=k[4])
    b=m["t"];ed=m["ed"];tail=m["end"]
    if (not _clean(b)or not pub._sane(ed)or re.search(r"[\d;!?]",ed) or not re.search(r"[A-ZÀ-Ž][.]",ed)
        or not re.search(r"[A-ZÀ-Ž][a-zà-ž]{1,}",ed)or ed.strip()!=ed):return
    pg=None;edition=None;volume=None;code="inner"
    if k:=re.fullmatch(r"(.{3,248}?)\s+\((?:("+_EDITION+r"),\s*)?pp[.]\s*("+_PAGES+r"|\d{1,4} \d{1,4})\)\.\s*("+_LOC+r"|"+_PRESS+r")\.?",tail):
        c,edition,pg,y=k.groups()
        if " "in pg:
            if not (r.get("pages")and re.fullmatch(_PAGES,r["pages"])and re.split(r"[-–~]",r["pages"])==pg.split()):return
            p["unresolved_printed_page_range"]=pg
    elif k:=re.fullmatch(r"([^.;]{4,203})\.\s*("+_LOC+r"|"+_PRESS+r"),\s*("+_PAGES+r")\.?",tail):
        c,y,pg=k.groups();code="last"
    elif k:=re.fullmatch(r"(Proceedings [^.;]{12,240}),\s*(\d{1,3}),\s*("+_PAGES+r")\.\s*("+_LOC+r")\.?",tail):
        c,volume,pg,y=k.groups();code="volume"
    elif k:=re.fullmatch(r"([^.;()]{4,210})\.\s*("+_LOC+r")\.?",tail):
        c,y=k.groups();code="press"
    else:return
    if (not _clean(c)or not pub._sane(y)or c.strip()!=c or not re.match(r"[A-ZÀ-Ž]",c)
            or re.search(r"(?i)[(]pp[.]|https?:|[.]\s|[?] |[(]\d+(?:st|nd|rd|th) ed",c)
            or key(r.get("pages"))!=key(pg)):return
    if pg:
        limits=[int(z)for z in re.split(r"[~–\- ]",pg)]
        if limits[0]>=limits[1]:return
    if edition:p["separate_note"]=edition
    x=dict(title=b,container_title=c,source=c,editor=ed,publisher=y)
    if re.search(r", [A-Z]{2,4}$",y):p["publication_place"]=x.pop("publisher")
    if volume:x["volume"]=volume
    if t==key(c)and t!=key(b):
        if standalone and r.get("grammar")=="italic"and key(b)in s and key(ed)in s:
            return "separate",x
        return
    if key(b).startswith(t)and t!=key(b):
        if r.get("grammar")!="noquote"or ","not in b or key(b.split(",")[0])!=t or not s or not key(u).startswith(t+s):return
        return 5,x
    if t in key(b) and t!=key(b):
        if (r.get("grammar")=="quoted" and b.count("“")==b.count("”")==1 and
            t==key(b.split("“")[1].split("”")[0])and
            key(u.split("”")[1])==s and re.match(r"[A-Z][A-Za-z ]{3,24}:\s*“",b)and pg):return 6,x
        return
    if t==key(b):
        if not (s and key(b)in s and key(ed)in s and key(c)in s and
                r.get("grammar")=="italic"and code=="last"):return
        return 7,x
    if (r.get("grammar")!="noquote"or not t.startswith(key(b+" In ")) or
         not key(u).startswith(t+s)or len(t)<=len(key(b))+2):return
    if volume:return 10,x
    if code=="press":return 9,x
    if edition:return 12,x
    if code=="last":return 7,x
    return 8,x


def _trans(f,p,r):
    if r.get("grammar")!="noquote" or not r.get("source"):return
    text=p["rest"]
    m=re.fullmatch(r"([가-힣][^\n]{2,205}?)\.?\s*(\((?:[가-힣 ]{2,8},\s*){1,24}[가-힣 ]{2,10},?\s*(?:공역|역)\))([.,])\s*(.{2,235})",text)
    if not m or not pub._sane(m[1])or not pub._sane(m[2]):return
    # The old split must point exactly at the first name inside the credit.
    t,x,y,u=m.groups()
    if (key(t+x.split(",")[0])!=key(r["title"])or
        not key(text).startswith(key(r["title"]+r["source"]))):return
    if len(key(t))<5 or not re.fullmatch(r"[가-힣\d,: /\-\(\)]{3,82}(?:\[[A-Za-z ’()\-:,]{4,116}\])?",t):return
    names=re.sub(r"\s*(?:공역|역)\)$","",x[1:]).strip(" ,").split(",")
    if not all(re.fullmatch("[가-힣]{2,5}",key(name))for name in names):return
    literal=frag._spaces(f,p,"translator_statement",x[1:-1])
    def _joined(m):
        return frag._spaces(f,p,"translator_name",m[0])
    literal=re.sub(r"(?:(?<=, )|^)[가-힣]{1,3} [가-힣]{1,3}(?=,| (?:공역|역)$)",_joined,literal)
    p["translator_statement"]="("+literal+")"
    # Restore spacing directly witnessed in the matching part of the old
    # literal transcription; never synthesize text or attach another edition.
    same=plain(r["title"]).rsplit("(",1)[0].rstrip(". ")
    if key(same)==key(t)and same.replace(" ","")==t.replace(" ",""):
        if same!=t:p["old_edition_ocr"]=dict(literal=same,lines=t)
        t=same
    t=frag._spaces(f,p,"title",t)
    if u2:=re.search(r"\s+(https?://\S+)$",u):
        p["access_locator"]=u2[1];u=u[:u2.start()]
    if r.get("pages"):
        q=re.fullmatch(r"([A-Z][A-Za-z \-]{5,76}),\s*(\d{1,3})\((\d{1,2})\),\s*("+_PAGES+r")[.]",u)
        if not q or key(q[4])!=key(r["pages"]) or not pub._journal(q[1])or y!=","or not t.endswith("]"):return
        t=m[1]
        if slash:=re.match(r"[가-힣 ]+/\s*[가-힣]+",t):
            t=frag._spaces(f,p,"title",slash[0])+t[slash.end():]
        return 15,dict(title=t,source=q[1],volume=q[2],issue=q[3])
    if y!=".":return
    if q:=re.fullmatch(r"((?:[가-힣 ]{2,8}:\s*)?[가-힣 ]{2,32})[.]?\s*(\(원[가-힣 ]{1,10}\s*(\d{4})[가-힣 ]{0,14}\))[.]?",u):
        if int(q[3])>int(p["year"]):return
        p["original_edition_note"]="("+frag._spaces(f,p,"edition",q[2][1:-1])+")"
        z=frag._spaces(f,p,"publisher",q[1].strip(),key(x)[-8:])
        return (13 if t.endswith("]")else 14),dict(title=t,source=z,publisher=z)
    if q:=re.fullmatch(r"([가-힣]{2,8}:\s*[가-힣 ]{3,26}):\s*(\(원[가-힣 ]{1,10}\s*(\d{4})\)\.\s+[a-zA-ZÀ-ž \-]{12,155}\.\s*[A-Z][a-z]{1,18}: [a-zA-Z \-]{2,51}[.])",u):
        if int(q[3])>=int(p["year"]):return
        p["original_edition_note"]=q[2]
        z=frag._spaces(f,p,"publisher",q[1],key(x)[-8:])
        return 14,dict(title=t,source=z,publisher=z)
    if q:=re.fullmatch(r"(\(원[가-힣 ]{1,10}\s*(\d{4})년\))\s*([가-힣 ]{3,24})[.]",u):
        if not p.get("access_locator")or int(q[2])>int(p["year"])or not t.endswith("판)"):return
        p["original_edition_note"]=q[1]
        z=frag._spaces(f,p,"publisher",q[3])
        return 16,dict(title=t,source=z,publisher=z)

def _eligible(r):
    return (frag._eligible(r)and r.get("grammar")in ("noquote","italic","quoted")and
            r.get("title")and r.get("authors_raw")and not r.get("doi")and
            (","in r["raw"]or ". In "in r["raw"]))
def _candidates(f,items):
    where=defaultdict(list)
    for i,r in enumerate(items):where[key(r.get("raw"))].append(i)
    for origin in bands.entries(f,items):
        whole=key(origin["full_text"])
        pos0=where.get(whole,[])
        if not pos0:continue
        if len(pos0)>1:
            # Two typography variants of one mis-split record. Only the
            # one literal, unstyled slot may carry the physical chapter.
            if len(pos0)!=2 or any(not _eligible(items[j])for j in pos0):continue
            l,z=[items[j]for j in pos0]
            if l["uid"]!=z["uid"]or l["page"]!=z["page"]or l["year"]!=z["year"]:continue
            if any(plain(l.get(k))!=plain(z.get(k))for k in ("authors_raw","title","source","pages","raw")):continue
            simple=[j for j in pos0 if plain(items[j]["raw"])==items[j]["raw"]]
            if len(simple)!=1:continue
            i=simple[0]
        else:i=pos0[0]
        r=items[i]
        if (not _eligible(r)or r["page"]!=origin["page"]or r["year"]!=origin["year"]or
            key(r["authors_raw"])!=key(origin["byline"])):continue
        votes=origin.get("ocr_first")or origin.get("ocr")
        if sum(r["uid"]in x for x in votes.values())<2:continue
        if not (pos:=_provenance(f,r["page"],origin))or pos[0]!=r["uid"]:continue
        p=deepcopy(origin)
        k=_native(f,p,r)or _chapter(p,r,True)or _trans(f,p,r)
        if not k:continue
        code,x=k
        if len(pos0)>1:
            if code!=11:continue
            p['same_physical_edition']=dict(literal_slot=i,slots=pos0,uid=r['uid'])
        if not all(v and key(v)and key(v)in whole and pub._sane(v)for name,v in x.items()
                if not(name=="source"and code==4)):continue
        if any(r.get(attr) and key(r.get(attr))not in whole for attr in frag.old._FIELDS):continue
        if any(key(v)not in whole for v in x.values()):continue
        if not (p.get("rows")or p.get("first")and p.get("tail")):continue
        if any(j!=i and v.get("year")==r["year"] and key(v.get("title"))==key(x["title"])and
               key(v.get("authors_raw"))==key(r["authors_raw"])for j,v in enumerate(items)):continue
        p.update(mode="inline_book",heading=r["authors_raw"],comparison="edition_and_cue",expected=x)
        yield i,code,x,p

def _choose(f,a):
    out=defaultdict(list)
    for i,code,x,p in _candidates(f,a):
        if code=="separate":continue
        patch={k:v for k,v in x.items()if key(v)!=key(a[i].get(k))}
        if patch:out[i].append((NAMES[code],patch,p))
    return {i:t[0]for i,t in out.items()if len(t)==1}
def route(f,items):
    if not getattr(f,"read_units",None)or not any(_eligible(r)for r in items):return {}
    if not hasattr(f,"inline_books"):f.inline_books={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
          tuple(repr(r.get(k))for k in frag.old._FIELDS+("authors","layout","grammar")),bool(r.get("printed_structure")),
          bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.inline_books:f.inline_books[sig]=_choose(f,items)
    return f.inline_books[sig]

