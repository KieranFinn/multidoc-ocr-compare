"""Rebuild numbered periodical entries inside independent printed hanging bands.

The text layer, its physical row order and saved OCR must corroborate the body.
The list label is an anchor and never a replacement for an existing record ID.
The imprint is read from the right before classifying any numbers in the title.
"""
import re
import unicodedata as ud
from printed.reference_pages import key,plain
from printed.reference_register import _linegroup

NAMES=("numbered_footer_date","numbered_year_inside_pages","numbered_volume_from_heading",
       "numbered_supplement_issue","numbered_electronic_locator","numbered_social_byline",
       "numbered_language_after_pages","numbered_discussion_after_pages","numbered_split_badges",
       "numbered_alternate_byline","numbered_annotated_heading","numbered_printed_order",
       "numbered_combining_marks","numbered_preceding_zero","numbered_regex_band",
       "numbered_serial_boundary","numbered_raised_trade_symbol")
_HEAD=re.compile(r"^(\d{1,3})[.]\s+(?=[^\W\d_])")
_YEAR=re.compile(r"\b(?:18|19|20)\d\d\s*;\s*\d")
_BADGE=re.compile(r"(?i)(?:[|*\s]+(?:PUBMED|CROSSREF))+(?:[|*\s]*)$")
_FOOT=re.compile(r"(?i)\s+(?:www\.[^\s]+\s+)?https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/\S+)\s*$")
_END=re.compile(r"\s+(?P<year>(?:18|19|20)\d\d)\s*;\s*(?P<volume>\d{1,4})"
     r"(?:\s*[(](?P<issue>\d{1,3}(?: Suppl| Pt \d+)?|Suppl \d{1,2})[)]|\s+(?P<extra>Suppl \d{1,2}|Spec No))?"
     r"\s*[:;]\s*(?P<pages>[A-Za-z]{0,6}-?\d{1,18}[A-Za-z]?(?:\.[eE]?\d+)?"
     r"(?:\s*[-–]\s*[A-Za-z]?\d+[A-Za-z]?){0,2}(?:,\s*(?:\d+|[ivx]+))?)"
     r"(?:;\s*(?P<note>discussion \d+(?:-\d+)?))?\.?(?:\s+(?P<lang>Korean|Spanish|French|German|Chinese|Japanese)\.)?$")
_TITLE=re.compile(r"(?P<title>.{5,720}[.?!])\s+(?P<source>[A-Z][A-Za-z&()'’\- ]{1,78})[.]?$")
_PERSON=re.compile(r"(?:[^\W\d_][^\W\d_’'\-]*(?:[’'\-][^\W\d_]+)* ){1,5}[A-ZÀ-ÖØ-Þ]{1,5}(?: 2nd| 3rd| Jr| Sr)?")
_GROUP=re.compile(r"\b(?:Committee|Council|Group|Panel|Academy|Society|Association|Taskforce|Institute|Consortium|Division|Section)\b")
_ACC=re.compile(r"([^\W\d_])\s*([\u0300-\u036fˇ\x60])")
_PAGE_END=re.compile(r"\d{4}\s*;\s*\d|[©@]|https?://|[Pp][Uu][Bb][Mm][Ee][Dd]")

def _original(flow,r):
    raw=plain(r["raw"])
    old=_HEAD.match(raw)
    if not old or not _YEAR.search(raw):return
    core=raw[old.end():]
    doi=r.get("doi");foot=None
    if link:=_FOOT.search(core):
        if not doi or link[1].lower()!=doi.lower():return
        page=flow.at(r["page"])
        foot=next((x for col in page["columns"] for x in col
                  if doi in x["text"] and x["box"][1]>.86*page["height"]
                  and key(x["text"]).endswith(key(doi))),None)
        if not foot:return
        core=core[:link.start()]
    elif doi:return
    core=_BADGE.sub("",core)
    return old[1],plain(core.strip("* ")),foot

def _layout(band):
    if _linegroup(band):return True
    if (len(band)>1 and _BADGE.search(band[-1]["text"])
            and re.match(r"(?:19|20)\d\d;",band[-1]["text"])
            and 0<band[0]["size"]-band[-1]["size"]<1.55):
        # A short numeric tail shares a baseline with the smaller badge.
        return _linegroup(band[:-1]+[dict(band[-1],size=band[0]["size"])])
    return False

