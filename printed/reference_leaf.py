"""Bind a complete end-of-page bibliography band to the next indented run.

The first printed number (including a zero-padded number) and its successor
fix both margins for numbered references. For author-year lists the two
columns and the following outdent must also agree with the stored metadata.
"""
import re

from printed.reference_pages import key, plain
from printed.reference_register import _corrected_areas, _linegroup
from printed.reference_turns import _aligned

NAMES = (
    "locator_after_running_matter", "next_leaf_after_marked_year",
    "folio_in_numbered_heading", "source_after_indented_head",
    "numbered_year_at_new_leaf", "double_column_byline_ending",
    "numbered_suffix_after_second_author", "printed_serial_after_ordinal",
    "year_in_running_matter", "pages_after_title_dates",
    "byline_year_before_wrapped_title", "padded_ordinal_byline",
    "marked_volume_after_year", "ordinal_after_issue_caption",
    "internet_record_at_page_end", "conference_after_running_title", "padded_authors_with_break",
    "carried_heading_with_script_change", "displaced_page_of_serial",
)


def _num(t):
    m=re.match(r"^0*([1-9]\d{0,2})\.\s+(?=[^\W\d_])",plain(t))
    if m:
        return int(m[1])


def _wordrun(rows):
    return key("".join(r["text"] for r in rows))


def _end(page):
    col=page["columns"][-1]
    j=len(col)
    while j>1:
        current,prev=col[j-1],col[j-2]
        if current["baseline"]<.855*page["height"]:
            break
        text=plain(current["text"])
        if not (key(text).isdigit() or re.match(r"https?://",text) or
                re.search(r"Journal$|제\d+호.*\d+$",text)):
            break
        if (abs(current["baseline"]-prev["baseline"])>.2*prev["size"]
                and current["baseline"]-prev["baseline"]<2.45*prev["size"]):
            break
        j-=1
    return j


def _index_link(text):
    return bool(re.fullmatch(r"(?i)\s*(?:PUBMED|CROSSREF)(?:[|\s]+(?:PUBMED|CROSSREF))*\s*",text))


def _passage(flow,n,h0,h1,t0,t1,numbered):
    a,b=flow.at(n),flow.at(n+1)
    front,back=a["columns"][-1],b["columns"][0]
    head,tail=front[h0:h1],back[t0:t1]
    if not head or not tail or t1>=len(back):
        return
    size=head[0]["size"]
    if (not _linegroup(head) or not _aligned(tail,size) or
            len(head)>1 and head[1]["box"][0]<head[0]["box"][0]+.65*size
            or head[-1]["baseline"]<.735*a["height"] or tail[0]["baseline"]>.225*b["height"]
            or any(x["baseline"]>tail[0]["baseline"]-1.9*size for x in back[:t0])):
        return
    right=back[t1]
    if not numbered or not _index_link(right["text"]):
        if not (.62*size<tail[0]["box"][0]-right["box"][0]<5.4*size
                and .7*size<right["baseline"]-tail[-1]["baseline"]<3*size):
            return
        # A fully indented interior column must not be mistaken for an entry.
        if len(head)>1 and abs((tail[0]["box"][0]-right["box"][0])-
                              (head[1]["box"][0]-head[0]["box"][0]))>1.3*size:
            return
    x,y=_wordrun(head),_wordrun(tail)
    if (len(x)<15 or len(y)<3 or x not in a["stream"] or y not in b["stream"]
            or flow.locate(n,x)!=(len(a["columns"])-1,h0,h1-1,0,0)
            or flow.locate(n+1,y)!=(0,t0,t1-1,0,0)):
        return
    mark=x.lstrip("0") if numbered else x
    first,last=flow.ocr(n,mark),flow.ocr(n+1,y)
    if min(len(first),len(last))<1 or max(len(first),len(last))<2:
        return
    if numbered and min(len(first),len(last))<2:
        return
    return dict(first_page=n,first_column=len(a["columns"])-1,first=head,last_page=n+1,
                last_column=0,tail=tail,ignored_foot=front[h1:],ignored_top=back[:t0],
                ocr_first=first,ocr_tail=last,ocr_initial_text=mark,following=right,
                mode="numbered_leaf" if numbered else "serial_leaf",style="page")


