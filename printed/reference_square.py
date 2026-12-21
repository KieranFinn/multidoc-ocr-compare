"""Read bracketed bibliographies with an unquoted title hiding in the byline.

A mere font name cannot distinguish synthetic italics. A separate draw span,
the physical location, the imprint grammar and independent transcriptions
must agree. The original citation's label and source pointers never move.
"""
import re
from printed.reference_pages import key,plain

NAMES=("bracket_marked_source","bracket_marked_source_without_issue","bracket_credit_with_et_al",
       "bracket_article_missing_delimiter","bracket_year_after_article","bracket_year_after_range",
       "bracket_full_volume","bracket_volume_article_id","bracket_volume_after_gutter",
       "bracket_source_over_gutter","bracket_date_before_locator","bracket_year_italic_series",
       "bracket_year_italic_proceedings","bracket_year_italic_with_link")
_PREFIX=re.compile(r"^\[(\d{1,3})\]\s+")
_COMPACT=re.compile(r"(?:[A-Z][.]\s*){1,4}[A-ZÀ-Þ][^\W\d_’'-]{1,22}(?:[-’'][A-Za-zÀ-ž]+)?")
_NAME=re.compile(r"(?:(?:[A-ZÀ-Þ](?:[^\W\d_]+(?:-[A-ZÀ-Þ][^\W\d_]+)?\.?|\.)(?:[A-Z]\.)?) ){1,4}[A-ZÀ-Þ][^\W\d_]{1,22}(?:-[A-Z][^\W\d_]+)?")
_FAMILY=re.compile(r"(?:[A-ZÀ-Þ][^\W\d_-]+(?:-[^\W\d_-]+)? ){0,2}[A-ZÀ-Þ][^\W\d_-]+(?:-[^\W\d_-]+)?, (?:[A-Z]\.\s*){1,5}")
_RANGE=r"\d{1,7}(?:[-–]\d{1,7})?"
_COMMA=re.compile(r"[,.]\s+Vol\.\s*(\d{1,4}), (?:No\.\s*(\d{1,4})[,.] )?(?:pp?\.\s*("+_RANGE+r"), )?((?:19|20)\d\d)\.$")
_END=re.compile(r"\s+(\d{1,3}), ("+_RANGE+r") \(((?:19|20)\d\d)\)[.]?$")
_LABELS=re.compile(r", Volume (\d{1,4}), (?:Issue (\d{1,3}), )?(?:[A-Z][a-z]{2,8} )?((?:19|20)\d\d), (?:Pages )?("+_RANGE+r")\.$")
_FULL=re.compile(r" ((?:19|20)\d\d) (\d{1,3}):(\d+), ("+_RANGE+r")\.$")
_AY=re.compile(r"^(.{4,300}?) \(((?:19|20)\d\d)\)\. (.{12,420}?)\.\s+\*([^*]{3,155})\*(.*)$")
_SHEAR=re.compile(r"^(.*?)\*([^*]{3,150})\*(.*)$")
_STOP=re.compile(r"[가-힣]|^[\d,:.]*$|(?i:\bvol(?:ume)?[. ]\d|\bpp?[. ]\d|https?://|www\.|[\[\]{}*])")


def _witness(f,n,c,k,last):
    rows=f.at(n)["columns"][c][k:last+1]
    if not rows:return
    needle=key("".join(z["text"]for z in rows))
    if (len(needle)<12 or f.at(n)["stream"].count(needle)!=1
           or f.locate(n,needle)!=(c,k,last,0,0)):return
    votes=f.ocr(n,needle)
    if len(votes)<2:return
    return rows,votes


