"""Bring a missing locator or a misclassified heading back into a printed reference.

Use two parsings: reading the old unit from the two ends, then scanning the
independently isolated printed column. The authors, delimiters, date, volume,
pages, full OCR rows and unique location are checked before accepting a panel.
"""
import re

from printed.reference_register import _corrected_areas, _words
from printed.reference_pages import key, plain

NAMES = (
    "numbered_locator_in_heading", "numbered_byline_before_heading",
    "year_inside_numbered_title", "journal_with_internal_script_damage",
    "marked_serial_with_displaced_glyph", "quoted_serial_with_physical_imprint",
    "serial_italic_instead_of_heading", "serial_overflow_into_heading",
    "abbreviated_quoted_serial", "inline_date_before_serial",
    "misplaced_italic_with_printed_spelling", "repeated_syllable_in_journal", "entry_cut_in_original",
)

_NUMERIC = {"numbered_year_after_source", "numbered_second_author", "numbered_title_in_authors"}
_TRANSFER = {"italic_source_in_heading", "italic_source_with_volume", "serial_journal_in_title"}
_MARKED = {"serial_decorated_source","reversed_marked_pages","quoted_pair_before_locator",
           "serial_article_locator","dot_between_volume_issue"}


def _numeric(flow,row, fields, base, proof, text, p):
    from printed.complete_references import _internal
    if (base not in _NUMERIC or row["style"] != "numbered" or row.get("source")
            or row.get("volume") or row.get("pages")
            or not proof["ocr"] or len(proof["rows"])<2):
        return
    # Require the same printed ordinal, a numbered byline, final date, volume and pages.
    hit = re.fullmatch(r"(\d+)[.]\s+(.+?)\s+((?:19|20)\d{2});\s*(\d+):\s*(\d+[-–]\d+)[.]?", plain(text))
    if (not hit or not re.match(re.escape(hit[1])+r"[.]\s+",plain(row["raw"]))
            or row.get("num") and str(row["num"]) != hit[1]):
        return
    reparsed = _internal(dict(row, raw=text))
    if not reparsed or reparsed[0]!=base:
        return
    patch = reparsed[1]
    if any(key(patch.get(k))!=key(v) or key(fields.get(k))!=key(v)
           for k,v in zip(("year","volume","pages"),hit.groups()[2:])):
        return
    if (not patch.get("authors") or len(patch["authors"])<2
            or len(patch["authors"])!=len(fields.get("authors",[]))
            or len(key(patch.get("title")))<14 or not patch.get("source")
            or key(patch["authors_raw"]+patch["title"]+patch["source"])!=key(hit[2])):
        return
    same_author = key(fields["authors_raw"])==key(patch["authors_raw"])
    same_title = key(fields["title"])==key(patch["title"])
    same_journal = key(fields["source"])==key(patch["source"])
    if sum((same_author, same_title, same_journal))!=2:
        return
    if base == "numbered_title_in_authors":
        if not (same_title and same_journal and str(row["year"]) != hit[3] and
                key(patch["title"]).endswith(str(row["year"])) and
                key(row["title"]).startswith(key(patch["source"])+hit[3])):
            return
        kind = 2
    elif hit[3] != str(row["year"]):
        return
    elif base == "numbered_year_after_source":
        if not key(row["title"]).startswith(hit[4]+key(hit[5])):
            return
        kind = 0
    else:
        if not key(row["title"]) or not key(row["title"]).startswith(key(fields["authors"][1])):
            return
        kind = 1
    if re.search(r"[a-z]-[a-z]",patch["title"]):
        # A hyphen at this particular physical end may be a typesetting break.
        # Remove only when both the previous reading and two OCR channels give
        # the exact unbroken *word*. Retain every other printed joiner.
        for a,b in zip(proof["rows"],proof["rows"][1:]):
            h = re.search(r"\b([A-Za-z]{3,})-$",a["text"])
            t = re.match(r"^([a-z]{3,})\b",b["text"])
            if not h or not t:
                continue
            token = h[1]+t[1]
            spelling = r"\b"+re.escape(token)+r"\b"
            if not re.search(spelling,fields["title"]) or len(proof["ocr"])<2:
                continue
            votes = {ch:[uid for uid,part in runs if re.search(spelling,part)]
                     for ch,runs in flow.words(row["page"]).items()}
            if sum(bool(v) for v in votes.values())>=2:
                proof.setdefault("unbroken_words",{})[token]=votes
                patch = dict(patch,title=patch["title"].replace(h[1]+"-"+t[1],token))
    return kind, patch


