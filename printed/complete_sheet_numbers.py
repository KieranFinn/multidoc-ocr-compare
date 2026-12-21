"""Recover *printed* pagination. A physical PDF sheet need not be an article page."""
import re

from printed.complete_folios import _stamp as _base_stamp
from printed.print_choice import Offer, field_text, key, letters, normalize

VERSION="complete_sheet_numbers_v1"
RULES=("paired_printed_leaves","end_before_editorial_notice","cover_before_review",
       "contents_before_article","separate_parallel_journal")


def _stamp(old, value, rule, page, uid):
    result = _base_stamp(old, value, rule, page, uid)
    result["confidence"]["source"] = result["evidence"]["source"] = VERSION
    return result


def _source(art,n,r,v):
    pattern=re.compile(r"(?<!\d)"+str(v)+r"(?!\d)")
    if not pattern.search(normalize(art.reread(n,r))):
        return None
    for u in art.units(n):
        raw=(u.get("main_text")or"").strip()
        if u.get("type")not in {"Page-number","Page-header","Page-footer"}:
            if (u.get("type")!="Text" or "\n" not in raw or len(letters(r.text))<7
                    or key(raw.splitlines()[0])!=key(r.text) or
                    len({v.get("ch")for v in u.get("readings")or() if v.get("ch") and v.get("text")
                         and key(v["text"].splitlines()[0])==key(r.text)})<2):
                continue
            raw=raw.splitlines()[0]
        t=normalize(raw)
        if not pattern.search(t):
            continue
        if (key(t)!=str(v) and (not letters(t) or letters(t)not in letters(r.text))
                and not (letters(r.text) and key(t).startswith(key(r.text)))):
            continue
        return dict(number=v,uid=u["uid"],text=t,page=n)
    return False


def _blank(art,n,part=False):
    import fitz
    rows=art.lines(n)
    w=art.pdf[n-1].rect.width
    if any(not part or r.box[0]>w/2 for r in rows):
        return False
    pg=art.pdf[n-1]
    region=fitz.Rect(.51*w,0,w,pg.rect.height)if part else pg.rect
    px=pg.get_pixmap(matrix=fitz.Matrix(.6,.6),clip=region,colorspace=fitz.csGRAY)
    return len(px.samples)>200 and min(px.samples)>180


def _sheets(meta,art,old,first,last):
    if (art.count<4 or last-first+1!=art.count or art.pdf[0].rect.width<1.16*art.pdf[0].rect.height
            or not field_text(meta,"journal") or not field_text(meta,"title")):
        return
    title=key(field_text(meta,"title"))
    journal=key(field_text(meta,"journal"))
    bands=[];anchors=[];labels=[];folio=[];only=[]
    for n in range(1,art.count+1):
        page=art.pdf[n-1];w=page.rect.width
        if w<1.16*page.rect.height:
            return
        top=[r for r in art.lines(n) if r.baseline<=page.rect.height*.115]
        if len(top)==1:
            if n!=art.count or not _blank(art,n,True):
                return
        elif len(top)!=2:
            return
        group=sorted(top,key=lambda r:r.center)
        left=group[0]
        a=re.fullmatch(r"(?:(.+?)\s+)?(\d{1,4})",normalize(left.text))
        if (not a or left.box[2]>=.5*w or (n==1 and int(a[2])+1!=first)
                or (n>1 and key(a[1]or"")!=title) or (n==1 and a[1])):
            return
        if len(group)==2:
            right=group[1]
            b=re.fullmatch(r"(\d{1,4}) (.+)",normalize(right.text))
            if (not b or not key(b[2]).startswith(journal) or right.box[0]<=w*.5
                    or abs(left.size-right.size)>.32 or abs(left.baseline-right.baseline)>.35*left.size
                    or int(b[1])!=int(a[2])+1):
                return
        for r,number in zip(group,(int(a[2]),int(a[2])+1)):
            if labels and labels[-1]+1!=number:
                return
            labels.append(number)
            src=_source(art,n,r,number)
            if src is None:
                return
            if src:folio.append(src)
            else:only.append(number)
            if letters(r.text):anchors.append((n,r.text))
        bands.append((n,group))
    if (len(folio)<.8*len(labels) or labels[0]in only or labels[-1]in only
            or len(labels)<=art.count or labels[-1]<=last):
        return
    result=_stamp(old,f"{labels[0]}-{labels[-1]}",RULES[0],1,folio[0]["uid"])
    yield Offer(RULES[0],dict(pages=result),bands,anchors,
                "横向纸张左右页眉各有独立页码，逐半页核对刊名与题名，末页空白半张不计",
                dict(folios=folio,pdf_only_numbers=only,ordered_pages=labels,physical_sheets=art.count))