def _panel_number(flow,row):
    n=row["page"]
    if not 0<n<flow.count or not row.get("num"):
        return
    num=_num(row["raw"])
    if not num or str(num)!=str(row["num"]):
        return
    a=flow.at(n)
    b=a["columns"][-1]
    end=_end(a)
    indices=[i for i in range(max(0,end-10),end)
             if _num(b[i]["text"])==num and b[i]["baseline"]>.59*a["height"]]
    if len(indices)!=1:
        return
    i=indices[0]
    x=_wordrun(b[i:end]).lstrip("0")
    if len(x)<18 or not key(row["raw"]).lstrip("0").startswith(x):
        return
    back=flow.at(n+1)["columns"][0]
    k=next((j for j,t in enumerate(back[:14]) if _num(t["text"])==num+1),None)
    if k is None or k<1:
        return
    last=k
    while last and _index_link(back[last-1]["text"]):
        last-=1
    if not last:
        return
    found=[]
    for begin in range(min(last,4)):
        proof=_passage(flow,n,i,end,begin,last,True)
        if proof:
            proof.update(ordinal=num,next_number=back[k],footer_after_tail=back[last:k])
            found.append(proof)
    if len(found)==1:
        return found[0]


def _from_numbers(row,proof,text):
    """Recover the journal, volume and pages after an OCR column jump."""
    from printed.complete_references import _numbered
    h=proof["first"]
    t=proof["tail"]
    prior=key(row["raw"]).lstrip("0")
    head=_wordrun(h).lstrip("0")
    tail=_wordrun(t)
    broken=prior[len(head):]
    if any(row.get(x) for x in ("volume","issue","pages","source")):
        return
    if len(head)<21 or not prior.startswith(head):
        return
    # Reference lists occasionally append a language tag after the page span.
    s=re.sub(r"(?i)\.\s+(?:Korean|Japanese|English|Chinese)\.?$",".",text).lstrip("0")
    if (h[-1]["text"].endswith("-") and re.match(r"^[a-z]{3,}\b",t[0]["text"])
            and re.search(r"[a-z]{3,}-$",h[-1]["text"])):
        # The source typography is kept verbatim in the attached panel.
        # Do not silently resolve a compound at this fold.
        proof["printed_joiner"]=h[-1]["text"].split()[-1]+t[0]["text"].split()[0]
    supplemental=re.search(r";(\d+)\((\d+ Suppl \d+)\):([a-zA-Z]?\d+[-–]\d+)[.]?$",s)
    if supplemental:
        if prior!=head+tail or not key(row["title"]).startswith(key("".join(supplemental.groups()))):
            return
        s=s[:supplemental.start()]+";"+supplemental[1]+":"+supplemental[3]+"."
    names=plain(row.get("authors_raw"))
    if not names:
        return
    # Independent verification of a conventional printed author abbreviation.
    transcribed = re.search(r", at al\. (?=[A-Z])",s)
    if transcribed and prior==head+_wordrun(proof["ignored_foot"])+tail:
        proof["printed_abbreviation"]=transcribed[0].strip(" ,")
        s=s[:transcribed.start()]+", et al. "+s[transcribed.end():]
    numbered=_numbered(dict(row,year=None,authors_raw=names.lstrip("0")),s)
    if not numbered:
        return
    base,fields,_=numbered
    if transcribed:
        fields["authors_raw"]=fields["authors_raw"].removesuffix("et al.")+"at al."
    if not fields.get("pages") or len(fields["authors"])<2 or not fields.get("volume"):
        return
    if not key(fields["title"]+fields["source"]) in head+tail:
        return
    if supplemental:
        fields["issue"]=supplemental[2]
        return 13,fields
    if base=="numbered_year_after_source" and prior.endswith(tail) and prior!=head+tail:
        extra=prior[len(head):-len(tail)]
        if (not 8<=len(extra)<=70 or not re.fullmatch("[a-z]+",extra)
                or not re.search("journal|issn|press",extra)
                or not proof["ignored_foot"] or fields["year"]!=row.get("year")):
            return
        proof["running_matter_in_ocr"]=extra
        return 2,fields
    if (base!="numbered_second_author" or key(row.get("title"))!=key(fields["authors"][1])
            or not fields["authors_raw"] or not key(row["authors_raw"]).lstrip("0").startswith(
                str(row["num"])+key(fields["authors"][0]))):
        return
    if h[-1]["text"].rstrip().endswith(",") and len(h)==1:
        # A byline may continue on the next leaf; a date cannot be its final name.
        if (not re.match(r"^(?:[A-Z][a-zA-Z\-]+ [A-Z]+[.,]|et al[.])",t[0]["text"]) or
                not (re.fullmatch(r"(?:19|20)\d{2};\d+:\d+[-–]\d+\.?",plain(row["raw"]).split(",")[-1].strip())
                     or broken==_wordrun(proof["ignored_foot"])+tail)):
            return
        return (11 if names.startswith("0") else 5),fields
    if len(h)>=2 and len(broken)>=6 and tail!=broken:
        # The old suffix often comes from a right-column citation much later on.
        if not re.search(r"\d{4};\d+:[a-zA-Z]?\d+[-–]\d+\s*[.]?$",plain(row["raw"])):
            return
        proof["unattached_suffix"]=broken
        return 6,fields


