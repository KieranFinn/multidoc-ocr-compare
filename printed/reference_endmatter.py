"""Read an isolated range in the hanging column, including a range at the top of the next leaf."""
import re
from printed.reference_pages import key,plain
from printed.reference_register import _linegroup

NAMES=("issue_after_abbreviation","volume_after_quoted_serial","page_after_marked_volume",
       "page_after_numbered_title","next_column_article_number","next_column_journal_pages",
       "page_range_above_doi","imprint_after_footer","range_after_named_report",
       "range_after_dated_imprint","volume_and_society_after_turn")
_LINK=re.compile(r"^https?://",re.I)
_PAGES=r"\d{1,5}\s*[-–—]\s*\d{1,5}"
_START=re.compile(r"^(?:Vol\.\s*|\d)",re.I)
_FOOT=re.compile(r"(?i)^(?:[-– ]*\d{1,4}[-– ]*|\d{1,4}\s+(?:[·∙•]|https?://doi\.)[^\n]{1,130}|"
    r"[^\n]{0,98}(?:[·∙•]|\bVol\.).{0,55}\s+\d{1,4})$")


def _folio(item,p,size):
    return (item["baseline"]>.86*p["height"]and
        _FOOT.fullmatch(plain(item["text"])) and
        (key(item["text"]).isdigit()or item["size"]<size-.4 or item["baseline"]>.91*p["height"]))


def _tail(flow,r):
    n=r["page"]
    s=key(r["raw"])
    if not (where:=flow.locate(n,s)):return
    c,a,b,l,k=where
    if l or k or b-a>13:return
    p=flow.at(n);rows=p["columns"][c]
    head=rows[a:b+1]
    first=head[0];size=first["size"]
    bottom=rows[b+1:]
    junk=False
    if len(head)>1 and _folio(head[-1],p,size):
        bottom=head[-1:]+bottom
        head=head[:-1]
        junk=True
    if not _linegroup(head):return
    if len(head)>1 and head[1]["box"][0]<first["box"][0]+.44*size:return
    mode="row";m=n;d=c
    after=head[-1]
    last=after["baseline"]
    if not bottom or len(bottom)==1 and _folio(bottom[0],p,size):
        if last<.69*p["height"]:return
        if c+1<len(p["columns"]):
            d=c+1;mode="column"
        elif n<flow.count:
            m=n+1;d=0;mode="page"
        else:return
        dst=flow.at(m);tail=dst["columns"][d];foot=bottom
        ignored=[]
        if (len(tail)>1 and tail[0]["baseline"]<.16*dst["height"]and
                tail[1]["baseline"]-tail[0]["baseline"]>1.6*size and
                (tail[0]["size"]<size-.54 or tail[0]["baseline"]<.095*dst["height"])
                and not re.match(r"^\d+[-–:(]",plain(tail[0]["text"]))):
            ignored=tail[:1];tail=tail[1:]
        if not tail or tail[0]["baseline"]>.26*dst["height"]:return
    else:
        if junk or not re.fullmatch(_PAGES+r"[.]?",plain(bottom[0]["text"])):return
        if not .8*size<bottom[0]["baseline"]-last<2.53*size:return
        tail=bottom;foot=[];ignored=[]
    if len(tail)<2:return
    q=tail[0];end=plain(q["text"])
    if abs(q["size"]-size)>1.05 or len(end)>110 or not _START.match(end):return
    line=q["box"][0]
    # After the range there may be a DOI/URL, including wrapped lines. The
    # next byline must then return to the author margin.
    url=[]
    for i,t in enumerate(tail[1:6],1):
        if t["box"][0]<line-.52*size:break
        if (abs(t["box"][0]-line)>.8*size or abs(t["size"]-q["size"])>1.15 or
                i==1 and not _LINK.match(plain(t["text"])) or i>1 and
                re.search(r"\(\d{4}\)[.,]\s+",plain(t["text"]))):return
        url.append(t)
    else:return
    next_row=t
    if (abs(next_row["size"]-q["size"])>1.1 or
            not .56*size<line-next_row["box"][0]<4.15*size or
            next_row["baseline"]-tail[i-1]["baseline"]>3*size):return
    if len(head)>1 and abs((head[1]["box"][0]-first["box"][0])-(line-next_row["box"][0]))>1.0*size:return
    if mode=="row"and abs(next_row["box"][0]-first["box"][0])>.6*size:return
    lead=key("".join(t["text"]for t in head))
    if not s.startswith(lead) or len(lead)<16:return
    av=flow.ocr(n,lead);bv=flow.ocr(m,key(end))
    if min(len(av),len(bv))<2:return
    return dict(first_page=n,first_column=c,first=head,last_page=m,last_column=d,
                tail=[q],links=url,ignored_foot=foot,ignored_top=ignored,byline_reset=next_row,
                ocr_first=av,ocr_tail=bv,style=mode,mode="isolated_range",footer_in_raw=junk)


