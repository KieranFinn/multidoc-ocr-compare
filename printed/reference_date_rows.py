"""Find the printed author-date section and its row boundaries without using
the previously extracted title, any catalogue, or a preferred string length.
"""
import re
from printed.reference_pages import key,plain
from printed.reference_sequence import _fold, _provenance
from printed import reference_dates as rd

_LABEL=re.compile(r"(?i)^(?:references?|bibliography|참고문헌|인용문헌|참고자료|참고서적|문헌|참고문헌및자료|참고도서|引用文獻|参考文献|參考文獻|文獻|참조문헌|참고문헌references|literaturecited|works?cited)$")
_TRIM=re.compile(r"[ .:*＊【】〈〉<>\-\[\]\t«»:∎□○●|■〔〕◈▮◆『』《》▌・ㆍ_ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]")
_ROMAN=re.compile(r"^(?:[VIX]{1,5}|[1-9]\d?)")
_STOP=re.compile(r"(?i)^(?:abstracts?|appendix|acknowledg[e]?ments?|keywords|authorbiograph(?:y|ies)|abouttheauthors?|부록\d*|초록|영문초록|국문초록|요약|저자소개|필자소개|저자약력|국문요약|논문초록|요약문|연구논문|후기|사사|투고일|논문접수일|주제어)$")
_FOLIO=re.compile(r"^[\s<\-\[\]–·―—>~]*[0-9]{1,4}[\s>\-\[\]–·―—<~]*$")
_SKIP=re.compile(r"(?i)(?:https?://|www[.]|doi\s*[:.]|@|©|^[*#•\d<（“「(]|(제\d+권.*제\d+호)|[↔±{}]|(?:^|\s)(?:received|accepted|reviewed|modified|updated|revised|retrieved)\b|[가-힣]다[.]\s*$|(?:접수|수정|발표|게재)\s*일?)")
_YEAR=re.compile(r"(?<!\d)(?:18|19|20)\d\d(?:[a-f])?(?!\d)")
def label(v):
    if not v or len(v)>45:return
    c=_ROMAN.sub("",_TRIM.sub("",v))
    if _LABEL.fullmatch(c):return c.casefold()

def section(f,items):
    pages=sorted(set(r["page"]for r in items if r.get("style")=="authoryear" and isinstance(r.get("page"),int)
                 and 1<=r["page"]<=f.count and not (r.get("printed_structure")or{}).get("appended")))
    if not pages:return
    origin,last=pages[0],pages[-1]
    # Inspect the neighborhood of the list, including dropped initial sheets.
    hits=[]
    text=f.spelling()
    for n in range(max(1,origin-5),min(f.count,origin+1)+1):
        if n<min(origin,f.count*.38):continue
        if n in text and not any(label(q)for q in text[n].splitlines()if len(q)<=45):continue
        for c,col in enumerate(f.at(n)["columns"]):
            for i,r in enumerate(col):
                if (name:=label(r['text']))and r["size"]>=6:
                    hits.append((n,c,i,name))
    if not hits:return
    a,b,i,name=hits[-1]
    if a>origin and any(r.get("page")==origin and r.get("title") and r.get("year") for r in items):return
    return (a,b,i,name),min(last+1,f.count)

def _box(r):
    return r["box"][0]
def _remainder(col,i,h):
    """Read a hanging paragraph up to its next return to the left margin."""
    base=col[i];s=base['size'];x=_box(base);start=i+1
    for j,r in enumerate(col[start:],start):
        if r['baseline']>.81*h and _FOLIO.fullmatch(r["text"]):return col[i:j],True
        if j-i>12:return [],False
        if _STOP.fullmatch(key(r["text"])) or label(r["text"]):return col[i:j],False
        gap=r["baseline"]-col[j-1]["baseline"]
        if (_box(r)-x<.52*s or not .65*s<gap<3.04*s or abs(r['size']-s)>.98):return col[i:j],False
        if _box(r)-x>6.6*s or j>start and abs(_box(r)-_box(col[start]))>.77*s:return [],False
    return col[i:],True