def _numbered_apa(row,proof,text):
    from printed.complete_references import _imprint, _boundary, title_ok
    raw=key(row["raw"]).lstrip("0")
    head=_wordrun(proof["first"]).lstrip("0")
    tail=_wordrun(proof["tail"])
    title=key(row.get("title"))
    text=re.sub(r"^0*\d+[.] ","",text)
    auth=re.fullmatch(r"(.+?)\s*\(((?:19|20)\d{2})\)[. ]+\s*(.+)",text)
    if not auth:
        return
    name=re.sub(r"([a-z])- ([A-Z])",r"\1-\2",auth[1].strip())
    a=key(name)
    old=key(row.get("authors_raw"))
    imprint=_imprint(auth[3])
    if not old or not imprint or not imprint[1].get("pages") or not imprint[1].get("volume"):
        return
    pair=_boundary(imprint[0])
    if not pair or not title_ok(pair[0]):
        return
    t,s,_=pair
    if len(key(t))<11 or key(t+s) not in head+tail:
        return
    new=dict(title=t,source=s,year=auth[2],**imprint[1])
    if (raw==head and not title and not row.get("pages") and not row.get("volume") and
            (not row.get("year") or row["year"]==auth[2]) and (old==a or a.startswith(old))):
        # If the break was inside a surname, verify all surnames and initials.
        if not row.get("year"):
            people=re.findall(r"([^\W\d_][^\W\d_'\-,]*?(?:['\-][^\W\d_]+)?), ((?:[A-Z]\. ?){1,4})",name)
            if len(people)<2 or key("".join(x+y for x,y in people))!=a:
                return
            new.update(authors_raw=name.rstrip("."),authors=[x+" "+y.strip().rstrip(".") for x,y in people])
            return 4,new
        return 10,new
    if (old==a and row["year"]==auth[2] and not row.get("volume") and not row.get("issue")
            and row.get("pages") and len(title)>=3 and key(s).startswith(title)
            and head.endswith(title) and re.fullmatch(r"[A-Z]{2,10}",row["title"])
            and not re.search(r"[가-힣]",s) and re.search(r"[가-힣]",str(row.get("source")))):
        proof["displaced_locator"]=row["pages"]
        return 3,new
    if (old==a and row["year"]==auth[2] and not row.get("pages") and row.get("volume")
            and row.get("issue") and re.fullmatch(r"\d+[-–]\d+\.?",proof["tail"][0]["text"].strip())
            and re.search(r"\bVol[.]\s*\d+,\s*No[.]",plain(row["raw"]),re.I)
            and key(s) in title and row["volume"]!=new.get("volume") and new.get("issue")):
        return 12,new