def _outline(f,r):
    n=r['page'];num=r.get("num")
    a=plain(r["raw"])
    if not (num and n<=f.count and (m:=_PREFIX.match(a))and int(m[1])==num):return
    anchor=key(a)[:16]
    if len(anchor)<16:return
    loc=f.locate(n,anchor)
    if not loc or loc[3]:return
    c,i,*_=loc
    columns=f.at(n)["columns"];col=columns[c];start=col[i]
    if not _PREFIX.match(start["text"]) or not 6<start["size"]<12:return
    size=start["size"];x=start["box"][0]
    j=i
    while j+1<len(col):
        t=col[j+1]
        if not (.76*size<t["box"][0]-x<4*size and abs(t["size"]-size)<.69 and
                .72*size<t["baseline"]-col[j]["baseline"]<2.42*size and not _PREFIX.match(t["text"])):break
        if j>i and abs(t["box"][0]-col[i+1]["box"][0])>.7*size:break
        j+=1
    if not 1<=j-i<=11 or not (head:=_witness(f,n,c,i,j)):return
    raw=plain(" ".join(z['text']for z in head[0]))
    if key(a)==key(raw):
        return dict(page=n,column=c,heading=m[1],mode="square_body",rows=head[0],ocr=head[1],
                    full_text=raw,parsed_text=a)
    if j==len(col)-1 and c+1<len(columns) and key(a).startswith(key(raw)):
        other=columns[c+1]
        stop=next((q for q,t in enumerate(other)if _PREFIX.match(t["text"])),None)
        if not stop or stop>6 or int(_PREFIX.match(other[stop]['text'])[1])!=num+1:return
        offset=other[stop]['box'][0]
        if abs(other[stop]['size']-size)>.48:return
        b=stop
        while b:
            row=other[b-1]
            if not (abs(row['size']-size)<.6 and .74*size<row["box"][0]-offset<4*size and
                    .73*size<other[b]['baseline']-row['baseline']<2.42*size):break
            b-=1
        if b==stop or not (second:=_witness(f,n,c+1,b,stop-1)):return
        rest=plain(' '.join(t['text']for t in second[0]))
        combined=plain(raw+" "+rest)
        if key(combined)==key(a):parsed=a
        elif (key(a.split("*",2)[0]+a.split("*",2)[1])==key(raw)if a.count("*")>=2 else False):
            segment=a.split("*",2)
            q=re.fullmatch(r"([^\d,.]{2,52})(, Volume .*)",rest)
            if not q or not segment[2].strip():return
            parsed=segment[0]+"*"+segment[1]+" "+q[1]+"*"+q[2]
            if key(parsed)!=key(combined):return
        else:return
        return dict(mode="square_body",page=n,column=c,heading=m[1],first_page=n,last_page=n,
                    style="column",first_column=c,last_column=c+1,first=head[0],tail=second[0],
                    ocr_first=head[1],ocr_tail=second[1],full_text=combined,parsed_text=parsed,
                    next_entry=other[stop],displaced_tail=a.split("*",2)[2]if key(a)!=key(combined)else"")
    # A surname can vary between the plain and the rich-text transcript.
    # Require two independent readings of the entire printed entry.
    if a.count("*")==2 and " et al. "in a and not r.get("pages"):
        beginning,source,suffix=a.split("*")
        if not (res:=re.fullmatch(r"(.+?, )"+re.escape(source)+r"([.].+)",raw)):return
        if (key(suffix)!=key(res[2])or beginning.split(" et al. ")[-1]!=res[1].split(" et al. ")[-1]
                or not _COMMA.fullmatch(res[2])):return
        return dict(page=n,column=c,heading=m[1],mode="square_body",rows=head[0],ocr=head[1],
                    full_text=raw,parsed_text=res[1]+"*"+source+"*"+res[2],variant_in_ocr=a)


def _segments(f,cert):
    n=cert["page"];out=[]
    for group in (cert.get("first")or cert["rows"],cert.get("tail")):
        if not group:continue
        left=min(t["box"][0]for t in group)-2
        right=max(t["box"][2]for t in group)+2
        y0=group[0]["box"][1]-2;y1=group[-1]["box"][3]+2
        for text,font,box in f.paint(n):
            if (not key(text)or not left<=box[0]<=right or box[2]>right+2 or
                    box[1]<y0 or box[3]>y1):continue
            out.append((text,font,box))
    return out


