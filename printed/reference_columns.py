"""Independently read complete, indented serial entries after the raw parser abstains.

Two printed copies count as two physical occurrences. A single stored work may
span copies only when they agree on the work, imprint and locator. Independent
occurrences of the same work in the stored list keep their original identities.
"""
import re
from printed.reference_pages import key, plain
from printed.reference_register import _linegroup

NAMES=(
    "repeated_issue_locator","repeated_source_word","duplicate_imprints_in_list",
    "imprint_past_running_head","imprint_without_volume","article_with_disputed_endpoint",
    "quoted_english_journal_spelling","quoted_korean_heading_stroke","title_before_fused_journal",
    "title_from_italic_volume","journal_stroke_after_sentence","subscript_inside_journal",
    "private_use_imprint","intraword_non_latin_mark","korean_name_and_heading",
    "article_with_broken_imprint","article_after_discretionary_break"
)
_ALLOWED=("serial_journal_in_title","serial_colon_pages","serial_decorated_source",
         "serial_article_locator","italic_source_in_heading","italic_source_with_volume")
_CITE=re.compile(r"\((?:18|19|20)\d\d\)")
_MARK=re.compile(r"(?<=[a-z])[\ua800-\ua82f](?=[a-z])")
_PRIVATE=re.compile(r"([\ue000-\uf8ff]{6,55})(?=, \d{1,3}\(\d+\), )")
_LEAF=re.compile(r"\d{1,3}\(\d{1,3}\)\s*:\s*\d{1,5}[-–]\d{1,5}\.?")
_FRAMES=re.compile(r"(?i)(?:https?://|[{}]|[A-Za-z]\d{3}[:/]|[|])")
_POINT=re.compile(r"^(.+?),\s*(\d{1,5}[-–]\d{1,5})\.?$")


def _cross(flow,n,col,rows):
    """A bare numeric line below a running head can be a complete last line."""
    if len(flow.at(n)["columns"])!=1 or n>=flow.count or not rows[-1]["text"].endswith(","):
        return
    if rows[-1]["baseline"]<.77*flow.at(n)["height"] or len(rows)<2:
        return
    next_sheet=flow.at(n+1)
    if len(next_sheet["columns"])!=1:return
    top=next_sheet["columns"][0]
    if len(top)<4:return
    label,foot,following=top[:3]
    size=rows[0]["size"]
    if (label["baseline"]>.108*next_sheet["height"] or
            not re.match(r"^\d+\s+\D",plain(label["text"])) or
            not _LEAF.fullmatch(plain(foot["text"])) or
            not 1.8*size<foot["baseline"]-label["baseline"]<7*size or
            not .8*size<following["baseline"]-foot["baseline"]<3.3*size or
            abs(foot["size"]-size)>.5 or abs(foot["box"][0]-rows[-1]["box"][0])>.65*size or
            abs(following["box"][0]-rows[0]["box"][0])>.65*size or
            not _CITE.search(following["text"])):
        return
    a=key("".join(r["text"]for r in rows));b=key(foot["text"])
    first=flow.ocr(n,a);second=flow.ocr(n+1,b)
    if min(len(first),len(second))<2 or b not in next_sheet["stream"]:return
    return dict(first_page=n,last_page=n+1,ocr_first=first,ocr_tail=second,style="page",
                column=col,rows=rows,tail=[foot],running_head=label,following=following,
                mode="locator_across_running_head")