def _printed_footer(flow,row,proof):
    for column in flow.at(row["page"])["columns"]:
        for r in column[-3:]:
            if (r["baseline"]>.88*flow.at(row["page"])["height"] and key(r["text"])
                    and key(r["text"]) in key(row["raw"])
                    and re.search(r"(?i)\bVol[.]?\s*\d+,\s*No[.]?\s*\d+.+\d{4}",r["text"])):
                return r


def _split_quoted(flow,row,proof,text):
    from printed.complete_references import _imprint, _boundary, _journal, title_ok
    s=re.fullmatch(r"\d+\. (.{5,220}?), ((?:19|20)\d\d), [“\"]([^”\"]+?),[”\"] (.+)",text)
    if not s or row.get("pages") or not title_ok(s[3]):
        return
    same=key(row.get("title"))==key(s[3])
    names,year,title,suffix=s.groups()
    printed_names=key(names)
    fields=dict(title=title,year=year)
    if " and " not in names or re.search(r"\d",names):
        return
    if key(row.get("authors_raw"))!=printed_names:
        m=re.fullmatch(r"([^\W\d_'-]+), ((?:[A-Z]\. ){1,4})and ((?:[A-Z]\. ){1,4}[^\W\d_]+)",names)
        if (not m or not key(row["authors_raw"]).endswith(key(m[1])) or not row.get("num")
                or key(m[2]+" and "+m[3]) != key(row.get("title"))):
            return
        fields.update(authors_raw=names,
                      authors=[m[1]+" "+m[2].strip().rstrip("."),m[3]])
    hit=_imprint(suffix)
    footer=_printed_footer(flow,row,proof)
    if (not footer and same and str(row.get("year")) in title and not row.get("volume")
            and not row.get("issue") and proof["first"][-1]["text"].endswith(":")
            and re.fullmatch("[A-Z][0-9]+[-–][A-Z][0-9]+[.]?",plain(proof["tail"][0]["text"]))):
        if hit and _journal(hit[0]) and hit[1].get("volume") and hit[1].get("pages"):
            return 9,dict(fields,source=hit[0],**hit[1])
    if not footer or not proof["first_column"] or not row.get("volume") or not row.get("issue"):
        return
    proof["running_caption"]=footer
    if hit and hit[1].get("volume") and hit[1].get("pages") and hit[1].get("issue"):
        if not _journal(hit[0]) or not (same or fields.get("authors")):
            return
        return 8,dict(fields,source=hit[0],**hit[1])
    if (same and re.fullmatch(r"In Proceedings of [^:]+, [A-Z][^,]+ Conference, [^,]+, [A-Z]{2}[.]",suffix)
            and proof["tail"][0]["text"].startswith("Conference,")
            and key(suffix[:suffix.index("Conference,")])in key(row.get("source"))):
        proof["unverified_prior_locator"]={k:row[k] for k in ("volume","issue")}
        return 15,dict(fields,source=suffix.rstrip("."))
    if not same and key(row.get("authors_raw"))==printed_names and len(proof["first"])==1:
        web=re.fullmatch(r"([^,]+ Press), Accessed ([A-Za-z]+ \d{1,2}, (?:19|20)\d{2}), (https?://.+)",suffix)
        if web and key(proof["first"][0]["text"]).endswith(key(title.split()[0])):
            url=web[3].replace(" ","")
            if re.fullmatch(r"https?://[A-Za-z0-9./_-]+\.pdf",url):
                proof["unverified_prior_locator"]={k:row[k] for k in ("volume","issue")}
                proof["access_locator"]=url
                return 14,dict(fields,source=web[1]+", Accessed "+web[2]+", "+url)


