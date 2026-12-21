"""Signed heads at the bottom of a printed column, before the first word of a title."""
import re
from printed.reference_pages import key,plain
from printed.reference_resets import _spread,_witness,_parse,_typography,_num,_numeric,_footer_doi

NAMES=("first_title_after_names","first_title_after_surname","first_title_after_series",
       "first_title_after_determiner","first_title_after_year_label",
       "folded_article_then_short_serial","folded_article_before_printed_issue",
       "folded_series_after_variant","folded_quoted_lost_final_letter","folded_private_serial")
_AZ=r"[A-ZÀ-Þ][a-zA-ZÀ-ÿ’'-]{1,34}"
_LAST=re.compile(_AZ)
_INITIALS=re.compile(r"(?:[A-Z]\. ?){1,5}")
_SIGNATURE=re.compile(r"^(?:\[\d{1,3}\]\s+)?(.+?)\s+\(((?:19|20)\d{2})([a-z]?)\)\.(?: (A|The|An))?$")


def _names(r,lead):
    if (r.get("title") or r.get("source")not in ("",None,")") or
          any(r.get(k) for k in ("volume","pages","issue","doi","et_al"))):return
    m=_SIGNATURE.fullmatch(lead)
    if not m or m[2]!=str(r.get("year")) or key(lead)!=key(r["raw"]):return
    parts=re.split(r",\s*",m[1])
    if len(parts)%2 or not 4<=len(parts)<=42:return
    names=[]
    for i in range(0,len(parts),2):
        a,b=parts[i:i+2]
        if i==len(parts)-2:a=re.sub(r"^&\s*","",a)
        if not _LAST.fullmatch(a)or not _INITIALS.fullmatch(b):return
        names.append(a+" "+b.rstrip("."))
    old=key(r["authors_raw"])
    if old==key(m[1]):
        if key(''.join(r.get('authors')or[]))!=old:return
        add={};idx=4 if m[3]else 0
    elif old==key(parts[0])and key(''.join(r.get("authors")or[]))==old:
        add=dict(authors_raw=m[1].rstrip("."),authors=names)
        idx=1 if len(names)==2 else 2
    else:return
    if m[4]:idx=3
    return idx,add


def _newtitle(r,first,tail,full,proof):
    if not (n:=_names(r,first)):return
    k,addition=n
    if (not re.match(r"^[A-Za-z]",tail) or len(proof["ocr_first"])<2 or
            not (parsed:=_parse(dict(r,**addition),first.removesuffix("."),tail,full,proof))):return
    _,fields=parsed
    if len(key(fields["title"]))<10:return
    if k==3 and not fields["title"].startswith(first.split()[-1]+" "):return
    proof.update(names_confirmed=len(addition.get('authors')or r["authors"]))
    return k,dict(fields,**addition)


def _after_period(r,first,tail,full,proof):
    from printed.complete_references import _body,title_ok,_journal
    if (key(first)!=key(r["raw"]) or not first.endswith(".") or not (title:=_body(r,first))
           or key(title)!=key(r.get("title")) or not title_ok(title.rstrip(".")) or
           any(r.get(k)for k in ("source","pages","issue","volume","doi"))):return
    short=re.fullmatch(r"([A-Z][A-Za-z]{1,17}(?:\s+[A-Z][a-z]{1,10}){1,3})\.\s+(\d+)\((\d+)\)\.\s+(\d+[-–]\d+)\.",tail)
    fused=re.fullmatch(r"([가-힣]{3,20}(?:학회지|연구|학보))(\d{1,3})\((\d+)\):\s+(\d+[-–]\d+)\.",tail)
    m=short or fused
    if not m or not _numeric(m[4])or not _journal(m[1]):return
    if fused and not _num(first):return
    return (5 if short else 6),dict(title=r["title"],source=m[1],volume=m[2],issue=m[3],pages=m[4])