def _isolate(f,cert,src):
    spans=_segments(f,cert)
    token=key(src)
    if len(token)<4 or key(cert["full_text"]).count(token)!=1:return
    found=[]
    for i,(text,font,box)in enumerate(spans):
        hit=key(text)
        if not token.startswith(hit):continue
        segment=[spans[i]]
        for row in spans[i+1:i+5]:
            if hit==token or not token.startswith(hit+key(row[0])) or row[1]!=font:break
            hit+=key(row[0]);segment.append(row)
        if hit==token:found.append(segment)
    if len(found)!=1:return
    cert.update(marked_runs=found[0])
    return True


def _notation(f,cert):
    raw=cert["parsed_text"];result=[];n=cert["page"]
    if _SHEAR.fullmatch(raw):return raw
    for ch,parts in f.words(n).items():
        for uid,t in parts:
            for m in re.finditer(r"(?<!\*)\*([^*]{3,110})\*(?!\*)",t):
                src=m[1]
                if (raw.count(src)!=1 or not re.search(r"[, .]"+re.escape(src)+r"[, .]",raw)):continue
                after=raw.split(src)[1]
                if not any(v.fullmatch(after)for v in (_LABELS,_END,_COMMA,_FULL)):continue
                if not re.search("[.!?,]$",raw.split(src)[0].rstrip()):continue
                result.append((src,ch,uid))
    if len({key(a)for a,ch,u in result})==1:
        src=result[0][0]
        cert["marked_transcripts"]=result
        return raw.replace(src,"*"+src+"*")
    if cert.get("tail") and (m:=_LABELS.search(raw)):
        if (v:=re.fullmatch(r"(.+, )([A-Z][A-Za-z& ]{6,84})",raw[:m.start()])):
            cert["plain_imprint"]=True
            return v[1]+"*"+v[2]+"*"+raw[m.start():]
    return raw


def _credits(value,compact):
    # Compact initial groups and unabridged personal names have distinct
    # stopping conditions. The first non-name starts the article heading.
    a=[];left=value
    while ", "in left:
        part,rest=left.split(", ",1)
        names=re.split(r" and ",part)
        rule=_COMPACT if compact else _NAME
        if not all(rule.fullmatch(x)for x in names):break
        a.extend(names);left=rest
        if len(names)>1:break
    if not a or len(a)>28 or left==value or key(left)==key(value):return
    if not compact and len(a)<2:return
    return dict(authors=a,authors_raw=value[:-len(left)].rstrip(" ,")),left.rstrip(" ,.")


def _family(value):
    p=0;names=[]
    while p<len(value):
        m=_FAMILY.match(value,p)
        if not m:break
        part=m[0].strip();names.append(part.replace(", "," ").rstrip("."))
        p=m.end()
        if value.startswith(", ",p):p+=2;continue
        if value.startswith("& ",p):p+=2;continue
        break
    if not names or p>=len(value):return
    etal=value.startswith("et al. ",p)
    if etal:p+=7
    return dict(authors=names,authors_raw=value[:p].strip(),et_al=etal),value[p:].strip().rstrip(".")