def _volume(row,raw,body,tail,proof):
    from printed.complete_references import _imprint,_boundary,_journal,title_ok,_enclosed
    mode=proof["style"]
    if mode=="row":
        if not (body and body.endswith(",") and not row.get("source")
                and not row.get("issue")and not row.get("volume")and
                key(row.get("title"))==key(body) and re.fullmatch(
                    r"(?:19|20)\d\d[가-힣 ]{3,55}(?:통계|보고서|조사),",body)
                and re.fullmatch(_PAGES+r"[.]",tail)):return
        return 8,dict(pages=tail.rstrip("."))
    if not body:
        dated=re.fullmatch(r"([^「」]+),\s*「(.+)」,\s*『([^『』]+)』,\s*제(\d+)권\s*제(\d+)호,\s*((?:19|20)\d\d),",raw)
        if (dated and key(dated[1])==key(row.get("authors_raw"))and dated[6]==row["year"]
                and re.fullmatch(_PAGES+r"쪽\.?",tail)and key(dated[2])==key(row.get("title"))
                and key(dated[3])==key(row.get("source")) and dated[4]==row.get("volume")and dated[5]==row.get("issue")):
            return 9,dict(pages=tail.split("쪽")[0])
        return
    if re.search(r"(?:https?://|[.]\s+\w{2,24},\s*[A-Z]\.)",body)or _imprint(body):return
    b=body+" "+tail
    korean=re.fullmatch(r"「([^「」]+)」,\s*『([^『』]+)』,\s*제\s*(\d+)권,\s*제(\d+)호,\s*"
             r"(?:([가-힣]+(?:연구원|협회|학회)),\s*)?pp[.]\s*("+_PAGES+r")\.?",b)
    if korean:
        title,journal,volume,issue,org,pages=korean.groups()
        if not _journal(journal)or key(row.get("title"))!=key(title):return
        fields=dict(volume=volume,issue=issue,pages=pages)
        if org and not row.get("publisher"):fields["publisher"]=org
        idx=10 if not row.get("volume") else 2
    else:
        m=_imprint(b)
        if not m or not (parts:=_boundary(m[0])):return
        title,journal,bound=parts
        fields=m[1]
        if not fields.get("volume")or not fields.get("pages"):return
        if not re.fullmatch(_PAGES+r"|[1-9]\d{5,6}|[eE]\d{1,6}",fields["pages"]):return
        if not (key(b).startswith(key(title+journal))and key(tail).startswith(("vol",fields["volume"],fields.get("issue")or"?",key(fields["pages"])))):return
        if row.get("num"):
            if not raw.startswith(str(row["num"])+"."):return
            idx=3
        elif proof["footer_in_raw"]:idx=7
        elif re.search(r"(?i)(?:\bvol|no)\.\s*$",body):idx=0
        elif bound=="quoted":idx=1
        elif re.match("[eE]",fields["pages"]):idx=4
        elif mode=="column":idx=5
        elif proof["links"] or "doi.org" in tail:idx=6
        else:idx=2
        if doi:=re.search(r"https?://doi[.]org/(10[.]\d{4,9}/[A-Za-z0-9.-]+)\s*$",tail):
            if not row.get("doi"):fields["doi"]=doi[1]
    old=key(row.get("title"))
    if (not title_ok(title) or len(old)<2 or
            not (key(title).startswith(old)or old.startswith(key(title))or old==key(journal))):return
    if any(row.get(k) and key(row[k])!=key(v)for k,v in fields.items()if k in ("volume","issue","pages")):return
    # Guard against a missing space between capitalized words at a physical wrap.
    for left,right in zip(proof["first"],proof["first"][1:]):
        if (a:=re.search(r"([A-Za-z]{3,})$",left["text"])) and (b:=re.match(r"([A-Z][a-z]{2,})",right["text"])):
            journal=journal.replace(a[1]+b[1],a[1]+" "+b[1])
    if key(journal)!=key(row.get("source")):fields["source"]=journal
    if old!=key(title):fields["title"]=title
    proof.update(printed_title=title,printed_source=journal)
    return idx,fields


def append_range(flow,row):
    if (row.get("pages")or not row.get("year") or not row.get("title")or not row.get("authors_raw")
         or not 18<len(row["raw"])<800 or _LINK.search(row["raw"])):return
    from printed.complete_references import _body
    evidence=_tail(flow,row)
    if not evidence:return
    raw=plain(row["raw"])
    if evidence["footer_in_raw"]:
        footer=key(evidence["ignored_foot"][0]["text"])
        if not key(raw).endswith(footer):return
        start=next((i for i in range(len(raw)-1,0,-1) if key(raw[i:])==footer),None)
        if start is None:return
        raw=raw[:start].strip()
    tail=plain(evidence["tail"][0]["text"])
    if not (item:=_volume(row,raw,_body(row,raw),tail,evidence)):return
    idx,fields=item
    if not fields.get("pages"):return
    if evidence["links"]:
        addr="".join(plain(t["text"])for t in evidence["links"])
        if votes:=flow.ocr(evidence["last_page"],key(tail+addr)):
            evidence["locator_votes"]=votes
            if ((m:=re.fullmatch(r"https?://doi\.org/(10\.\d{4,9}/[A-Za-z0-9.()_:;<> -]+)",addr))
                    and not row.get("doi")and m[1][-1].isalnum() and m[1].count("(")==m[1].count(")")
                    and not re.search(r"[A-Za-z] [A-Za-z]",addr)):
                fields["doi"]=m[1].replace(" ","")
                evidence["access_locator"]=addr.replace(" ","")
            elif not any(c.isspace() for c in addr):
                evidence["access_locator"]=addr
    if key(fields["pages"]) not in key(tail):return
    if any(row.get(k)and row[k]!=v for k,v in fields.items()if k in ("issue","volume","doi")):return
    evidence.update(full_text=raw+" "+tail,attestation="range_and_return_to_author_margin")
    return NAMES[idx],fields,evidence
