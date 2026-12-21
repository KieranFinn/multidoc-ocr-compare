"""Bound the author and address plates by printed author rows. Pure article-local offers."""
from copy import deepcopy
import re

from printed.complete_orgs import good, _units, _CJK, _INST
from printed.print_choice import Offer, field_text, key, letters, normalize, ordered

VERSION="complete_plates_v1"
RULES=("numbered_native_credits", "unindexed_native_credit", "inline_signed_credit",
       "numeric_department_blocks", "coordinated_departments", "wrapped_english_department",
       "indexed_byline_markers", "unit_grid", "unit_grid_and_staff", "shared_grid",
       "annotated_native_credits")
_KUNIT=re.compile(r"대학교|대학원|고등학교|학교|연구소|클럽|복지관|센터|병원|의학교실|대학|[가-힣]부[가-힣]+실[가-힣]+과$|학과|연구원")
_POST=r"(?:수련임상심리사|학생|박사|석박사통합과정|관장|부교수|조교수|교수|강사|박사과정생|석사과정생|연구원|박사과정|석사과정)"
_STAFF=re.compile(r"(?:전공의|(?:석사|박사)(?:졸업생?|과정생?|수료)|(?:임상심리전문가)?수련생|수련감독자|수퍼바이저|교수/소장|(?:조|부)?교수|과장|임상심리분석관)$")


def _fold(s,prior):
    return next((p for p in prior if key(p)==key(s) and good(p) and not re.search(r"sup>|^\d",p)),s)


def _native(meta,art,rows,prior):
    people=meta.get("authors")or[]
    names=[letters(p.get("name")) for p in people]
    if not names or not all(re.fullmatch("[가-힣]{2,4}",x)for x in names):
        return
    title=key(field_text(meta,"title"))
    for i,r in enumerate(rows[:20]):
        if not _KUNIT.search(r.text) or not i:
            continue
        prev=rows[i-1]
        if letters(prev.text)!="".join(names) or prev.size<r.size-.35:
            continue
        if (r.baseline-prev.baseline>3*prev.size or r.baseline>art.pdf[0].rect.height*.64
                or not any(v.size>=1.06*r.size and len(key(v.text))>4 and key(v.text) in title
                           for v in rows[max(0,i-6):i-1])):
            continue
        s=normalize(r.text).replace("〮","·")
        matches=list(re.finditer(r"(?:^|\s*[,·∙]\s*)(\d)\)?\s*(?=[가-힣])",s))
        if matches:
            if matches[0].start() or [int(m[1]) for m in matches]!=list(range(1,len(matches)+1)):
                continue
            parts=[s[m.end():matches[k+1].start()if k+1<len(matches)else None] for k,m in enumerate(matches)]
        else:
            parts=[s]
        if len(parts)>len(names) or not all(_KUNIT.search(t) and good(t) and len(t)<60 for t in parts):
            continue
        cleaned=[re.sub(r"\s+"+_POST+"$","",s).strip()for s in parts]
        if any(re.search(r"[,;:()@]|(?:이다|합니다|하였|하고|에서|지원|관련)",x)for x in cleaned):
            continue
        if not all(good(s)for s in cleaned):
            continue
        values=ordered(_fold(x,prior)for x in cleaned)
        polluted=lambda p:(re.search(r"sup>|^\s*[0-9¹²³⁴⁵⁶⁷⁸⁹]|[·∙]\s*[0-9¹²³⁴⁵⁶⁷⁸⁹]",p)
                          or len(key(p))>6 and key(p) in title or key(p).isdigit()
                          or re.search(r"[가-힣]+(?:이면|하면|므로|으며|있다),",p))
        if not (any(polluted(p)for p in prior)
                or len(parts)>1 and len(values)>len(prior) and all(any(key(x)in key(y) for y in parts) for x in prior)
                ):
            continue
        if any(_KUNIT.search(x)and good(x)and not polluted(x)and
               not any(key(x)in key(t) for t in parts) for x in prior):
            continue
        if {key(p)for p in prior}=={key(x) for x in values}:
            continue
        keep=[p for p in prior if _INST.search(p) and good(p)]
        idx=0 if matches else 1
        yield Offer(RULES[idx],{"affiliations":ordered(values+keep)},[(1,[prev,r])],[(1,x)for x in values],
                    "numbered_credit_after_byline" if matches else "stray_title_in_address",
                    dict(authors=names,sequence=[m[1] for m in matches]))
        return