def _border(pg,r,before):
    if before:
        return (r["baseline"]<.178*pg['height']and
                (r["baseline"]<.102*pg['height'] or _FOLIO.fullmatch(r["text"]) or
                 bool(re.search(r"[가-힣].*(?:/|제\d+|[0-9]|……)|\d+\s*$",r["text"]))))
    return r["baseline"]>.83*pg['height'] and _FOLIO.fullmatch(r["text"])

def _leaf(f,n,c,band):
    # For a page turn require a return to the same relative hanging margin,
    # followed by the next, dated author line in the destination column.
    pg=f.at(n);cols=pg["columns"];same=c+1<len(cols)
    m=n if same else n+1;h=c+1 if same else 0
    if m>f.count:return
    second=f.at(m);ncols=second['columns'];col=ncols[h]
    if (not col or not same and len(ncols)!=len(cols) or
            abs(second["width"]-pg["width"])>5 or abs(pg["height"]-second["height"])>5):return
    if band[-1]["baseline"]<.745*pg["height"]:return
    s=band[0]["size"]
    for j in range(min(len(col),4)):
        if j:
            prior=col[j-1]
            if (prior["baseline"]>.182*second["height"] or
                    _lead(_body(col[j-1:j+2])) or
                    (prior["baseline"]>.104*second["height"] and abs(prior["size"]-s)<.78
                     and not _FOLIO.fullmatch(prior["text"])) or
                    (not _border(second,prior,True) and prior['baseline']>.135*second["height"])):break
        t=col[j]
        if (abs(t["size"]-s)>.95 or t["baseline"]>.258*second["height"]or
            t["baseline"]<.079*second["height"]or _STOP.fullmatch(key(t["text"]))):continue
        for k,u in enumerate(col[j+1:j+9],j+1):
            if abs(u["size"]-s)>.95 or not .65*s<u["baseline"]-col[k-1]["baseline"]<3.04*s:break
            space=_box(t)-_box(u)
            if abs(space)<.67*s:continue
            if (not .56*s<space<6.5*s or len(band)>1 and
                    abs(_box(band[1])-_box(band[0])-space)>.96*s or
                not same and len(ncols)==1 and abs(_box(u)-_box(band[0]))>4*s or
                not _YEAR.search(" ".join(x['text']for x in col[k:k+3]))):break
            return m,h,j,col[j:k],u
    return

def _lead(t):
    if not(m:=rd._LEAD.fullmatch(t)):return
    who=m["who"].strip("., ")
    if (not who or len(who)>230 or not re.search(r"[가-힣A-Za-z]",who) or
        re.search(r"[0-9()\[\]{}<>:“”」『』]|(?:^|\s)(?i:theory|improved|among|we|in|from|since|between|during|online|on|has|available|revised|after|received|received in|retrieved)\s*$",who) or
        _SKIP.search(who)):return
    return m

def _body(x):
    return plain(" ".join(t["text"]for t in x))
def _valid(row,h):
    return (5.45<row["size"]<15.3 and .035*h<row['baseline']<.94*h
            and len(key(row["text"]))>2 and not _SKIP.search(row["text"][:6]))
def _neighbours(col,i,len0,s):
    x=_box(col[i])
    peers=[]
    for j in list(range(max(0,i-12),i))+list(range(i+len0,min(len(col),i+len0+12))):
        other=col[j]
        if abs(other['size']-s)>.92:continue
        if abs(_box(other)-x)<.43*s and not _FOLIO.fullmatch(other["text"])and not _SKIP.search(other["text"][:5]):
            if _YEAR.search(_body(col[j:j+3])):peers.append(j)
    return peers