def _lost(r,first,tail,full,proof):
    from printed.complete_references import _body,_boundary,_imprint
    h,z,s=map(key,(first,tail,r["raw"]))
    before=key(r.get("title"))
    if any(r.get(k)for k in ("doi","volume"))or len(h)<31:return
    if _num(first)and len(s)==len(h)and re.fullmatch(r"\d+[-–]\d+[.]",tail):
        diff=[i for i,(a,b)in enumerate(zip(s,h))if a!=b]
        if len(diff)!=1 or not 14<diff[0]<len(s)-10:return
        j=diff[0]
        if not re.fullmatch("[가-힣]{2}",s[j]+h[j])or not first.endswith(":"):return
        if not (result:=_parse(r,first,tail,full,proof)):return
        fields=result[1]
        if fields.get("pages")!=tail[:-1] or not h.endswith(key(fields["volume"]+fields.get("issue",""))):return
        proof["changed_character"]=dict(at=j,old=s[j],actual=h[j])
        title=fields["title"]
        for v in proof["first"]:
            if "․"in v["text"]and "·"in r["raw"]and title.count(".")==1:
                title=title.replace(".","·")
        fields['title']=title
        return 7,fields
    dropped=key(' '.join(t['text'] for t in proof['footer'])).lstrip('0123456789')
    if not (len(dropped)>=6 and dropped in s and proof['style']=='page' and
              (body:=_body(r,full)) and (imp:=_imprint(body)) and key(imp[1].get('pages'))==key(r.get('pages'))
              and (q:=_boundary(imp[0])) and q[2]=='quoted'):return
    v,w,_=q
    if (s.startswith(h[:-1]+dropped)and len(h)>40 and h[-1]in "abcdefghijklmnopqrstuvwxyz"
          and len(key(w))>=18 and key(body).startswith(key(v+w))
          and s.split(dropped,1)[1].startswith(z[:22])
          and re.match(r"^[a-z]",tail)and not r.get("issue") and not r.get("source")):
        proof['restored_lead']=first[-1]
        return 8,dict(title=v,source=w,**imp[1])
    if (s==h+dropped+z and re.fullmatch(r"[\U000f0000-\U000fffff][가-힣]{2,6} [가-힣]{2,6}[\U000f0000-\U000fffff]",w)
          and key(v)==before and str(r.get("issue"))==imp[1].get("volume")and not imp[1].get("issue")
          and "』" in r["raw"]and "제" in tail and "집" in tail):
        proof['edition_label']=tail[tail.index("제"):tail.index("집")+1]
        return 9,dict(title=r["title"],source=w[1:-1].replace(" ",""))


def recover(flow,rows,i):
    from printed.complete_references import _joined
    r=rows[i]
    if not (proof:=_spread(flow,r)):return
    a,b=proof["first"],proof["tail"]
    first=_joined(plain(a[0]["text"]),a[1:])
    tail=_joined(plain(b[0]["text"]),b[1:])
    full=_joined(first,b)
    h,z,s=map(key,(first,tail,r["raw"]))
    if (len(h)<12 or len(full)>840 or h+z!=key(full)or h+z in s or
            not _witness(flow,proof,first,tail)):return
    if any(j!=i and v.get("year")==r["year"] and key(v.get("raw")).startswith(h[:24])for j,v in enumerate(rows)):return
    picked=(_newtitle(r,first,tail,full,proof)or _after_period(r,first,tail,full,proof)or
            _lost(r,first,tail,full,proof))
    if not picked:return
    k,fields=picked
    if not fields.get("title")or not fields.get("source"):return
    if r.get("doi")and not fields.get("doi")and not _footer_doi(r,proof):return
    same_text=key(fields['title'])
    if len(same_text)>=12 and any(j!=i and v.get('year')==r['year'] and
          (key(v.get('title'))==same_text or h[:12]+same_text in key(v.get("raw")))for j,v in enumerate(rows)):return
    proof.update(full_text=full,mode="continued_signed_record",spacing=_typography(flow,r,fields,proof))
    return NAMES[k],fields,proof