def _continuous(text,old):
    def across(m):
        a,b=m.groups()
        if a+b in old and a+"-"+b not in old:return a+b
        return a+"-"+b
    v=re.sub(r"([A-Za-z]+)-\s+([a-z]+)",across,text)
    v=re.sub(r"(?<=\w)/\s+(?=[a-z])","/",v)
    return re.sub(r"([”])(?=[a-z])",r"\1 ",v)

def _names(x):
    etal=False;group=False;out=[];mixed=[]
    for part in re.split(r";\s*",x):
        names=part.split(", ")
        if names[-1].casefold()=="et al":etal=True;names.pop()
        if not names:return
        if all(_PERSON.fullmatch(y)and not re.search(r"\bGroup[A-Z]",y)for y in names):
            out.extend(names);continue
        if _GROUP.search(part) or re.search(r"\bGroup[A-Z]",part):
            group=True
            if len(names)>1 and all(_GROUP.search(z)for z in names):
                out.append(part);continue
            for v in names:
                if re.search(r"\bGroup[A-Z]",v):
                    out.append(v);mixed.append(v)
                elif _PERSON.fullmatch(v):out.append(v)
                elif _GROUP.search(v):
                    if re.search(r"[a-z][A-Z][a-z]+|\b[A-Z]{2}[a-z]{3,}| [A-Z]{1,2}$",v):mixed.append(v)
                    out.append(v)
                else:return
        elif len(names)>=3 and sum(bool(_PERSON.fullmatch(y))for y in names)==len(names)-1 and all(
                _PERSON.fullmatch(y)or re.fullmatch(r"[A-Z][a-z]{3,}",y) for y in names):
            out.extend(names)
        else:return
    return out,etal,group,mixed

def _accents(flow,n,s,prior):
    # Encoding of composed letters can be split into a bare glyph and a
    # combining accent. Reattachment must occur in an independent transcript.
    def letter(m):
        a,b=m.groups()
        b={"ˇ":"\u030c","\x60":"\u0300"}.get(b,b)
        return ud.normalize("NFC",("i"if a=="l"and b=="\u0301"else a)+b)
    v=_ACC.sub(letter,s).replace("ό","ó")
    if v==s:return s,{}
    alts=[v]
    if key(prior)!=key(s) and _ACC.search(s):
        letters=lambda y:"".join(c for c in ud.normalize("NFD",key(y))if c.isalnum())
        if letters(prior)==letters(v)or letters(prior)==letters(s):alts.append(prior)
    for alt in alts:
        votes=flow.ocr(n,key(alt))
        if votes and not _ACC.search(alt):return alt,votes
    return s,{}

def _split(flow,n,body,prior,cert):
    tail=_END.search(body)
    if not tail:return
    left=body[:tail.start()]
    names=None
    for split in re.finditer(r"[.]{1,2} +",left):
        a=left[:split.start()].replace(" ,",",")
        if re.search(r"(?:\b[A-Z]\.)+[A-Z]$",a):continue
        trial,votes=_accents(flow,n,a,prior.split(". ",1)[0])
        names=_names(trial)
        if not names and _ACC.search(a):names=_names(_ACC.sub(r"\1",a))
        if names:
            if votes:
                cert.update(encoded_byline=a,transcribed_byline=votes)
                a=trial
            elif _ACC.search(a):
                names=([w for w in a.split(", ") if w!="et al"],*names[1:])
            b=left[split.end():];break
    if not names:
        match=re.match(r"([^.;]{6,260})\.\s+",prior)
        if not match or not (names:=_names(match[1])):return
        a=match[1]
        if not left.startswith(a+" "):return
        b=left[len(a):].strip()
        cert["inferred_stop"]=a
    if not (parsed:=_TITLE.fullmatch(b)):return
    title=parsed["title"].rstrip(".");src=parsed["source"]
    if (not title or not src or _PAGE_END.search(b) or re.match(r"^In:",title)
            or re.search(r"\b[A-Z][a-z]+ [A-Z]{1,3}, [A-Z]",title)
            or any(z.count("(")!=z.count(")")for z in [title,src])
            or len(src.split())>12):return
    by,et,group,mixed=names
    if mixed or _ACC.search(a):cert["unverified_byline"]=mixed or [a]
    if group:cert["group_byline"]=True
    if tail["note"] or tail["lang"]:cert["separate_note"]=tail["note"]or tail["lang"]
    if "™"in prior and "TM"in title:
        for term in re.findall(r"([A-Za-z0-9-]+)™",prior):
            title=title.replace(term+"TM",term+"™")
    fields=dict(authors=by,authors_raw=a+("."if a.endswith("et al")else""),
            year=tail["year"],title=title,source=src,volume=tail["volume"],
            pages=re.sub(r"\s*([-–])\s*",r"\1",tail["pages"]))
    if et:fields["et_al"]=True
    if tail["issue"]or tail["extra"]:fields["issue"]=tail["issue"]or tail["extra"]
    return fields