def _band(f,n,c,i,limit):
    pg=f.at(n);col=pg["columns"][c];t=col[i];s=t["size"]
    if not _valid(t,pg["height"]):return
    block,edge=_remainder(col,i,pg["height"])
    if not block:return
    if not _YEAR.search(_body(block)[:273]) and not edge:return
    peers=_neighbours(col,i,len(block),s)
    # A hanging continuation is not itself another citation start.
    if i and abs(col[i-1]["size"]-s)<.86 and .57*s<_box(t)-_box(col[i-1])<6.5*s and (
           t["baseline"]-col[i-1]["baseline"]<2.54*s and len(block)==1 and not label(col[i-1]["text"])):return
    if not peers:return
    if len(block)==1 and len(peers)<2 and not edge:return
    m=n;tail=[]
    info=dict(page=n,column=c,at=i,left_peers=peers,neighbor=col[min(peers,key=lambda x:abs(x-i))])
    if edge:
        if (next0:=_leaf(f,n,c,block)):
            m,h,j,tail,y=next0
            if (m>limit or not (_lead(_body(block+tail)) and
                    not _lead(_body(tail)) and not rd._LAST.search(_body(block)))):tail=[];m=n
            if tail:info.update(next_column=h,next_at=j,right_peer=y)
    if not (u:=_lead(_body(block+tail))):return
    def inspect(k,h,j,rows):
        s=key(_body(rows))
        if len(s)<3 or f.locate(k,s)!=(h,j,j+len(rows)-1,0,0):return {}
        return f.ocr(k,s)
    ocr=inspect(n,c,i,block)
    if len(ocr)<2:return
    if tail:
        right=inspect(m,h,j,tail)
        if len(right)<2:return
        info.update(first_page=n,last_page=m,first=block,tail=tail,ocr_first=ocr,ocr_tail=right,
                    style="column"if m==n else"page")
    else:info.update(rows=block,ocr=ocr)
    text,fold=_fold(f,n,m,block,tail)
    for one,two in zip(block+tail,(block+tail)[1:]):
        left=re.search(r"([A-Za-z]{2,}[\u2010\u2011])$",one["text"])
        right=re.match(r"([a-z]{2,})",two["text"])
        if left and right:
            old=left[1]+" "+right[1]
            if text.count(old)==1:
                new=left[1]+right[1]
                text=text.replace(old,new)
                fold.append(dict(from_lines=old,reading=new,support="printed_hyphen"))
    if fold:info["line_folds"]=fold
    if len(key(text))<16 or not (u:=_lead(text)):return
    info.update(full_text=text,byline=u["who"].strip(" ,."),year=u["when"]or u["year"],
                suffix=u["suffix"]or u["extra"],rest=u["body"])
    return info

def _read(f,scope):
    head,last=scope;a,b,z,_=head
    title=f.at(a)["columns"][b][z]
    for n in range(a,last+1):
        pg=f.at(n)
        for c,col in enumerate(pg["columns"]):
            if n==a and c<b:continue
            for i,t in enumerate(col):
                if (n,c,i)<=head[:3]:continue
                if label(t["text"]):
                    if n==a and i<=z+2:continue
                    return
                if _STOP.fullmatch(key(t["text"]))and (t["size"]>=9 or _box(t)>.28*pg["width"]):return
                if not (entry:=_band(f,n,c,i,last)):continue
                entry.update(heading_section=dict(page=a,column=b,row=title))
                yield entry

def entries(f,items):
    if not f.read_units:return []
    if not hasattr(f,"dated_scope"):f.dated_scope={};f.dated_rows={}
    pages=tuple(sorted(set(r.get("page")for r in items if r.get("style")=="authoryear"and
                          isinstance(r.get("page"),int)and not(r.get("printed_structure")or{}).get("appended"))))
    if not pages:return []
    if pages not in f.dated_scope:f.dated_scope[pages]=section(f,items)
    scope=f.dated_scope[pages]
    if not scope:return []
    if scope not in f.dated_rows:f.dated_rows[scope]=list(_read(f,scope))
    return f.dated_rows[scope]