def _online(row,proof,text):
    if row.get("source") or row.get("pages") or row.get("title") or not row.get("authors_raw"):
        return
    m=re.fullmatch(r"\d+\. ([\w\- ]{4,40})\. (.{7,170}) \[Internet\]\. (.{2,180}); c?((?:19|20)\d\d) "
                   r"\[cited \d{4} [A-Za-z]+ \d{1,2}\]\. Available from: (https?://.+?)(?:\. [A-Za-z]+\.)?",text)
    if not m or key(m[2])not in key(row["authors_raw"]) or not m[1].replace(" ","").isalpha():
        return
    if not key(row["authors_raw"]).startswith(key(m[1]+m[2])) or not proof["tail"]:
        return
    url=m[5].replace(" ","")
    if not re.fullmatch(r"https?://[A-Za-z0-9./_\-]+(?:[.]pdf|/)",url):
        return
    proof["access_locator"]=url
    if row.get("volume"):
        if row.get("issue")or not re.search(r"\b"+re.escape(str(row["volume"]))+r"\]",text):
            return
        proof["unverified_prior_locator"]={"volume":row["volume"]}
    return 14,dict(authors_raw=m[1],authors=[m[1]],title=m[2],year=m[4],source=m[3],publisher=m[3])


def _spelling(flow,proof,fields):
    """Join printed wrap hyphens only with independent word or stem evidence."""
    title=fields["title"]
    rows=proof["first"]+proof["tail"]
    for x,y in zip(rows,rows[1:]):
        a=re.search(r"\b([a-z]{2,})-$",x["text"])
        b=re.match(r"([a-z]{2,})\b",y["text"])
        if not a or not b:
            continue
        word=a[1]+b[1]
        part=a[1]+"-"+b[1]
        if part not in title:
            continue
        n=proof["last_page"] if y in proof["tail"] else proof["first_page"]
        votes={ch:[uid for uid,value in units if re.search(r"\b"+word+r"\b",value)]
               for ch,units in flow.words(n).items()}
        if sum(bool(u) for u in votes.values())>=2:
            proof.setdefault("intact_spelling",{})[word]=votes
        elif word.endswith("ed") and len(word)>=9:
            stem=word[:-2]
            forms=r"\b"+stem+r"(?:ation|ations|ing|s)\b"
            places=[nn for nn,s in flow.spelling().items() if re.search(forms,s,re.I)]
            if len(places)<2:
                continue
            proof.setdefault("printed_stem",{})[stem]=places
        else:
            continue
        title=title.replace(part,word)
    return dict(fields,title=title)


def _padded(flow,row,base):
    from printed.complete_references import _joined,_numbered
    num=row.get("num")
    if (base!="numbered_second_author" or not num or not re.fullmatch("[1-9]",str(num)) or
            row.get("pages") or row.get("source") or row.get("volume")):
        return
    n=row["page"]
    p=flow.at(n)
    raw=key(row["raw"]).lstrip("0")
    matches=[]
    for c,col in enumerate(p["columns"]):
        for i,z in enumerate(col):
            if not z["text"].startswith("0"+str(num)+".") or not key(z["text"]).startswith("0"+raw[:10]):
                continue
            for end in range(i+2,min(i+8,len(col))+1):
                block=col[i:end]
                if not key(block[-1]["text"]).endswith(raw[-14:]) or not _linegroup(block):
                    continue
                s=_wordrun(block)
                if s not in p["stream"] or flow.locate(n,s)!=(c,i,end-1,0,0):
                    continue
                votes=flow.ocr(n,s[1:])
                if len(votes)<2:
                    continue
                text=_joined(block[0]["text"],block[1:])
                x=_numbered(dict(row,authors_raw=row["authors_raw"].lstrip("0")),text[1:])
                if not x or x[0]!="numbered_second_author" or len(x[1]["authors"])<2:
                    continue
                fields=x[1]
                words=key(fields["title"]+fields["source"])
                if (words not in raw or not re.search(r"[a-z]-[a-z]",fields["title"])
                        or fields["year"]!=str(row["year"]) or row.get("issue")):
                    continue
                proof=dict(page=n,rows=block,column=c,ocr=votes,full_text=text,mode="padded_ordinal",
                           first=block,tail=[],first_page=n,last_page=n,ocr_first=votes,ocr_tail=votes)
                fixed=_spelling(flow,proof,fields)
                if fixed["title"]==fields["title"] or not proof.get("intact_spelling"):
                    continue
                # A single physical page has a single OCR witness set.
                for k in ("first","tail","first_page","last_page","ocr_first","ocr_tail"):
                    del proof[k]
                matches.append((16,fixed,proof))
    if len(matches)==1:
        return matches[0]



