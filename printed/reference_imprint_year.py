"""Distinguish author-year and bracketed records ending in year;volume:pages."""
import re
from printed.reference_pages import key,plain
from printed.reference_numbered_bands import _YEAR,_END,_split
from printed.reference_register import _linegroup

NAMES=("bracket_imprint_above_profile","bracket_periodical_abbreviations","quoted_imprint_after_repeated_year")
_BR=re.compile(r"^\[(\d{1,3})\]\s*")
_NAME=re.compile(r"(?:[A-Z][a-z]+ ){1,2}[A-Z][a-z]+(?:-[A-Z][a-z]+)?")
_QUOTE=re.compile(r"^(.{3,220}?)\.?\s*\((\d{4})\)\s*[“\"](.{6,400}?)[,.]?[”\"]\s+"
                  r"([A-Z][A-Za-z& ]{2,68}),\s*(\d{4});\s*(\d{1,4}):\s*(\d+[-–]\d+)"
                  r"\.\s+https?://(?:dx\.)?doi\.org/(10\.\S+)$")
_ABBR=re.compile(r"^([^.;]{7,170})\.\s+(.{10,240}?)\.\s+"
                 r"((?:[A-Z][A-Za-z]{0,16}\.?\s+){2,8}[A-Z][a-z]{1,10}\.)$")

def _read(flow,n,raw,suffix):
    where=flow.locate(n,raw)
    if not where or where[3:]!=(0,0):return
    c,i,j,*_=where
    rows=flow.at(n)["columns"][c];band=rows[i:j+1]
    if not _linegroup(band)or flow.at(n)["stream"].count(raw)!=1:return
    votes=flow.ocr(n,raw)
    if len(votes)<2:return
    text=plain(" ".join(t["text"]for t in band))
    cert=dict(rows=band,column=c,mode="imprint_end",full_text=text,page=n,ocr=votes)
    if suffix:
        if j+1>=len(rows)or key(rows[j+1]["text"])not in ("저자소개","authors","abouttheauthors"):return
        cert["profile_boundary"]=rows[j+1]
    return text,cert

def recover(flow,items,i):
    r=items[i];n=r["page"]
    if (r.get("style")not in("bracketed","authoryear")or r.get("volume")or not r.get("year")
            or not 1<=n<=flow.count or not _YEAR.search(r["raw"])):return
    if r["style"]=="authoryear":
        if not r.get("doi")or not r.get("pages")or r.get("grammar")!="quoted":return
        p=_read(flow,n,key(r["raw"]),False)
        if not p:return
        text,cert=p
        if not (v:=_QUOTE.fullmatch(text))or not (v[2]==v[5]==r["year"] and
            v[8]==r["doi"]and key(v[7])==key(r["pages"]) and key(r.get("source")).startswith(key(v[4])) and
            key(r.get("title"))==key(v[3]) and key(v[1])==key(r.get("authors_raw"))):return
        return NAMES[2],dict(source=v[4],volume=v[6]),cert
    if r.get("pages")or r.get("doi"):return
    tx=plain(r["raw"].splitlines()[0])
    extended=key(r["raw"])!=key(tx)
    if extended and "저자소개" not in key(r["raw"]):return
    p=_read(flow,n,key(tx),extended)
    if not p:return
    text,cert=p
    if not (m:=_BR.match(text))or r.get("num")not in(None,int(m[1])):return
    body=text[m.end():]
    end=_END.search(body)
    if not end or end["year"]!=r["year"]or not end["issue"]:return
    if r.get("num")is None:
        same=[k+1 for k,t in enumerate(items) if t.get("num")==int(m[1])and
              t["uid"]==r["uid"] and key(t["raw"]).startswith(key(text))]
        if len(same)!=1:return
        cert["complete_on_record"]=same[0]
    if r["grammar"]=="italic":
        x=_split(flow,n,body,body,cert)
        if (not x or key(x["source"])!=key(r["title"])or
                key(x["title"])not in key(r["authors_raw"])or
                not (extended or cert.get("complete_on_record"))):return
        return NAMES[0],x,cert
    if r.get("source")or not (b:=_ABBR.fullmatch(body[:end.start()])):return
    names=b[1].split(", ")
    if (len(names)<2 or not all(_NAME.fullmatch(t)for t in names)
            or key(r["title"])!=key(names[1])or not key(r["authors_raw"]).endswith(key(names[0]))
            or b[3].count(".")<2 or not b[3].startswith("J.")):return
    return NAMES[1],dict(title=b[2],authors_raw=b[1],authors=names,source=b[3],
            volume=end["volume"],issue=end["issue"],pages=end["pages"]),cert