def _overlap(flow,n,s):
    # Every glyph must be reread in its local context, including both ends.
    if len(s)<60:return
    parts=[dict(start=i,run=s[i:i+14],votes=flow.ocr(n,s[i:i+14]))
           for i in sorted(set(range(0,len(s)-13,5))|{len(s)-14})]
    if not all(p["votes"]for p in parts):return
    return dict(windows=parts,first_tokens=parts[0]["votes"],
                middle_tokens=parts[len(parts)//2]["votes"],last_tokens=parts[-1]["votes"])


def _units(flow,n,rows,src):
    text=plain(" ".join(t["text"]for t in rows))
    raw=key(text)
    if raw not in flow.at(n)["stream"] or not _linegroup(rows):
        return
    proof=dict(page=n,rows=rows,mode="hanging_full_print",ocr=flow.ocr(n,raw),
               ocr_by_line=[flow.ocr(n,key(r["text"]))for r in rows])
    if token:=_PRIVATE.search(text):
        if (len(_PRIVATE.findall(text))!=1 or len(src)!=len(token[1])
                or not re.fullmatch("[A-Z][a-z]{5,54}",src)
                or not plain(rows[-1]["text"]).startswith(token[0])):
            return
        # Require the complete italic lettering, exact positions of repeated glyphs,
        # and all three transcriptions. Never derive letters from an adjacent title.
        has=token[1]
        if any((has[i]==has[j])!=(src[i]==src[j])for i in range(len(src))for j in range(i)):
            return
        text=text[:token.start()]+src+text[token.end():]
        full=flow.ocr(n,key(text))
        if len(full)<3:return
        proof.update(private_use=has,ocr=full,source_run=src)
    elif _MARK.search(text):
        if len(_MARK.findall(text))!=1 or re.search(r"[\ua800-\ua82f]{2}",text):return
        cleaned=_MARK.sub("",text)
        votes=flow.ocr(n,key(cleaned))
        if len(votes)<3:return
        proof.update(in_word=_MARK.search(text)[0],ocr=votes)
        text=cleaned
    elif not proof["ocr"]:
        spans=_overlap(flow,n,raw)
        if not spans:return
        proof.update(spans)
    return text,proof


def _candidate(flow,n,row,fields,base):
    """A printed author/date and a printed locator must bound the same entry."""
    from printed import complete_references as cr
    raw=plain(row["raw"]).replace("*","")
    title=fields.get("title") or row.get("title")
    src=fields.get("source")or row.get("source")
    if (not src or not title or len(key(title))<10 or len(key(src))<3 or not fields.get("pages")
            or _FRAMES.search(raw) or len(_CITE.findall(raw))>1):
        return
    author=cr._AUTHOR_YEAR.fullmatch(raw)
    if not author or author["year"]!=str(row["year"]):return
    numbered=re.match(r"^\d+\.\s+",raw)
    byline=key(author["names"]+author["year"])
    printed=[]
    for col,all_rows in enumerate(flow.at(n)["columns"]):
        for i,t in enumerate(all_rows):
            start=key(t["text"])
            if len(start)<8 or (start[:8]!=key(raw)[:8] and not (
                    numbered and plain(t["text"]).startswith(numbered[0])
                    and re.match(r"\d+\. [가-힣]{2,4}, [가-힣]",raw)
                    and byline[-7:] in start)):continue
            for end in range(i+1,min(i+8,len(all_rows))+1):
                rows=all_rows[i:end]
                last=plain(rows[-1]["text"])
                if len(rows)>1 and not _linegroup(rows):break
                printed_tail=key(last)
                wanted=key(fields["pages"])
                disputed=(base=="italic_source_with_volume" and wanted.endswith("0")
                        and printed_tail.endswith(wanted[:-1]) and len(wanted)>6)
                extra={}
                if not (printed_tail.endswith(wanted)or disputed):
                    if end!=len(all_rows) or base!="italic_source_in_heading":continue
                    extra=_cross(flow,n,col,rows)
                    if not extra or not key(extra["tail"][0]["text"]).endswith(wanted):continue
                reading=_units(flow,n,rows,src)
                if not reading:continue
                text,proof=reading;proof["column"]=col
                if extra:
                    text+=" "+plain(extra["tail"][0]["text"])
                    proof.update(extra)
                m=cr._AUTHOR_YEAR.fullmatch(text)
                if not m or m["year"]!=author["year"] or len(_CITE.findall(text))>1:continue
                signed=key(m["names"]+m["year"])
                names={}
                if signed!=byline:
                    if not numbered or not text.startswith(numbered[0]) or not proof["ocr"]:continue
                    a=m["names"][numbered.end():].strip(" .")
                    name_list=[part.strip()for part in a.split(",")]
                    old=row.get("authors")or[]
                    if (len(old)<2 or len(name_list)!=len(old) or
                            not all(re.fullmatch("[가-힣]{2,4}",v)for v in old+name_list)
                            or key(row.get("authors_raw"))!=key("".join(old))
                            or sum(x!=y for x,y in zip(old,name_list))!=1
                            or len(key(a))!=len(key(row.get("authors_raw")))):
                        continue
                    names=dict(authors_raw=a,authors=name_list)
                body=m["body"].lstrip(" .,")
                if not body:continue
                proof.update(full_text=text,base_rule=base,author_year=m["names"]+m["year"])
                unit=_recover(flow,n,body,base,fields,row,src,title,proof,names,disputed)
                if unit:
                    rule,patch=unit
                    printed.append((rule,patch,proof))
    return printed


def _recover(flow,n,body,base,fields,row,src,title,proof,names,disputed):
    from printed import complete_references as cr
    plain0=cr._imprint(body)
    if plain0:
        line,nums,_=plain0
    elif (m:=_POINT.fullmatch(body)) and base in ("italic_source_in_heading","serial_journal_in_title"):
        line=m[1];nums={"pages":m[2]}
        if (not fields.get("issue") or len(proof["ocr"])<2 or row.get("volume") or row.get("issue")
                or key(line)!=key(title+src)):
            return
        proof["unprinted_numbers"]={k:fields[k]for k in("volume","issue") if fields.get(k)}
    else:return
    if ("unprinted_numbers"not in proof and
            any(key(nums.get(k))!=key(fields.get(k)or row.get(k))for k in ("volume","issue"))):
        return
    pages=nums.get("pages")
    if not pages:return
    if key(pages)!=key(fields["pages"]):
        if (not disputed or not row.get("pages") or key(row["pages"])!=key(fields["pages"])
                or key(pages)+"0"!=key(fields["pages"])
                or key(line)!=key(title+src) or len(proof["ocr"])<2):
            return
        proof["contradictory_pages"]=nums.pop("pages")
    if any(row.get(k) and key(v)!=key(row[k])for k,v in nums.items()):return
    cut=cr._boundary(line)
    if not cut:return
    heading,publication,sep=cut
    if (not cr.title_ok(heading) or len(key(heading))<10 or not cr._journal(publication)
            or key(line)!=key(heading+publication) or len(key(publication))<3
            or re.search(r"(?i)https?:|[{}]",line)):
        return
    old_title,old_source=key(title),key(src);new_title,new_source=key(heading),key(publication)
    same_title=old_title==new_title;same_source=old_source==new_source
    if not same_title and not same_source:
        if (base!="italic_source_with_volume" or len(new_title)<45
            or not proof["ocr"] or not new_title.startswith(old_title[:9])
            or not new_title.endswith(old_title[-9:]) or not new_source.startswith(old_source[:9])
            or not new_source.endswith(old_source[-8:])):return
    if min(len(old_source),len(new_source))<4 and not same_source:return
    if not same_source and not (
            old_source[:6]==new_source[:6] or old_source[-6:]==new_source[-6:]):return
    if not same_title and not (
            old_title[:7]==new_title[:7] or old_title[-7:]==new_title[-7:]):return
    # Preserve the document's own wrapping conventions, accents and special forms.
    if same_title:heading=title
    if same_source:publication=src
    if not same_title:
        # A line break is not an inter-word space. Require positive word-boundary
        # evidence from the stored transcription as well as the same printed letters.
        for old,new in zip(proof["rows"],proof["rows"][1:]):
            left=re.search(r"([가-힣]{1,})$",plain(old["text"]))
            right=re.match(r"([가-힣]{1,})",plain(new["text"]))
            if left and right and left[1]+right[1] in title:
                heading=heading.replace(left[1]+" "+right[1],left[1]+right[1])
            left=re.search(r"([a-z]{2,})\xad$",old["text"])
            right=re.match(r"([a-z]{2,})",new["text"])
            if left and right and left[1]+right[1] in title:
                heading=heading.replace(left[1]+" "+right[1],left[1]+right[1])
        for split in re.finditer(r"\b([a-z]{3,})- ([a-z]{2,})\b",heading):
            word=split[1]+split[2]
            if word in title and len(flow.ocr(n,key(word)))>=2:
                heading=heading.replace(split[0],word)
        if key(heading)!=new_title:return
    patch=dict(nums,source=publication,**names)
    if not same_title or "title"in fields:patch["title"]=heading
    if key(row.get("container_title"))==old_source:patch["container_title"]=publication
    proof.update(printed_title=heading,printed_source=publication,boundary=sep,
                 original_parse=dict(title=title,source=src))
    if "first_page"in proof:
        if not same_title or not same_source or names:return
        return 3,patch
    if "unprinted_numbers"in proof:return 4,patch
    if "contradictory_pages"in proof:return 5,patch
    if "private_use"in proof:
        if same_title and same_source:return 12,patch
        return
    if "in_word"in proof:
        if same_title and same_source:return 13,patch
        return
    if names:
        if not same_source and not same_title:return
        if not proof["ocr"]or not nums.get("issue"):return
        return 14,patch
    if base=="serial_decorated_source" and sep=="quoted":
        if not same_source and same_title and proof["ocr"]:return 6,patch
        if same_source and not same_title and len(proof["ocr"])>=2 and re.search("[가-힣]",heading):
            return 7,patch
    if base in ("italic_source_with_volume","italic_source_in_heading"):
        if not same_source and "windows"in proof:return
        if not same_title and "windows"in proof and re.search(r"- [a-z]",src):return
        if not same_title and "windows"in proof:return 15,patch
        return 9,patch
    if base=="serial_journal_in_title" and sep=="sentence":
        if same_source and not same_title:
            if "windows"in proof:return 16,patch
            return 8,patch
        if same_title and not same_source:
            if "<sub>"in row["raw"] and len(proof["ocr"])>=2 and len(new_source)>len(old_source):
                return 11,patch
            if proof["ocr"]:return 10,patch
    return -1,patch


def recover(flow,rows,i,base,fields):
    row=rows[i];n=row["page"]
    if base not in _ALLOWED or not n or not row.get("year") or not row.get("authors_raw"):return
    parts=_candidate(flow,n,row,fields,base)
    if not parts or len(parts)>2:return
    ix,patch,proof=parts[0]
    if not patch:return
    copies=[x for x,v in enumerate(rows) if v.get("page")==n and x!=i and v.get("year")==row.get("year")
            and ((v.get("pages") and key(v.get("pages"))==key(row.get("pages")))
                 or key(v.get("raw"))==key(row["raw"]))]
    if len(parts)==2:
        if any(ix!=other or patch!=p or key(proof["full_text"])!=key(q["full_text"])
               or len(q["ocr"])<2 or proof["column"]!=q["column"]for other,p,q in parts):
            return
        proof["same_text_elsewhere"]=[parts[1][2]["rows"]]
        if base=="serial_decorated_source" and not copies and ix==-1:
            ix=0
        elif (base=="serial_article_locator" and not copies and ix==-1 and
              str(patch.get('source')).startswith(str(row.get('source'))+" ") and
              len(str(patch.get("pages")))>=5):
            ix=1
        elif (base=="serial_journal_in_title" and ix==-1 and len(copies)==1
              and key(rows[copies[0]]["raw"])==key(row["raw"]) and
              key(proof["full_text"])==key(row["raw"])):
            ix=2
            proof["repeated_on_paper"]=True
            if copies[0]<i:
                proof["rows"],proof["same_text_elsewhere"][0]=proof["same_text_elsewhere"][0],proof["rows"]
        else:return
    elif copies or ix<0:return
    return NAMES[ix],patch,proof