def _author_year(flow,n,row,base,fields,off):
    """Both sides can contain bad punctuation around a fold. The complete
    alphanumeric span, author/year and separate edition or official page
    range are required. Limit character recovery to well-delimited damage.
    """
    from printed.complete_references import _joined, title_ok
    accepted={"serial_decorated_source","serial_journal_in_title","serial_article_locator",
              "italic_source_in_heading","italic_source_with_volume"}
    if (base not in accepted or not row.get("year") or not fields.get("pages")
            or n>=flow.count or row.get("doi") or not (fields.get("volume") or row.get("volume"))):
        return
    pages=str(fields["pages"])
    if row.get("pages") and key(row["pages"])!=key(pages):
        return
    span=re.fullmatch(r"(\d+)[-–](\d+)",pages)
    reversed_pages=span and len(span[1])<=len(span[2]) and int(span[1])>int(span[2])
    if reversed_pages and (row.get("pages") or base!="serial_journal_in_title"):
        return
    before=key(row["raw"])
    if len(before)<25 or not before.endswith(key(pages)):
        return
    page=flow.at(n)
    end=_end(page)
    col=page["columns"][-1]
    if not end:
        return
    headpos=[i for i in range(max(end-9,0),end)
             if (key(col[i]["text"]).startswith(before[:9]) or
                 (key(col[i]["text"])[3:12]==before[3:12] and re.match(r"^[가-힣]{3}\s*\(",col[i]["text"])))]
    headpos=[i for i in headpos if _linegroup(col[i:end])]
    if len(headpos)!=1:
        return
    head=headpos[0]
    f=flow.at(n+1)["columns"][0]
    stops=[j+1 for j,t in enumerate(f[:10]) if key(t["text"]).endswith(key(pages))]
    if len(stops)!=1:
        return
    stop=stops[0]
    values=[]
    for start in range(min(4,stop)):
        proof=_passage(flow,n,head,end,start,stop,False)
        if not proof:
            continue
        h,t=proof["first"],proof["tail"]
        x,y=_wordrun(h),_wordrun(t)
        p=x+y
        if key(pages) not in y:
            continue
        title=fields.get("title") or row.get("title")
        source=fields.get("source") or row.get("source")
        if not title or not source:
            continue
        both=key(title+source)
        patch=dict(fields)
        if reversed_pages:
            proof["unresolved_printed_page_range"]=patch.pop("pages")
        if off:
            if (p!=before or len(h)!=1 or len(t)<2 or base!="italic_source_in_heading"
                    or not fields.get("title") or min(len(proof["ocr_first"]),len(proof["ocr_tail"]))<2):
                continue
            idx=18
        elif p!=before:
            if (m:=re.match(r"^([가-힣]{3})\s*\((?:19|20)\d\d\)",h[0]["text"])):
                if (p[3:]!=before[3:] or not row.get("authors") or len(row["authors"])!=1
                        or key(row["authors"][0])!=before[:3] or len(proof["ocr_tail"])<2
                        or not proof["following"]["text"].startswith(m[1])):
                    continue
                patch.update(authors=[m[1]],authors_raw=m[1])
            else:
                fixed=_corrected_areas(before,p,title,source)
                if not fixed or key(fixed[1])!=key(source) or key(fixed[0])==key(title):
                    continue
                new_t,new_s=fixed
                if not (title_ok(new_t) and key(new_t+new_s)in p):
                    continue
                title,source=new_t,new_s
                patch.update(title=title)
            idx=17
        elif base in ("serial_decorated_source","serial_article_locator"):
            if not (re.search(r"[“「\"]",h[0]["text"]) and len(proof["ocr_tail"])>=2):
                continue
            idx=1
        elif re.fullmatch(r"(?:\d+\(\d+\),\s*)?\d+[-–]\d+[.]?",plain(t[0]["text"])) and len(t)==1:
            if len(proof["ocr_tail"])<2 or not h[-1]["text"].rstrip().endswith(","):
                continue
            idx=7 if base.startswith("italic_source_") else 0
        elif (base.startswith("italic_source_") and len(h)==1 and
              min(len(proof["ocr_first"]),len(proof["ocr_tail"]))>=2):
            idx=7
        else:
            continue
        both=key(title+source)
        if (p.count(both)!=1 or str(row["year"])not in p[:p.index(both)]
                or not title_ok(title) or not key(row["authors_raw"]) in p[:p.index(both)]
                and not patch.get("authors")):
            continue
        text=_joined(h[0]["text"],h[1:]+t)
        proof.update(base_rule=base,full_text=text,printed_title=title,printed_source=source)
        values.append((NAMES[idx],patch,proof))
    return values[0] if len(values)==1 else None