def _languages(origin, printed):
    """Allow a CJK character lost in a run of OCR markup, not an unmatched sentence."""
    a,b=key(origin),key(printed)
    if not a or not b or len(b)<5:
        return
    if a==b:
        return origin
    for m in re.finditer(r"[a-z]{3,12}|[一-鿿]{1,3}",a):
        left,right=a[:m.start()],a[m.end():]
        if a.count(m[0])==2 and left and b.startswith(left) and len(a)-len(b) in (2,4,6):
            mid=b[len(left):len(left)+len(m[0])-(len(a)-len(b))//2]
            if re.fullmatch("[가-힣]{1,2}",mid) and a.replace(m[0],mid)==b:
                found=re.sub(re.escape(m[0]),mid,origin,flags=re.I)
                if key(found)==b:
                    return found
        if not (left and right and b.startswith(left) and b.endswith(right)):
            continue
        mid=b[len(left):len(b)-len(right)]
        if re.fullmatch("[가-힣]{1,3}",mid):
            found=re.sub(re.escape(m[0]),mid,origin,flags=re.I)
            if key(found)==b:
                return found
    # Replacement marks are not letters; remove them only if the resulting
    # field is itself attested character for character.
    if "\ufffd" in origin and origin.count("\ufffd")==1:
        a,b=origin.split("\ufffd")
        s=key(printed)
        if key(a) and key(b) and s.startswith(key(a)) and s.endswith(key(b)):
            mid=s[len(key(a)):len(s)-len(key(b))]
            if re.fullmatch("[가-힣]{1,2}",mid):
                return a+mid+b


def _marked(row, fields, base, proof, text, p, q, area):
    old_t = fields.get("title") or row["title"]
    old_s = fields.get("source") or row.get("source")
    t,s,kind = q
    if (base not in _MARKED or not old_s or not fields.get("pages")
            or not (fields.get("volume") or fields.get("issue"))):
        return
    if not area and key(s)==key(old_s) and re.search("[가-힣]", t):
        clean=_languages(old_t, t)
        if clean:
            area = clean,old_s
        elif (re.search(r"[一-鿿]",old_t) and "『" in text and "』" in text
              and re.search("[☑▶]",old_s) and len(key(t))==len(key(old_t))
              and proof["ocr"]):
            area = t,s
    if not area:
        return
    title,source = area
    if "\ufffd" in title:
        title = _languages(old_t,t)
    if not title or key(t)!=key(title) or key(source)!=key(s):
        return
    if base=="dot_between_volume_issue" and proof["ocr"] and re.search(r"\d+[.]\d+:\s*\d+[-–]\d+",text):
        number = 8
    elif (old_t!=title and re.search(r"[A-Za-z]{3,}|\ufffd",old_t)
            and not re.search("[A-Za-z]{3,}",title)):
        number = 4
    elif (re.search(r"[“「｢『\uf000\"]", text) and re.search(r"[”」｣』\uf000\"]",text)
          and (proof["ocr"] or min(map(len,proof["ocr_by_row"]))>0)):
        number = 5
    else:
        return
    return number, dict(fields,title=title,source=source)


def _reading(row, fields, base, proof, text, p):
    from printed.complete_references import _body,_imprint,_boundary,_journal,_closed_run
    if (base not in _MARKED|_TRANSFER or not fields.get("pages")
            or not (fields.get("volume")or fields.get("issue"))):
        return
    body=_body(row,text)
    if not body:
        return
    # The volume and page span must precede any DOI. A URL by itself is insufficient.
    body=re.split(r"\s+https?://(?:dx\.)?doi\.org/",body,flags=re.I)[0].strip()
    hit=_imprint(body)
    if not hit or any(key(fields.get(k))!=key(hit[1].get(k)) for k in ("volume","issue","pages")):
        return
    t0,s0=fields.get("title")or row.get("title"),fields.get("source")or row.get("source")
    if not t0 or not s0:
        return
    area=_corrected_areas(key(row["raw"]),p,t0,s0)
    q=_boundary(hit[0])
    if base in _MARKED:
        return _marked(row,fields,base,proof,text,p,q,area) if q else None
    if not fields.get("volume") or not re.search(r"[-–]",str(fields.get("pages"))) or len(key(t0))<9:
        return
    if not q and area and base=="italic_source_in_heading" and len(proof["ocr"])>=2:
        m=re.fullmatch(r"(.+),\s*([A-Z][A-Za-z &]{6,80})",hit[0])
        if m and key(m[1])==key(area[0]) and key(m[2])==key(s0) and _journal(m[2]):
            return 9,dict(fields,title=area[0],source=s0)
    if not q:
        return
    t,s,kind=q
    if (not _journal(s) or re.search(r"특집호\s*:|(?i:\bet al\.|www\.|https?://)|[\ufffd\ue000-\uf8ff]",t)
            or len(key(s))<3 or re.search(r"[\ufffd\ue000-\uf8ff]",s)):
        return
    if (not area and key(t)==key(t0) and proof["ocr"] and re.fullmatch(r"[가-힣 ]+",s)
            and len(key(s))==len(key(s0))+1 and any(
                key(s)[i]==key(s)[i-1] and key(s)[:i]+key(s)[i+1:]==key(s0)
                for i in range(1,len(key(s))))):
        return 11,dict(fields,title=t0,source=s)
    if (not area and base in ("italic_source_in_heading","italic_source_with_volume")
            and proof["ocr"] and key(row["title"]).startswith(key(s0)) and key(s0)==key(s)
            and len(key(t))>23 and (change:=_closed_run(key(t0),key(t))) and not change[1]):
        if (len(change[0])==1 and change[0].isascii() and change[0].isalpha()
                and key(t0)[-8:]==key(t)[-8:] and re.search(r"[a-z]",t)):
            proof["printed_spelling"]=dict(ocr_reading=t0,printed=t)
            return 10,dict(fields,title=t,source=s0)
        if (len(proof["ocr"])>=2 and key(t0).startswith(key(t)) and 3<=len(change[0])<=8
                and t0.casefold().endswith(t.split()[-1].casefold()+change[0])
                and re.search(r"\b[a-z]{3,5}[.]\s+[A-Z]",hit[0]) and fields.get("issue")):
            proof["as_printed_abbreviation"]=dict(ocr_reading=t0,printed=t)
            return 12,dict(fields,title=t,source=s)
    if area and key(t)==key(area[0]) and key(s)==key(area[1]):
        title,source=area
    elif key(t)==key(t0) and (fixed:=_languages(s0,s)) and key(fixed)==key(s):
        title,source=t0,fixed
    elif key(s)==key(s0) and (fixed:=_languages(t0,t)) and key(fixed)==key(t):
        title,source=fixed,s0
    elif key(t)==key(t0) and len(proof["ocr"])>=2 and re.search(r"\bJournal\b",s):
        title,source=t0,re.sub(r"([a-z])- ([A-Z])",r"\1-\2",s)
    else:
        return
    if (" " in t0 and " " not in title or any("\ufffd"in value for value in (title,source))
            or key(title+source) not in p):
        return
    if (re.search("[가-힣]",title+source) and
            (re.search(r"[a-z]{3,}[가-힣]|[가-힣][一-鿿]|[가-힣][a-z]{3,}", t0+s0)
             and not re.search("[a-z]{3,}[가-힣]|[가-힣][一-鿿]|[가-힣][a-z]{3,}",title+source))):
        number=3
    elif base in ("italic_source_in_heading","italic_source_with_volume"):
        if not key(row["title"]).startswith(key(s0)):
            return
        number=6
    elif base=="serial_journal_in_title" and key(row["title"]).startswith(key(t0+s0)):
        number=7
    else:
        return
    return number,dict(fields,title=title,source=source)


def read_panel(flow,row,fields,base,proof,text,p):
    from printed.complete_references import title_ok
    result=(_numeric(flow,row,fields,base,proof,text,p)
            or _reading(row,fields,base,proof,text,p))
    if not result:
        return
    k,patch=result
    if not title_ok(patch["title"]) or p.count(key(patch["title"]+patch["source"]))!=1:
        return
    for field in ("title","source"):
        x=patch[field]
        if k>=3 and not re.search(r"[가-힣]",x):
            patch[field]=_words(x,proof["rows"])
    if any(key(row.get(k))!=key(x) and row.get(k) for k,x in patch.items()if k in ("volume","issue","pages")):
        return
    proof.update(full_text=text, printed_title=patch["title"], printed_source=patch["source"])
    return NAMES[k],patch,proof