def _rule(r,x,cert,old,printed):
    if cert.get("raised_symbol"):return 16
    if (r.get("confidence")or{}).get("source")=="regex":return 14
    if cert.get("printed_number"):return 11
    if cert.get("variant_in_ocr"):return 10
    if cert.get("footer"):return 0
    if cert.get("group_byline"):return 5
    if cert.get("encoded_byline")or cert.get("unverified_byline"):return 12
    if r.get("year")and r["year"]!=x["year"]:return 1
    if r.get("volume")and r["volume"]in x["title"]:return 2
    if x.get("issue"):return 3
    if cert.get("separate_note"):return 7 if cert["separate_note"].startswith("discussion")else 6
    if re.match(r"[A-Za-z]{2}|\d{8,}",x["pages"]):return 4
    if cert.get("inferred_stop")or r.get("source")and key(r["source"])!=key(x["source"]):return 9
    if printed.startswith("0"):return 13
    if re.search(r"(?i)PUBMED|CROSSREF",r["raw"]):return 8
    return 15

def _coherent(r,fields,cert):
    # No known locator is displaced unless the value is inside a title, a
    # publisher's footer or a misread part of the imprint itself.
    y=r.get("year")
    if (y and y!=fields["year"] and y not in fields["pages"] and y not in fields["title"]
            and not (cert.get("footer") and y in r["doi"])):return False
    if r.get("et_al")and not fields.get("et_al"):return False
    vol=r.get("volume")
    if vol and vol not in (fields["year"],fields["volume"]) and vol not in fields["title"]:return False
    if r.get("issue")and r["issue"]!=fields.get("issue"):return False
    return True

def _alignment(flow,n,prior,body,cert):
    full=key(body);stored=key(prior)
    votes=flow.ocr(n,full)
    if not votes:return
    if full==stored:return votes
    # A literal OCR omission is accepted only when there are two complete
    # transcriptions of the print and both ends of the old entry survive.
    if (len(votes)>=2 and len(full)>70 and full[:29]==stored[:29]and full[-29:]==stored[-29:]
            and abs(len(full)-len(stored))<=5 and
            any(full[:i]+full[i+k:]==stored or stored[:i]+stored[i+k:]==full
                for i in range(29,min(len(full),len(stored))-28) for k in (1,2,3))):
        cert["variant_in_ocr"]="lost_type"
        return votes
    if key(re.sub(r"\\alpha\b","α",prior))==full and len(votes)>=2:
        cert["variant_in_ocr"]="math"
        return votes
    if (key(body.replace("ό","ó"))==stored and len(flow.ocr(n,stored))>=2):
        cert["variant_in_ocr"]="accented_omicron"
        return votes
    if (_ACC.search(body)and key(_ACC.sub(r"\1",body))!=stored and
            len(flow.ocr(n,stored))>=2 and full[12:]==stored[12:]and len(stored)==len(full)):
        letters=lambda x:"".join(t for t in ud.normalize("NFD",x)if t.isalnum())
        if letters(full)==letters(stored):
            cert["variant_in_ocr"]="separate_accent"
            return votes
    if cert.get("printed_number") and len(votes)>=2 and "®" in body and "\\circledR" in prior:
        raw=key(prior.replace("\\circledR",""))
        if raw[12:]==full[12:]and len(raw)==len(full)and sum(a!=b for a,b in zip(raw,full))==1:
            cert["variant_in_ocr"]="initial_and_registered_symbol"
            return votes

