"""Read a physically bounded heading a second time when the original OCR misspelt the title.
Only the complete publication tail and the complete author/year head can delimit it.
"""
import re
from printed.reference_pages import key,plain

NAMES=("signed_nested_printed_heading","signed_quoted_printed_heading","signed_serial_printed_heading",
       "bibliography_internal_book_mark","translated_book_continued_at_fold")
_QUOTED={"nested_title_quotes","serial_quote_in_title","explicit_title_before_imprint","academic_subtitle_before_journal"}
_SERIAL={"serial_comma_in_title","serial_journal_in_title","serial_colon_pages","serial_decorated_source"}


def _panels(flow,n,head,tail):
    """Both ends must be part of the same aligned physical entry; reject multiple candidates."""
    for c in range(len(flow.at(n)["columns"])):
        rows,stream,offset=flow.column(n,c)
        for i,(start,right)in enumerate(offset):
            first=rows[i]
            if not stream[start:right].startswith(head):continue
            for j in range(i,min(i+10,len(rows))):
                row=rows[j]
                if j>i and (abs(row["size"]-first["size"])>.9 or row["baseline"]<=rows[j-1]["baseline"] or
                       row["baseline"]-rows[j-1]["baseline"]>2.9*row["size"] or
                       row["box"][0]<first["box"][0]-.25*row["size"]):break
                end=offset[j][1]
                if stream[start:end].endswith(tail):
                    yield c,rows[i:j+1]
                    break


def _extract(raw,rule,head,tail):
    if rule in _QUOTED:
        if m:=re.fullmatch(r"(.{2,72}?,\s*)「(.+)」\s*,\s*(.{8,200})",raw):
            mode=NAMES[0]
        elif m:=re.fullmatch(r"(.{2,82}?\d{4}[.]\s*)“(.+?)[.]?”\s*(.{8,200})",raw):
            mode=NAMES[1]
        else:return
        if key(m[1])!=head or key(m[3])!=tail:return
        title=m[2].strip()
        if (title.count("「")!=title.count("」")or title.count("『")!=title.count("』") or
            title.count("“")!=title.count("”")or re.search(r"」\s*,\s*『.{2,50}』\s*제?\d",title)):return
        title=re.sub(r"([」』])\s+([과의를와에])(?=\s)",r"\1\2",title)
        return mode,title
    from printed.complete_references import _boundary,_imprint
    if not (prefix:=re.match(r"(.{2,158}?\(\d{4}[a-z]?\)[.,]?\s*)(.*)$",raw)):return
    if key(prefix[1])!=head:return
    parsed=_imprint(prefix[2])
    if not parsed or not (q:=_boundary(parsed[0])):return
    title,source,kind=q
    if kind!="sentence" or key(source)+"".join(key(parsed[1].get(k))for k in ("volume","issue","pages"))!=tail:return
    return NAMES[2],title


def read_again(flow,row,base,fields,original):
    from printed.complete_references import _joined,_balanced,title_ok
    if (base not in _QUOTED|_SERIAL or not original or not fields.get("title")
         or not row.get("year") or not row.get("authors_raw") or row.get("printed_structure")):return
    a=key(plain(original));b=key(fields["title"])
    if len(b)<7 or a.count(b)!=1:return
    head,tail=a.split(b)
    year=key(row["year"])
    if (len(head)<2 or len(tail)<9 or key(row["authors_raw"])not in head or
        not (year in head or tail.endswith(year))or not re.search(r"\d{2,}",tail)or
        re.search(r"http|www|doi",tail)):return
    n=row["page"]
    panels=list(_panels(flow,n,head,tail))
    if len(panels)!=1:return
    c,lines=panels[0]
    raw=_joined(plain(lines[0]["text"]),lines[1:])
    reading=_extract(raw,base,head,tail)
    if not reading:return
    rule,title=reading
    typed=fields["title"]
    private=bool(re.search(r"[\ue000-\uf8ff\U000f0000-\U000fffff]",title))
    if private:
        if rule!=NAMES[0]or not (title:=_private_books(title,typed)):return
    title=_folds(lines,title,typed)
    s=key(title)
    if (not title_ok(title)or not _balanced(title)or key(raw)!=head+s+tail or
        re.search(r"[\ufffd\ue000-\uf8ff\U000f0000-\U000fffff]|https?://",title)
        or len(s)<7 or len(s)>270):return
    if rule==NAMES[2] and (len(lines)<2 or len(s)<18 or not fields.get("pages")or
        not fields.get("source") or not fields.get("volume")):return
    if len(head)<5 and (len(tail)<12 or not tail.endswith(year)):return
    # Every alphanumeric character of the new title must be present in a second reading.
    voters=flow.ocr(n,s)
    author=flow.ocr(n,head)
    imprint=flow.ocr(n,tail)
    cited=flow.ocr(n,a)
    if min(len(author),len(imprint))<2 or not cited or key(row.get("title"))==s:return
    whole=flow.ocr(n,head+s+tail)
    extra={}
    if private:
        # Match the number and order of internal titles and the literal text around the book names.
        first=flow.ocr(n,head+s[:min(len(s),8)])
        end=flow.ocr(n,s[-8:]+tail)
        if not (len(first)>=2 and (len(end)>=2 or
                len(cited)>=2 and re.fullmatch(r".+『[^『』]+』\s*[\u3400-\u9fff]{2}",title))):return
        if not whole and not flow.at(n)["stream"].count(head+s+tail)==1:return
        rule=NAMES[3];extra=dict(book_count=typed.count("『"),first=first,last=end)
    elif rule==NAMES[0]and not whole and len(lines)==2 and len(cited)>=2:
        # A second OCR stream must confirm the first line, where print differs from the raw.
        x=key(lines[0]["text"]);y=key(lines[1]["text"])
        first=flow.ocr(n,x);end=flow.ocr(n,y)
        if (not first or len(end)<2 or lines[1]["box"][0]-lines[0]["box"][0]<lines[0]["size"] or
                not a.endswith(y) or len(x)<14 or not flow.at(n)["stream"].count(head+s+tail)==1):return
        extra=dict(first=first,last=end,indented=True)
    elif (not whole or not voters or not set(voters)&set(author)&set(imprint)or
            rule==NAMES[2]and len(voters)<2):return
    proof=dict(page=n,column=c,mode="rows",rows=lines,ocr=whole or cited,ocr_printed=whole,ocr_raw=cited,
               extra=extra,ocr_author=author,
               ocr_imprint=imprint,ocr_title=voters,base_rule=base,full_text=raw,
               printed_title=title,attestation="complete_physical_entry_and_signed_imprint")
    return rule,dict(fields,title=title),proof