def _run(art,begin,stop,offset,token):
    # Exact, consecutive print numbers and OCR markers. Never promote a citation to a folio.
    proof=[];bands=[]
    for n in range(begin,stop+1):
        value=offset+n
        top=[r for r in art.lines(n) if r.baseline<.15*art.pdf[n-1].rect.height]
        if not top:
            return
        r=top[0];s=normalize(r.text)
        if not (s.startswith(str(value)+" ") or s.endswith(" "+str(value))):
            return
        if not token(s,n):
            return
        witnessed=_source(art,n,r,value)
        if not witnessed:
            return
        proof.append(witnessed)
        bands.append((n,[r]))
    if len(bands)<4:
        return
    prior={}
    for n,rows in bands:
        row=rows[0]
        if n%2 in prior:
            base=prior[n%2]
            if abs(row.baseline-base.baseline)>.8*row.size or abs(row.size-base.size)>.6:
                return
        prior[n%2]=row
    return proof,bands


_IMPRINT=re.compile(r"(.+?) ((?:19|20)\d\d)\. Vol\. (\d+), No\. (\d+), pp\.\s*(\d+)[−–-](\d+)\.?")
def _editorial(meta,art,old,first,last):
    if art.count<8 or art.count!=last-first+2:
        return
    for line in art.lines(1)[:6]:
        m=_IMPRINT.fullmatch(normalize(line.text))
        if (not m or line.baseline>.22*art.pdf[0].rect.height or int(m[5])!=first
                or not first+4<=int(m[6])<last
                or key(m[1])!=key(field_text(meta,"journal_en"))
                or any(m[i]!=str(field_text(meta,f))for i,f in ((2,"year"),(3,"volume"),(4,"issue")))):
            continue
        new_end=int(m[6]);end=new_end-first+1
        if end+3!=art.count or not _blank(art,end+1) or not _blank(art,end+3):
            continue
        extra=art.lines(end+2)
        if (not 3<=len(extra)<=12 or key(extra[0].text)!="부록"
                or sum("규정"in r.text for r in extra)<3 or
                not any(re.search(r"(심사|투고|발행|연구윤리)\s*규정",r.text)for r in extra)):
            continue
        last_rows=art.lines(end)
        if len(last_rows)<5 or not any(key(x.text)=="abstract"for x in last_rows[1:4]):
            continue
        title=key(field_text(meta,"title"))
        journal=key(m[1])
        run=_run(art,2,end,first-1,lambda t,n:
                key(t).startswith(title) if n%2==1 else journal in key(t))
        if not title or not run:
            continue
        evidence,bands=run
        ids=[u["uid"]for u in art.units(1)if u.get("type")=="Page-header"
             and key(m[0])in key(u.get("main_text"))]
        if len(ids)!=1:
            continue
        rule=RULES[1]
        stamp=_stamp(old,f"{first}-{new_end}",rule,1,ids[0])
        yield Offer(rule,dict(pages=stamp),[(1,[line])]+bands+[(end+2,extra)],
                    [(1,line.text),(end,last_rows[0].text),(end+2,extra[0].text)],
                    "首页刊头给出原始页码，末页摘要后是空页和期刊编辑规章，规章误入正文页段",
                    dict(folios=evidence,imprint=line.text,blank_pages=[end+1,end+3],notice=end+2))
        return



def _preface(meta,art,old,first,last):
    begin=(meta.get("title") or{}).get("page")
    title=key(field_text(meta,"title"))
    journal=key(field_text(meta,"journal"))
    if (begin not in (2,3) or begin+4>art.count or last-first+1!=art.count or
            first<1 or len(journal)<3 or len(title)<8):
        return
    opening,heading=art.lines(1),art.lines(begin)
    if not (5<=len(opening)<18 and 6<=len(heading)):
        return
    if begin==3:
        rule=RULES[2]
        if (not _blank(art,2) or key(opening[0].text)!=journal
                or key(heading[0].text)!="서평" or
                not any(key(t.text)==key(heading[0].text)for t in opening) or
                key(heading[1].text+heading[2].text)!=title or heading[1].size<1.18*heading[0].size):
            return
        start=heading[:3]
        main=key(heading[1].text)
        front=[opening[0]]
        anchors=[(1,opening[0].text),(begin,heading[1].text)]
        reason="独立书评封面及其空白背页被计入文章，从内题和全段连续编号逆推首个正文页"
        def valid(s,n):
            if n%2==begin%2:
                return key(s).startswith(main)
            return journal in key(s)
    else:
        rule=RULES[3]
        names=meta.get("authors")or[]
        if len(names)!=1:
            return
        who=key(names[0].get("name"))
        if (not who or len(who)<2 or len([t for t in opening if t.text.startswith("□")])<2
                or title+who not in key("".join(t.text for t in opening[1:]))
                or key(heading[0].text+heading[1].text)!=title
                or min(t.size for t in heading[:2])<1.18*heading[2].size
                or key(heading[2].text)!=who or not any("차례"in key(t.text)for t in heading[3:5])):
            return
        start=heading[:3]
        front=opening[:3]
        anchors=[(1,front[0].text),(begin,heading[0].text),(begin,heading[1].text),(begin,who)]
        reason="附有多篇文章和作者的目录被计入本篇，按题名、署名、正文和连续页眉逆推首个正文页"
        def valid(s,n):
            return (journal in key(s) if n%2==begin%2 else key(s).startswith(who+title))
    seq=_run(art,begin+1,art.count,first-1,valid)
    if not seq:
        return
    proof,bands=seq
    for n,lines in (bands[0],bands[1],bands[-1]):
        anchors.append((n,lines[0].text))
    stamp=_stamp(old,f"{first+begin-1}-{last}",rule,begin,meta["title"].get("uid"))
    stamp['evidence'].update(derivation="adjacent_run",inferred_start=True,first_printed=proof[0])
    yield Offer(rule,dict(pages=stamp),[(1,front),(begin,start)]+bands,anchors,reason,
                dict(folios=proof,inferred_start=True,first_article_page=begin,
                     excluded=list(range(1,begin)),inference="preceding_title_sheet"))