def read(flow,rows,i,base,fields):
    from printed.complete_references import _joined, title_ok
    row=rows[i]
    if ((row.get("confidence")or{}).get("source")!="layoutx_region"
            or row.get("style")not in ("authoryear","numbered") or not row.get("authors_raw")
            or not 0<row["page"]<=flow.count):
        return
    n=row["page"]
    if row["style"]=="numbered" and row.get("num") and not row.get("doi"):
        if (padded:=_padded(flow,row,base)):
            k,patch,proof=padded
            proof.update(base_rule=base,printed_title=patch["title"],printed_source=patch["source"])
            return NAMES[k],patch,proof
        proof=_panel_number(flow,row)
        if proof:
            head=proof["first"]
            text=_joined(head[0]["text"],head[1:]+proof["tail"])
            item=(_from_numbers(row,proof,text) or _numbered_apa(row,proof,text)
                  or _split_quoted(flow,row,proof,text) or _online(row,proof,text))
            if item:
                k,patch=item
                patch=_spelling(flow,proof,patch)
                if not title_ok(patch["title"]) or key(patch["title"])not in key(text):
                    return
                proof.update(full_text=text,base_rule=base,
                             printed_title=patch["title"],printed_source=patch["source"])
                return NAMES[k],patch,proof
    found=_author_year(flow,n,row,base,fields,False)
    if found:
        rule,patch,proof=found
        if rule==NAMES[7] and patch.get("title"):
            # Two units can encode the same printed first row. Keep the
            # continuation on its native row when that row also recovers it.
            from printed.complete_references import _carry
            head=_wordrun(proof["first"])
            for k in range(i+1,len(rows)):
                peer=rows[k]
                if (peer.get("page")==n and peer.get("uid")==row.get("uid")
                        and peer.get("year")==row.get("year") and key(peer.get("raw"))==head):
                    alt=_carry(peer,flow)
                    if (alt and all(key(alt[1].get(field)or peer.get(field))==key(patch.get(field))
                                    for field in ("title","source","volume","issue","pages"))):
                        proof["complete_on_record"]=k+1
                        break
        return found
    # A second copy anchored on the following page can disambiguate a page offset.
    if (base=="italic_source_in_heading" and n+1<flow.count and
            any(other.get("page")==n+1 and len(key(other.get("raw")))>=20
                and key(row["raw"]).startswith(key(other["raw"])) for other in rows)):
        return _author_year(flow,n+1,row,base,fields,True)