def _attached(meta,art,rows,prior):
    people=meta.get("authors") or []
    if not any(x.count("(")>x.count(")") for x in prior):
        return
    groups=[];used=[]
    for r in rows[:16]:
        m=re.fullmatch(r"([가-힣]{2,4})\s*\d*\)?\s*\(([^()]{3,46})\)",normalize(r.text))
        if not m or not _KUNIT.search(m[2]) or not good(m[2]):
            continue
        used.append(r);groups.append(m.groups())
    if not groups or [p.get("name")for p in people]!=[g[0]for g in groups]:
        return
    if any(p.get("affiliation")and key(p["affiliation"])!=key(g[1])for p,g in zip(people,groups)):
        return
    values=ordered(g[1]for g in groups)
    if not all(any(key(s)in key(r.text)for r in used) for s in prior):
        return
    from printed.complete_credits import detailed_positions
    full=detailed_positions(RULES[2],art,rows,prior,people,attached=True)
    if full:
        yield full
        return
    yield Offer(RULES[2],{"affiliations":values},[(1,used)],[(1,v)for v in values],
                "names_and_markers_joined_to_address",dict(positions=groups))


def _complete_en(s):
    return (good(s) and _INST.search(s) and not re.search(r"\d|[:@]|[가-힣]|(?i:\b(?:abstract|purpose|published|editor|professor|author|introduction)\b)",s)
            and not re.search(r"(?:,\s*\w{1,3}\.|(?:\bof|\band|\bSt))$",s))


def _imprint(meta,art,rows,prior):
    people=meta.get("authors")or[]
    if not people or not any(_INST.search(s)for s in prior) or any(re.search("[가-힣]",s)for s in prior):
        return
    names=[letters(p.get("name")) for p in people]
    if not all(re.fullmatch(r"[a-zà-ž]{4,}",x)for x in names):
        return
    for i,r in enumerate(rows[:19]):
        if (not re.match(r"^(?:1\s*)?(?:Department|Dept\.|Division|School)\b",r.text)
                or not 2<=i or r.baseline>.65*art.pdf[0].rect.height):
            continue
        start=next((j for j in range(i-1,max(-1,i-5),-1)
                if letters(re.sub(r"\band\b",""," ".join(v.text for v in rows[j:i]))).removesuffix('a')=="".join(names)
                or letters("".join(v.text for v in rows[j:i]))=="".join(names)),None)
        if start is None or rows[i-1].size<=r.size or r.baseline-rows[i-1].baseline>3*rows[i-1].size:
            continue
        band=[r]
        for u in rows[i+1:i+7]:
            if (abs(u.size-r.size)>.4 or u.baseline-band[-1].baseline>2*r.size
                or re.search(r"(?i)^abstract|\bmail\b|©|received|[가-힣@]",u.text)):
                break
            band.append(u)
        text=" ".join(t.text for t in band)
        if (not re.search(r"\b(?:University|College|Institute|Hospital|Medical (?:Center|School))\b",text)
                or not re.search(r", ",text)):
            continue
        if any(letters(p)not in letters(text) and not re.search(r"\$\s*\^",p)
               and not (p.startswith("Department of ")and p[14:] in text and "Departments of "in text)
               for p in prior):
            continue
        match=re.fullmatch(r"1\s*(Department of [^;]+);\s*(Departments of )2([^;]+? and )3(.+)",text)
        if match:
            values=[match[1],"".join(match.groups()[1:])]
            idx=4
        else:
            ids=list(re.finditer(r"(?:^|[,;]?\s+)([1-9])\s*(?=[A-Z])",text))
            if ids:
                if len(ids)>len(people)or [int(m[1])for m in ids]!=list(range(1,len(ids)+1)):
                    continue
                vals=[text[:ids[0].start()]] if ids[0].start()else []
                vals+=[text[m.end():ids[k+1].start()if k+1<len(ids)else None] for k,m in enumerate(ids)]
                values=ordered(x.strip(" ,;") for x in vals)
                idx=3
            elif re.search(r"\bSt\.\s+[A-Z]",text) and any(x.endswith(" St")for x in prior):
                values=[text]
                idx=5
            else:
                continue
        if not (all(_complete_en(t)and len(t)>=18 for t in values)
                and len(values)<=len(people) and set(map(key,prior))!=set(map(key,values))):
            continue
        if idx==3 and (len(values)<2 or not all(re.search(r"(?i)\b(?:university|institute|hospital|medical center|college)\b",t)for t in values)):
            continue
        # Preserve complete unsplit units. Require a visibly incomplete phrase or a missing label.
        if not (idx in (4,5) or any(not any(letters(x) in letters(s)for x in prior)for s in values)
                or any(p.count(",")==0 and _INST.search(p)for p in prior)):
            continue
        yield Offer(RULES[idx],{"affiliations":values},[(1,rows[start:i]+band)],[(1,x) for x in values],
                    "address_continues_beyond_punctuation",dict(units=values))
        return