def _recover(f,r,cert):
    s=_notation(f,cert)
    body=_PREFIX.sub("",s)
    if (t:=_AY.fullmatch(body)):
        if (r.get("year")!=t[2] or key(r.get("authors_raw"))!=key(t[1])or
            key(t[4])!=key(r.get("title"))or key(t[3])not in key(r.get("source"))):return
        fields=dict(title=t[3],source=t[4],year=t[2])
        if m:=re.fullmatch(r", (\d{1,4})(?:\((\d+)\))?\.",t[5]):
            rule=11;fields.update(volume=m[1],issue=m[2])
        elif m:=re.fullmatch(r"\. Retrieved from (https?://\S+)",t[5]):
            rule=13;cert["access_locator"]=m[1]
        elif m:=re.fullmatch(r"(?:, (\d+[-–]\d+))?\.",t[5]):
            if not re.search(r"(?i)conference|symposium|workshops",t[4]):return
            rule=12;fields["pages"]=m[1]
        else:return
        return rule,fields
    t=_SHEAR.fullmatch(body)
    if not t:return
    a,src,tail=t.groups()
    old_title=key(r.get("title"))
    if m:=_COMMA.fullmatch(tail):
        if (r.get("source")or not old_title or old_title!=key(src)or
               not (m[2]or m[3]) or not key(r.get("authors_raw"))):return
        if " and et al. "in a:
            q,title=a.split(" and et al. ",1)
            people=q.split(", ")
            if not all(_COMPACT.fullmatch(v)for v in people):return
            fields=dict(authors=people,authors_raw=q+" and et al.",et_al=True)
            title=title.rstrip(" ,.");rule=2
        else:
            if not (q:=_credits(a,True)):return
            fields,title=q
            rule=3 if a.rstrip()[-1]not in ",."else 0 if m[2]else 1
            if not m[3]or key(a)!=key(r["authors_raw"]):return
        if key(title)not in key(r["authors_raw"]):return
        fields.update(title=title,source=src,volume=m[1],issue=m[2],pages=m[3],year=m[4])
        return rule,fields
    if m:=_END.fullmatch(tail):
        if not (a.rstrip().endswith(".") and (q:=_family(a))):return
        fields,title=q
        if (old_title and old_title!=key(src)or key(title)not in key(r.get("authors_raw"))):return
        fields.update(title=title,source=src,year=m[3],volume=m[1],pages=m[2])
        return 5 if re.search("[-–]",m[2])else 4,fields
    if (m:=_LABELS.fullmatch(tail))or (m:=_FULL.fullmatch(tail)):
        if not a.rstrip().endswith(",")or not (q:=_credits(a,False)):return
        fields,title=q
        if key(title)not in key(r.get("authors_raw")):return
        if old_title and not (key(src).startswith(old_title) or old_title==key("Pages "+m[4])):return
        if m.re==_FULL:
            rule=10;fields.update(year=m[1],volume=m[2],issue=m[3])
        else:
            rule=9 if cert.get("displaced_tail")else 8 if cert.get("tail")else 6 if "Pages"in tail else 7
            fields.update(year=m[3],volume=m[1],issue=m[2])
        fields.update(title=title,source=src,pages=m[4])
        return rule,fields


def recover(f,r):
    from printed.complete_references import title_ok
    if (r.get("style")!="bracketed" or r.get("printed_structure") or not r.get("num")
            or (r.get("confidence")or{}).get("source")!="layoutx_region"
            or r.get("grammar")not in ("unknown","italic","noquote")or r.get("doi")
            or any(r.get(t) for t in ("publisher","editor","container_title"))):return
    if not (cert:=_outline(f,r))or not (read:=_recover(f,r,cert)):return
    rule,x=read
    if (r.get("et_al") and not x.get("et_al") or
        any(r.get(p) and key(r[p])!=key(x.get(p))for p in ("volume","issue","year","pages"))or
        not title_ok(x["title"])or len(key(x["title"]))<10 or _STOP.search(x["title"])or
        len(key(x["source"]))<4 or _STOP.search(x['source'])):return
    if not _isolate(f,cert,x["source"]):
        # A label can be printed in the same face. In this case require all
        # three readings of a closed physical span, or a closed source
        # followed by an explicit, separately printed retrieval address.
        if cert.get("tail"):
            if (min(len(cert["ocr_first"]),len(cert["ocr_tail"]))<3 or rule not in (8,9)):return
        elif rule in (6,7,11):
            if len(cert["ocr"])<3 or not (x.get("volume")and re.search(
                    r"(?i)\b(?:Journal|Review|Reports?|Transactions?|[a-z]+ in [a-z]+)\b",x["source"])):return
        elif rule==13 and cert.get("access_locator"):
            if len(cert["ocr"])<2 or not re.match(r"(?:[IVX]+|\d+)\s+[A-Z]",x['source']):return
        else:return
        cert["imprint_in_body_font"]=True
    if (x.get("authors")and key(x["authors"][0])not in key(r.get("authors_raw"))):return
    return NAMES[rule],{k:v for k,v in x.items()if v},cert