def _journals(meta,art):
    name=meta.get("journal")or{}
    eng=meta.get("journal_en")or{}
    if (not isinstance(eng,dict) or eng.get("value")or not isinstance(name,dict)
            or (name.get("confidence")or{}).get("source")!="running_header" or art.count<6):
        return
    pair=re.fullmatch(r"([가-힣 ]{3,25})\s*[∙·⋅|]\s*([A-Z][A-Za-z &-]{4,62})",field_text(meta,"journal"))
    if not pair:
        return
    expected=tuple(str(field_text(meta,f)) for f in ("volume","issue","year"))
    if not all(t.isdigit() for t in expected):
        return
    bands=[];anchors=[];ids=[];values=[]
    for n,index,pattern in [(1,1,r"제(\d+)권제(\d+)호((?:19|20)\d{2})pp\d+"),
                            (art.count,2,r"vol(\d+)no(\d+)((?:19|20)\d{2})")]:
        lines=art.lines(n)
        if len(lines)<3:
            return
        header,edition=lines[:2]
        if (key(header.text)!=key(pair[index]) or header.baseline>.16*art.pdf[n-1].rect.height
                or abs(header.baseline-edition.baseline)>.25*header.size
                or header.box[2]>=edition.box[0]
                or not (m:=re.fullmatch(pattern,key(edition.text))) or m.groups()!=expected
                or lines[2].size<1.3*header.size or len(art.occurrence(n,header.text))<2):
            return
        source=[u["uid"]for u in art.units(n) if u.get("type")=="Page-header"
                and key(u.get("main_text"))==key(header.text)]
        if len(source)!=1:
            return
        values.append(header.text)
        ids.append(source[0])
        bands.append((n,lines[:2]));anchors.append((n,header.text))
    for n in (2,4):
        found=[r for r in art.lines(n) if r.baseline>.82*art.pdf[n-1].rect.height
               and re.fullmatch(r"\d+"+re.escape(key("".join(values))),key(r.text))]
        if len(found)!=1:
            return
        bands.append((n,found));anchors.append((n,found[0].text))
    rule=RULES[4]
    changes={k:_stamp(v,value,rule,n,uid)for k,v,n,value,uid in
             zip(("journal","journal_en"),(name,eng),(1,art.count),values,ids)}
    for field in changes.values():
        unit=next(u for u in art.units(field["page"]) if u["uid"]==field["uid"])
        channels=sorted({r["ch"] for r in unit.get("readings")or() if r.get("ch")
                         and key(r.get("text"))==key(field["value"])})
        field["confidence"]["level"]="high" if len(channels)>=3 else "mid" if len(channels)==2 else "low"
        field["evidence"]["agreement"]=channels
    yield Offer(rule,changes,bands,anchors,
                "同一卷期的首末页各有独立刊名，双语页脚重排进了单一刊名，分列两种原文",
                dict(volume_issue_year=expected,header_ids=ids,printed=values))


def proposals(meta,art):
    if not art.count or meta.get("abstain"):
        return
    yield from _journals(meta,art)
    old=meta.get("pages")or{}
    if (not isinstance(old,dict) or (old.get("confidence")or{}).get("source")!="layoutx_page_series"
            or not (m:=re.fullmatch(r"(\d+)-(\d+)",str(old.get("value")or"")))):
        return
    first,last=map(int,m.groups())
    if 0<first<last:
        for method in (_sheets,_editorial,_preface):
            yield from method(meta,art,old,first,last)