def _markers(meta,art,rows,prior):
    people=meta.get("authors")or[]
    if not any(re.search(r"\$\s*\^\{",p.get("name",""))for p in people):
        return
    for i,r in enumerate(rows[:17]):
        if not re.match(r"1\s*Department of",r.text) or i<2:
            continue
        band=rows[i-2:i]
        s=" ".join(t.text for t in band)
        parts=re.findall(r"([A-Z][A-Za-z' .-]*?)\s*([1-9](?:,[1-9])*)",s)
        if len(parts)!=len(people) or letters(s)!=letters("".join(n for n,x in parts)):
            continue
        if any(letters(p["name"])!=letters(n) for p,(n,x)in zip(people,parts)):
            continue
        nums={k for n,x in parts for k in x.split(",")}
        head=" ".join(v.text for v in rows[i:i+3]if abs(v.size-r.size)<.3)
        if not nums or not all(k in head for k in nums):
            continue
        new=[dict(p,name=n.strip(),markers=x.split(",")) for p,(n,x) in zip(people,parts)]
        yield Offer(RULES[6],{"authors":new},[(1,band+[r])],[(1,v["name"]) for v in new],
                    "superscript_formula_in_printed_name",dict(indices=parts))
        return



def _glyphs(art):
    import fitz
    data=art.pdf[0].get_text("rawdict",flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
    return [(s["origin"][1],(s["bbox"][0]+s["bbox"][2])/2,s["c"])
            for block in data["blocks"] for row in block.get("lines",()) if row["dir"][0]>.98
            for span in row["spans"] for s in span["chars"] if s["c"].strip()]


def _row_chars(coords,band):
    y=band[0].baseline
    return sorted((x,c)for b,x,c in coords if abs(b-y)<.24*band[0].size and (c.isalpha()or c in "/․·"))


def _bins(chars,centers,size):
    bins=[""]*len(centers)
    prev=None
    for x,c in chars:
        slot=min(range(len(centers)),key=lambda i:abs(x-centers[i]))
        if (prev is not None and slot>last and x-prev<=size*1.25
                and (_STAFF.search((bins[last]+c).split("/")[-1]) or "/" in bins[last] and
                    not _STAFF.fullmatch(bins[last].split("/")[-1]) and
                    bins[last].split("/")[-1].startswith(("박사","석사")))):
            slot=last
        bins[slot]+=c
        last=slot
        prev=x
    return bins


def _grid_names(art,count):
    n=art.count
    rows=art.lines(n)[:20]
    for i,r in enumerate(rows):
        if not re.search(r"[a-z]\s*1\)",r.text) or not i:
            continue
        entries=re.findall(r"([A-Z][A-Za-z.' -]+?)\s*(\d)\)[†‡]?",r.text)
        names=[s.strip()for s,x in entries]
        if (len(names)!=count or [x for s,x in entries]!=list(map(str,range(1,count+1)))
                or not all(len(letters(s))>4 and len(s)<40 for s in names)
                or len(set(map(letters,names)))!=count or letters(r.text)!=letters("".join(names))):
            continue
        if all(any(v.text.startswith(str(j)+")Department") for v in rows[i+1:])for j in range(1,count+1)):
            return r,names


def _grid(meta,art,rows,prior):
    people=meta.get("authors")or[]
    ghost=bool(people and _STAFF.fullmatch(people[-1].get("name","")))
    names=[key(p["name"])for p in (people[:-1]if ghost else people)]
    if (not 2<=len(names)<=8 or not all(re.fullmatch(r"[가-힣]{2,4}",x)for x in names)
            or not any(_KUNIT.search(p) for p in prior)):
        return
    by=[]
    for r in rows[:36]:
        if not by or abs(by[-1][0].baseline-r.baseline)>.2*r.size:
            by.append([])
        by[-1].append(r)
    for i,group in enumerate(by[:-1]):
        if letters("".join(t.text for t in group))!="".join(names):
            continue
        if not any(v.size>1.18*group[0].size for line in by[max(0,i-4):i]for v in line):
            continue
        units=[]
        prev=group[0]
        for subs in by[i+1:i+7]:
            r=subs[0]
            if (r.baseline-prev.baseline>2.3*group[0].size or r.size>=group[0].size
                    or units and abs(r.size-units[0][0].size)>.55):
                break
            units.append(subs);prev=r
        if not units or not any(_KUNIT.search(t.text)for t in units[0]):
            continue
        # A centred unit may serve adjacent people. Keep only the distinct printed units,
        # without inventing an author-to-unit assignment.
        if len(units)==1 and 1<len(units[0])<len(names):
            vals=[r.text for r in units[0]]
            if (all(_KUNIT.search(x) and good(x) and not _STAFF.search(key(x))for x in vals)
                    and len(prior)==len(vals) and all(any(key(p)in key(x)for x in vals)for p in prior)
                    and any(not any(key(x)==key(p) for p in prior)for x in vals)):
                yield Offer(RULES[9],{"affiliations":vals},[(1,group+units[0])],[(1,t)for t in vals],
                            "lost_prefix_in_shared_institution",dict(shared=True))
            return
        glyphs=_glyphs(art)
        who=_row_chars(glyphs,group)
        if "".join(c for x,c in who)!="".join(names):
            return
        centers=[]
        for s in names:
            centers.append(sum(t[0] for t in who[:len(s)])/len(s));who=who[len(s):]
        if any(y-x<5*group[0].size for x,y in zip(centers,centers[1:])):
            return
        matrix=[]
        for z in units:
            if len(z)==len(names) and all(abs(t.center-x)<2.5*t.size for t,x in zip(z,centers)):
                matrix.append([t.text.replace(" ","")for t in z])
            else:
                matrix.append(_bins(_row_chars(glyphs,z),centers,z[0].size))
        if not all(_KUNIT.search(s)for s in matrix[0]):
            return
        values=[];anchors=[];positions=[]
        for column in zip(*matrix):
            rows_in_column=[t for t in column if t]
            s=rows_in_column[0]
            pieces=s.split("/")
            proof=[]
            for x in pieces:
                if not _KUNIT.search(x):
                    return
                proof.append(x)
            for t in rows_in_column[1:]:
                if _STAFF.fullmatch(t):
                    continue
                for pos,v in enumerate(t.split("/")):
                    v=_STAFF.sub("",v)
                    if not v:
                        continue
                    if pos>=len(pieces) or not re.search(r"과$|부$|실$|대학$|대학원$|대학교$|센터$|연구소$",v):
                        return
                    if not key(pieces[pos]).endswith(key(v)):
                        pieces[pos]+=" "+v
                        proof.append(v)
            if len(rows_in_column)==1:
                pieces=[_STAFF.sub("",v)for v in pieces]
                proof=pieces
            if any(not good(x)or _STAFF.search(x) for x in pieces):
                return
            positions.append(pieces)
            anchors+=proof; values+=pieces
        values=ordered(_fold(s,prior)for s in values)
        if set(map(key,values))==set(map(key,prior)):
            return
        if not ghost and not any(re.search(r"(?i)author|수련생|교수|석사|박사",p)
                                  or any(key(p) in key(t) and key(p)!=key(t) for t in values) for p in prior):
            return
        if any(good(p)and _KUNIT.search(p)and not any(key(p) in key(v) for v in values)
               and key(p) not in key("".join("".join(t) for t in matrix))
               and not _STAFF.search(key(p))for p in prior):
            return
        bands=[(1,group+[r for u in units for r in u])]
        anchors=[(1,t)for t in ordered(anchors)]
        changes={"affiliations":values}
        if ghost:
            tail=_grid_names(art,len(names))
            if not tail or not all(not p.get("roman")for p in people):
                return
            line,aliases=tail
            changes["authors"]=[dict(p,affiliation="/".join(v),roman=a)
                                for p,v,a in zip(people,positions,aliases)]
            bands.append((art.count,[line]))
            anchors.extend((art.count,t)for t in aliases)
            anchors.extend((1,t)for t in names)
        yield Offer(RULES[8 if ghost else 7],changes,bands,anchors,
                    "rows_flattened_across_credit_columns",dict(positions=positions,grid=matrix,
                    centers=[round(c,2)for c in centers],extraneous_role=ghost))
        return


def _annotated(meta,art,rows,prior):
    people=meta.get("authors")or[]
    numbers=[str(k)for k in range(1,len(people)+1)]
    if not (len(people)>=2 and any(re.search(r"\s\d\)[가-힣]",x)for x in prior)
            and all(n in list(map(normalize,p.get("markers",[])))for n,p in zip(numbers,people))):
        return
    for i,r in enumerate(rows[:14]):
        if not re.match(r"^1\)[가-힣]",r.text):
            continue
        band=[r]
        for other in rows[i+1:i+len(people)]:
            if not (re.match(r"^\d\)[가-힣]",other.text)and abs(other.size-r.size)<.4):
                break
            band.append(other)
        bits=re.split(r"(\d)\)"," ".join(t.text for t in band))
        if bits[1::2]!=numbers:
            continue
        values=[re.sub(_POST+"$","",v.strip()).strip()for v in bits[2::2]]
        if not all(good(x)and _KUNIT.search(x)for x in values):
            continue
        yield Offer(RULES[10],{"affiliations":ordered(values)},[(1,band)],[(1,v)for v in values],
                    "numbered_credit_joined_to_previous_note",dict(numbers=numbers))
        return


def proposals(meta,art):
    prior=_units(meta)
    if not prior or not art.count or meta.get("abstain") or not meta.get("authors"):
        return
    rows=art.lines(1)
    for method in (_native,_attached,_imprint,_markers,_grid,_annotated):
        yield from method(meta,art,rows,prior)