def _folds(lines,title,old):
    """Only remove a space created at a physical fold, when the OCR word explicitly spans it."""
    joined=title
    normalized=plain(old)
    for a,b in zip(lines,lines[1:]):
        left=plain(a["text"])
        right=plain(b["text"])
        if not (re.search(r"[가-힣]$",left)and re.match(r"^[가-힣]",right)):continue
        for width in (5,4,3,2,1):
            a1=re.search(r"[가-힣]{1,"+str(width)+r"}$",left)[0]
            b1=re.match(r"^[가-힣]{1,"+str(width)+r"}",right)[0]
            pair=a1+" "+b1
            if (joined.count(pair)==1 and pair not in normalized and
                normalized.count(a1+b1)==1 and key(joined).count(a1+b1)==1):
                joined=joined.replace(pair,a1+b1)
                break
    return joined


def _private_books(t,alt):
    """Repeated private marks must have exactly the same paired book structure in OCR."""
    marks=re.findall(r"[\ue000-\uf8ff\U000f0000-\U000fffff]",t)
    if not marks:return t
    n=alt.count("『")
    if (not n or alt.count("』")!=n or len(set(marks))!=1 or n*2!=len(marks)
            or any(p in t for p in "『』") or not re.fullmatch(r"(?:[^『』]*『[^『』]+』){"+str(n)+r"}[^『』]*",alt)):return
    chunks=t.split(marks[0])
    if not all(key(v)for v in chunks[1::2]):return
    seen=re.split(r"[『』]",alt)
    if any(key(v)!=key(u) for v,u in zip(chunks[::2],seen[::2])if not re.fullmatch(r"[\u3400-\u9fff]{2}",v.strip())):return
    if any(key(v).isdigit()and key(v)!=key(u) for v,u in zip(chunks[1::2],seen[1::2])):return
    return "".join(((" "if j%2 and j>0 and chunks[j-1][-1:].isalnum()else"")+("『"if j%2 else"』"if j else"")+s)
                   for j,s in enumerate(chunks))


def translated_book(flow,row,values,proof):
    """A translated book with a reference split immediately before the translator's note."""
    if (proof.get("style")!="row"or proof["first_page"]!=proof["last_page"] or
        len(proof["first"])!=1 or len(proof["tail"])!=2 or
        row.get("source") or row.get("pages") or row.get("volume") or len(proof["ocr_first"])<2):return
    n=proof["first_page"];first=proof["first"][0];a,b=proof["tail"]
    if not (first["font"]==a["font"]==b["font"] and first["size"]==a["size"]==b["size"]
            and a["box"][0]-first["box"][0]>first["size"] and abs(a["box"][0]-b["box"][0])<.4*a["size"]
            and abs(a["baseline"]*2-b["baseline"]-first["baseline"])<.3*first["size"]):return
    note=re.fullmatch(r"([가-힣]{3,9})\s+([가-힣 ]{5,45})[.]\s*\(([가-힣])",plain(a["text"]))
    close=re.fullmatch(r"([가-힣]{1,3})\s*(역|옮김|번역)\)[.]\s*([가-힣 ]{2,12}:\s*[가-힣 ]{2,28})[.]?",plain(b["text"]))
    old=plain(row.get("title"))
    if (not note or not close or not re.fullmatch(r"[가-힣 ]+:\s*[가-힣 ]{3,}\s[가-힣]",old)
            or old[-1] in "가의에와을를은는및이과한그더새"):return
    suffix=key(note[2]+note[3]+close[1]+close[2]+close[3])
    support=flow.ocr(n,suffix)
    if (len(suffix)<15 or len(set(support)&set(proof["ocr_first"]))<2 or
            len([ch for ch,ids in support.items() if row["uid"]in ids])<2):return
    printed=key(proof["full_text"])
    if flow.at(n)["stream"].count(printed)!=1:return
    pos=flow.locate(n,printed)
    if not pos or pos[3:]!=(0,0)or pos[2]-pos[1]!=2:return
    title=old+note[1]+" "+note[2]
    translated="("+note[3]+close[1]+" "+close[2]+")"
    if (not printed.endswith(key(title+translated+close[3]))or key(close[3])!=key(values["source"])):return
    return NAMES[4],dict(title=title,source=close[3]),dict(proof,
        attestation="printed_translator_and_publisher",ocr_full_tail=proof.get("ocr_tail"),ocr_tail=support,
        qualified_tail=suffix,printed_title=title,separate_note=translated,
        full_text=plain(first["text"])+note[1]+" "+note[2]+". "+translated+". "+close[3]+".")