def _one(flow,n,r,c,rows,k,z,orig):
    no,prior,foot=orig
    band=rows[k:z]
    raw=plain(" ".join(v["text"]for v in band))
    sentence=raw;raised=None
    if not _layout(band):
        raised=_raised(flow,n,band)
        if not raised:return
        sentence=raised["reading"]
    head=_HEAD.match(sentence)
    if not head or not int(head[1]):return
    whole=key(sentence)
    if (flow.locate(n,key(raw))!=(c,k,z-1,0,0)or flow.at(n)["stream"].count(whole)!=1):return
    body=sentence[head.end():]
    cert=dict(page=n,rows=band,column=c,full_text=sentence,mode="hanging_numbered",heading=head[1])
    if raised:cert.update(raised_symbol=raised)
    if int(no)!=int(head[1]):
        numbers=[int(m[1])for x in rows if abs(x["box"][0]-rows[k]["box"][0])<.45*x["size"]
                 and (m:=_HEAD.match(x["text"]))]
        u=int(head[1])
        if (numbers.count(u)!=1 or numbers.index(u)==0 or
                numbers[numbers.index(u)-1:numbers.index(u)+2]!=[u-1,u,u+1]
                or len(flow.ocr(n,whole))<2):return
        cert.update(printed_number=head[1],number_sequence=numbers)
    if foot:cert.update(footer=foot,unverified_prior_locator={"doi":r["doi"]})
    if not (votes:=_alignment(flow,n,prior,body,cert)):return
    if (r.get("confidence")or{}).get("source")=="regex"and len(votes)<2:return
    cert.update(ocr=votes)
    fields=_split(flow,n,_continuous(body,prior),prior,cert)
    if not fields or not _coherent(r,fields,cert):return
    rule=NAMES[_rule(r,fields,cert,no,head[1])]
    return rule,fields,cert

def recover(flow,items,i):
    r=items[i];n=r["page"]
    if (r.get("style")!="numbered"or r.get("pages")or r.get("publisher")or r.get("editor")
            or not 1<=n<=flow.count or not (orig:=_original(flow,r))):return
    if r.get("num")is not None and int(orig[0])!=int(r["num"]):return
    choices=[]
    for c,rows in enumerate(flow.at(n)["columns"]):
        for k,t in enumerate(rows):
            m=_HEAD.match(t["text"])
            if not m:continue
            if (int(m[1])!=int(orig[0]) and int(m[1])!=i+1 and
                    int(orig[0]) and sum(a.get("num")==int(orig[0])for a in items)<2):continue
            for z in range(k+1,min(len(rows),k+11)+1):
                if (z>k+1 and _HEAD.match(rows[z-1]["text"])and
                        abs(rows[z-1]["box"][0]-t["box"][0])<.5*t["size"]):break
                if not key(rows[z-1]["text"]):continue
                if not _YEAR.search(" ".join(x["text"] for x in rows[k:z])):continue
                if v:=_one(flow,n,r,c,rows,k,z,orig):choices.append(v)
    if len(choices)!=1:return
    rule,x,cert=choices[0]
    if r.get("num")is None:
        # A second pass can store the same numbered citation as a separate
        # unnumbered occurrence. Keep its place and expose the primary reading.
        for j,a in enumerate(items):
            if (i!=j and a.get("page")==n and a.get("num")==int(orig[0])
                    and key(orig[1]) in key(a.get("raw"))):
                cert["complete_on_record"]=j+1
                break
    return rule,x,cert


def _raised(flow,n,band):
    for i,(right,left)in enumerate(zip(band,band[1:])):
        size=left["size"]
        if (not i or not re.match(r"^[˓�®]\s+\w",right["text"])or
            abs(left["box"][2]-right["box"][0])>.36*size or
            abs(left["box"][3]-right["box"][3])>.25*size or
            not 0<left["baseline"]-right["baseline"]<.7*size or
            left["font"]!=right["font"]or not _linegroup(band[:i]+band[i+1:])):continue
        before=key(left["text"])[-13:];after=key(right["text"][1:])[:12]
        signs={}
        for ch,units in flow.words(n).items():
            for uid,text in units:
                if any(key(text[:m.start()]).endswith(before)and key(text[m.end():]).startswith(after)
                       for m in re.finditer("®",text)):
                    signs[ch]=uid
        if len(signs)<2:continue
        val=plain(" ".join(t["text"]for t in band[:i]+[
            dict(left,text=left["text"]+"®"+right["text"][1:])]+band[i+2:]))
        return dict(reading=val,units=signs,raised_row=i,base_row=i+1)

