"""Rebuild byline fragments bounded by title and abstract or parallel credits."""
from copy import deepcopy
import re

from printed.print_choice import Offer, field_text, key, letters, normalize, ordered
from layoutx.printed_byline_flow import _personal


VERSION = "complete_names_v1"
RULES = (
    "closing_credit_pairs", "closing_wrapped_name", "profile_aliases",
    "spaced_byline_stack", "byline_unit_columns", "marked_compound_names",
    "paired_appointments", "numbered_family_names", "translated_credit",
    "dual_abstract_rosters", "parallel_byline_after_title", "labelled_author_cards",
    "credit_after_cover", "marked_byline_over_imprint", "numbered_comma_stack",
)
_HEADER = {"국문요약","국문초록","요약","초록","한글요약","논문요약","abstract"}
_ORG = re.compile(r"대학|학교|연구원|연구소|의원|병원|검찰청|법원|연구센터|기관|학과|학부|센터|교육청")
_LATIN_ORG = re.compile(r"(?i)\b(?:school|college|university|hospital|institute|clinic|center|laboratory)\b")
_NATIVE = re.compile(r"[가-힣]{2,4}")
_FOREIGN = re.compile(r"[A-Z][a-zA-Z-]+,\s*[A-Z][a-zA-Z-]+(?:\s+[A-Z][a-zA-Z-]+)?")
_END_POST = re.compile(r"(?:,\s*|\s+)(?:(?:Assistant |Associate )?Professor|Teacher|교사|석사과정|박사과정|(?:조|부|명예|초빙)?교수)$")


def _is_person(s):
    return _personal(s) and not re.search(r"(?i)\b(?:abstract|keywords|professor|based|using|via|among|towards?)\b",s)


def _person(name, rule, n=1, roman=None, unit=None, mark="", role=None):
    return dict(name=name, page=n, markers=[mark] if mark else [], affiliation=unit, role=role,
                roman=roman, source=VERSION, evidence={"source":rule,"page":n,"printed":name},
                confidence={"level":"low", "source":rule})


def _old(meta):
    return [p.get("name") or "" for p in meta.get("authors") or []]


def _bounded(rows, first, size, limit=5):
    return any(v.size>=1.13*size and len(key(v.text))>=6 for v in rows[max(0,first-limit):first])


def _closing(meta, art):
    people = meta["authors"]
    if not all(_NATIVE.fullmatch(key(p.get("name"))) for p in people):
        return
    # A paired credit consists of a name and a smaller, separate parenthesized unit.
    if len(people)>1 and any(not p.get("roman") for p in people) and people[0].get("roman"):
        candidates = []
        for n in range(art.count, max(1,art.count-3), -1):
            rows = art.lines(n)[:22]
            if not any(key(t.text)=="abstract" for t in rows[:5]):
                continue
            slots = []
            for i,(r,s) in enumerate(zip(rows,rows[1:])):
                if (_is_person(r.text) and re.fullmatch(r"\([A-Za-zÀ-ž., '’&/-]{3,94}\)",s.text)
                        and _LATIN_ORG.search(s.text) and .6*r.size<=s.size<=r.size
                        and .6*r.size<s.baseline-r.baseline<2.3*r.size):
                    slots.append(i)
            if (len(slots)!=len(people) or any(y-x!=2 for x,y in zip(slots,slots[1:]))
                    or not (_bounded(rows,slots[0],rows[slots[0]].size)
                        or (slots[0]>0 and rows[slots[0]-1].size>rows[slots[0]].size
                            and key(field_text(meta,'title_en')).endswith(key(rows[slots[0]-1].text))))):
                continue
            new = deepcopy(people)
            for i,p in zip(slots,new):
                if p.get("roman") and key(p["roman"])!=key(rows[i].text):
                    break
                p["roman"] = p.get("roman") or rows[i].text
            else:
                if len({key(p["roman"]) for p in new})==len(new):
                    candidates.append(Offer(RULES[0], {"authors":new},
                        [(n,rows[slots[0]:slots[-1]+2])],[(n,rows[i].text) for i in slots],
                        "missing_roman_in_parallel_list",dict(count=len(new),preserve_nonempty=True)))
        if len(candidates)==1:
            yield candidates[0]
    if len(people)==1 and people[0].get("roman"):
        old = people[0]["roman"]
        if not _is_person(old) or "," in old or len(old.split())!=2:
            return
        title=key(field_text(meta,"title_en"))
        if not title:
            return
        for n in range(art.count,max(1,art.count-3),-1):
            rows=art.lines(n)[:13]
            if not any(key(t.text)=="abstract" for t in rows[:4]):
                continue
            for i in range(2,len(rows)-1):
                a,b,c=rows[i-1:i+2]
                if (key(b.text)!=key(old) or not re.fullmatch(r"[A-Z][a-z]{1,12}",a.text)
                        or abs(a.size-b.size)>.15 or a.font!=b.font
                        or not .8*a.size<b.baseline-a.baseline<2*a.size
                        or abs(a.box[2]-b.box[2])>a.size
                        or not title.endswith(key(rows[i-2].text)) or title.endswith(key(a.text))
                        or a.size<=c.size or len(c.text)<28):
                    continue
                term = a.text+" "+b.text
                if _is_person(term):
                    new=deepcopy(people)
                    new[0]["roman"]=term
                    yield Offer(RULES[1],{"authors":new},[(n,[rows[i-2],a,b,c])],
                                [(n,term)],"right_aligned_name_wrap",dict(prior_tail=old))
                    return


def _profile(meta,art):
    people=meta["authors"]
    # A single Latin display name and other Hangul authors. Require a complete, matching bio list.
    if (len(people)<2 or not any(_is_person(s) for s in _old(meta))
            or not any(_NATIVE.fullmatch(key(s)) for s in _old(meta))
            or all(p.get("roman") or _is_person(p["name"]) for p in people)):
        return
    n=art.count
    rows=art.lines(n)
    if not any(key(t.text)=="저자소개" for t in rows):
        return
    new=deepcopy(people)
    evidence=[]
    for p in new:
        s=p["name"]
        if _is_person(s):
            hits=[(v,s)for v in rows if key(s)==key(v.text) and v.text.startswith("(")]
        else:
            hits=[]
            for v in rows:
                match=re.fullmatch(r"([가-힣 ]+)\s*\(([A-Za-z.,' -]+)\)(?:\s*[가-힣]+)?",v.text)
                if match and key(match[1])==key(s) and _is_person(match[2]):
                    hits.append((v,match[2]))
        if len(hits)!=1:
            return
        v,t=hits[0]
        evidence.append((v,t))
        if p.get("roman") and key(t)!=key(p["roman"]):
            return
        if not _is_person(s):
            p["roman"]=t
    if len({key(t)for _,t in evidence})!=len(new):
        return
    yield Offer(RULES[2],{"authors":new},[(n,[v for v,_ in evidence])],[(n,t) for _,t in evidence],
                "missing_latin_bio_names",dict(native=_old(meta)))


def _grid_latin(art,count):
    groups=[]
    for n in range(art.count, max(1,art.count-4),-1):
        rows=art.lines(n)[:23]
        for i,r in enumerate(rows):
            if not re.search(r"[a-z]\s*1\)",r.text) or not _bounded(rows,i,r.size):
                continue
            band=[v for v in rows if abs(v.baseline-r.baseline)<.25*r.size and abs(v.size-r.size)<.4]
            text=" ".join(t.text for t in band)
            parts=re.findall(r"([A-Z][A-Za-z.' -]+?)\s*(\d)\)?†?",text)
            if len(parts)!=count or "".join(k for s,k in parts)!="".join(map(str,range(1,count+1))):
                continue
            names=[s.strip()for s,_ in parts]
            if (all(_is_person(s) for s in names) and letters(text)==letters("".join(names))
                    and all(art.occurrence(n,x) for x in names)):
                groups.append((n,band,names))
    if len(groups)==1:
        return groups[0]


def _stack_or_grid(meta,art,rows):
    old=_old(meta)
    for i,r in enumerate(rows[:16]):
        if not re.fullmatch(r"(?:[가-힣]\s+){2}[가-힣][*†]*",r.text) or not _bounded(rows,i,r.size):
            continue
        band=[]
        for s in rows[i:]:
            if not re.fullmatch(r"(?:[가-힣]\s+){2}[가-힣][*†]*",s.text) or abs(r.size-s.size)>.25:
                break
            band.append(s)
        names=[key(t.text)for t in band]
        j=i+len(band)
        if (len(band)<2 or len(set(names))!=len(band) or j>=len(rows) or len(old)>=len(names)
                or not _bounded(rows,i,r.size,2)):
            continue
        if (all(v.text.endswith("*")for v in band) and set(map(key,old)).issubset(names)
                and all(.8*r.size < b.baseline-a.baseline<2*r.size
                        and abs(a.box[2]-b.box[2])<r.size for a,b in zip(band,band[1:]))
                and sum(bool(re.match(r"^\*+\s*(?:주|교신|공동|제1)저자",t.text)) for t in rows[j:])==len(names)):
            rule=RULES[3]; bands=[(1,band)];anchors=[(1,s) for s in names]
            aliases=[None]*len(names)
            tail=art.lines(art.count)[:14]
            for k,t in enumerate(tail[1:],1):
                if (key(tail[k-1].text) and key(field_text(meta,"title_en")).endswith(key(tail[k-1].text))
                        and tail[k-1].size>t.size and re.search(r"&|\band\b",t.text)):
                    values=re.split(r"\s*(?:,|&|\band\b)\s*",t.text)
                    if len(values)==len(names) and all(_is_person(x) and art.occurrence(art.count,x) for x in values):
                        aliases=values;bands.append((art.count,[t]));anchors.extend((art.count,x)for x in aliases)
            new=[_person(s,rule,roman=alias,mark=v.text[len(v.text.rstrip('*')):]) for s,v,alias in zip(names,band,aliases)]
            yield Offer(rule,{"authors":new},bands,anchors,"missing_stacked_names",dict(roles=len(names)))
            return
        m=len(names)
        if (any(abs(t.baseline-r.baseline)>1 for t in band) or len(rows)<j+m
                or not any("†" in t.text for t in band)):
            continue
        units=rows[j:j+m]
        if (not all(_ORG.search(t.text)for t in units)
                or not all(abs(v.center-t.center)<1.3*r.size and .9*r.size<t.baseline-v.baseline<2.7*r.size
                           for v,t in zip(band,units))):
            continue
        if not all(key(s) in names+[key(t.text)for t in units]for s in old):
            continue
        addresses=[t.text for t in units]
        sub=rows[j+m:j+2*m]
        if len(sub)==m and all(re.fullmatch(r"[가-힣]+과",t.text) and abs(t.center-v.center)<1.3*r.size
                               and .75*r.size<t.baseline-v.baseline<2.3*r.size for t,v in zip(sub,units)):
            addresses=[a+" "+t.text for a,t in zip(addresses,sub)]
            units=units+sub
        rule=RULES[4];bands=[(1,band+units)];anchors=[(1,s)for s in names]+[(1,t.text)for t in units]
        aliases=[None]*m
        parallel=_grid_latin(art,m)
        if parallel:
            page,romband,aliases=parallel
            bands.append((page,romband));anchors.extend((page,v)for v in aliases)
        new=[_person(s,rule,roman=a,unit=u,mark="†" if "†" in t.text else "")
             for s,a,u,t in zip(names,aliases,addresses,band)]
        yield Offer(rule,{"authors":new,"affiliations":ordered(addresses)},bands,anchors,
                    "independent_author_columns",dict(columns=m))
        return


def _adjacent(meta,art,rows):
    old=_old(meta)
    if len(old)==1 and re.fullmatch(r"[가-힣]{3}\s*[.·․]\s*[가-힣]{3}",old[0]):
        for i,t in enumerate(rows[:13]):
            m=re.fullmatch(r"(?:\d+\)\s*)?([가-힣]{3})([가-힣]{3})",t.text)
            if (not m or i+3>=len(rows) or not _bounded(rows,i,t.size) or key(rows[i+3].text) not in _HEADER
                    or not re.fullmatch(r"\*+[·․⋅.]",rows[i+1].text) or rows[i+2].text!="**"
                    or abs(t.baseline-rows[i+1].baseline)>.4*t.size):
                continue
            if not all(any(re.match(pattern,v.text) for v in rows) for pattern in
                       (r"^\*\s*(?:주|제1)저자",r"^\*\*\s*교신저자")):
                continue
            rule=RULES[5];names=list(m.groups())
            if sum(a!=b for a,b in zip(key(old[0]),"".join(names)))>1:
                continue
            new=[_person(s,rule,mark="*"*k) for k,s in enumerate(names,1)]
            yield Offer(rule,{"authors":new},[(1,rows[i:i+3])],[(1,s)for s in names],
                        "superscript_separator",dict(markers=2))
    for i,t in enumerate(rows[:19]):
        if key(t.text)!="abstract" or i<3:
            continue
        # Several names in a single group, each followed by an institution and appointment.
        group=[]
        for r in reversed(rows[:i]):
            z=re.fullmatch(r"([A-Z][A-Za-z ',.-]+)\s*\(([^()@]+)\)",r.text)
            if not z or not _is_person(z[1].strip()) or not _LATIN_ORG.search(z[2]):
                break
            group[:0]=[(r,z[1].strip(),_END_POST.sub("",z[2]))]
        if (len(group)>len(old) and set(map(key,old))<={key(s)for _,s,_ in group}
                and _bounded(rows,i-len(group),group[0][0].size)
                and all(abs(t.size-group[0][0].size)<.3 for t,_,_ in group)):
            rule=RULES[6]
            bands=[(1,[r for r,_,_ in group])]
            anchors=[(1,v)for _,s,u in group for v in (s,u)]
            new=[_person(s,rule,roman=s,unit=u)for _,s,u in group]
            if art.count>1:
                nextrows=art.lines(2)[:13]
                positions=[j for j,r in enumerate(nextrows)if key(r.text) in _HEADER]
                if len(positions)==1 and positions[0]>len(group):
                    b=positions[0];a=b-len(group)
                    names=[re.fullmatch(r"\**\s*([가-힣 ]+?)\s*\(([^()]+)\)\**",r.text) for r in nextrows[a:b]]
                    if (all(m and _NATIVE.fullmatch(key(m[1])) and _ORG.search(m[2]) for m in names)
                            and _bounded(nextrows,a,nextrows[a].size)
                            and key(field_text(meta,"title")).endswith(key(nextrows[a-1].text))):
                        new=[_person(key(m[1]),rule,2,s,_END_POST.sub("",m[2]))
                             for m,(_,s,_) in zip(names,group)]
                        bands.append((2,nextrows[a:b]))
                        anchors.extend((2,key(m[1]))for m in names)
            yield Offer(rule,{"authors":new,"affiliations":ordered(p["affiliation"] for p in new)},bands,anchors,
                        "earlier_parallel_appointment",dict(count=len(group)))
        blocks=[]
        for r in reversed(rows[:i]):
            match=re.fullmatch(r"(.+?,\s*[A-Za-z-]+)(\*+)",r.text)
            if not match or not _is_person(match[1]):
                break
            blocks[:0]=[(r,match[1],match[2])]
        if (len(blocks)==len(old)>=2 and [key(s.split(",")[0]) for _,s,_ in blocks]==list(map(key,old))
                and all(len(m)==k for k,(_,_,m)in enumerate(blocks,1)) and _bounded(rows,i-len(blocks),blocks[0][0].size)):
            rule=RULES[14];bands=[(1,[r for r,_,_ in blocks])];anchors=[(1,s)for _,s,_ in blocks]
            new=[_person(s,rule,mark=m) for _,s,m in blocks]
            end=art.lines(art.count)[:16]
            group=[]
            for r in end:
                parsed=re.fullmatch(r"([가-힣 ]{3,20})\(([^()@]+)\)",r.text)
                if parsed and _ORG.search(parsed[2]):
                    group.append((r,parsed[1].strip()))
            if len(group)==len(old) and any(key(r.text)in {"국문요약","국문초록"}for r in end[:4]):
                new=[_person(s,rule,art.count,alias,mark=m) for (_,s),(_,alias,m) in zip(group,blocks)]
                bands.append((art.count,[r for r,_ in group]))
                anchors.extend((art.count,s)for _,s in group)
            yield Offer(rule,{"authors":new},bands,anchors,"family_after_comma",dict(markers=len(blocks)))
    # Left part of a family-name-first line was incorrectly parsed as a counter.
    if len(old)>=2:
        slots=[]
        for i,(r,u) in enumerate(zip(rows[:17],rows[1:18])):
            m=re.fullmatch(r"(\d+)\)\s*([A-Z][A-Za-z-]+,\s*[A-Z][A-Za-z-]+(?:\s+[A-Z][A-Za-z-]+)?)(\*+)",r.text)
            if m and _LATIN_ORG.search(u.text) and 0<u.baseline-r.baseline<2*r.size:
                slots.append((i,int(m[1]),m[2],m[3]))
        if (len(slots)==len(old) and all(j==i+2 for (i,*_),(j,*__) in zip(slots,slots[1:]))
                and all(num==j and key(s.split(",")[1])==key(old[j-1])
                        for j,(_,num,s,m) in enumerate(slots,1))):
            rule=RULES[7]
            new=[_person(s,rule,mark=m) for _,_,s,m in slots]
            yield Offer(rule,{"authors":new},[(1,rows[slots[0][0]:slots[-1][0]+2])],
                        [(1,s)for _,_,s,_ in slots],"number_prefix_lost_family",dict(order="as_printed"))


def _translations(meta,art,rows):
    old=_old(meta)
    for i,t in enumerate(rows[1:16],1):
        if not _bounded(rows,i,t.size):
            continue
        trans=re.fullmatch(r"([가-힣 -]{4,26})(\*+) */ *([가-힣 ]{2,7})(\*+) *(옮김|번역)",t.text)
        alt=None
        if trans and trans[5] in old and i+1<len(rows) and key(rows[i+1].text)in _HEADER:
            main,mark,second,mark2=trans.groups()[:4]
        elif i+1<len(rows) and "머리말" in old:
            v=re.fullmatch(r"([가-힣 ]+)\([一-龥]+\)(\*+)",t.text)
            w=re.fullmatch(r"번역\s*[:：]\s*([가-힣 ]+)(\*+)",rows[i+1].text)
            if not v or not w:
                continue
            main,mark=v.groups();second,mark2=w.groups()
            alt=meta["authors"][0].get("roman")
        else:
            continue
        rule=RULES[8]
        new=[_person(main.strip(),rule,roman=alt,mark=mark),
             _person(key(second),rule,mark=mark2,role="translator")]
        yield Offer(rule,{"authors":new},[(1,rows[i:i+2])],[(1,main),(1,second)],
                    "credit_and_translator",dict(roles=["author","translator"]))


def _indexed(rows,english):
    for i,r in enumerate(rows[:17]):
        if key(r.text)not in _HEADER or i<2:
            continue
        s=rows[i-1]
        if not (_bounded(rows,i-1,s.size) or any(v.size>=s.size and len(key(v.text))>=10
                and re.search(r'\d+\)$',v.text) for v in rows[max(0,i-4):i-1])):
            continue
        parts=re.split(r"\s*[·ㆍ⋅]\s*",s.text)
        found=[re.fullmatch(r"(.+?)\s*(\d+\))(?:\d+\))?",t)for t in parts]
        if not all(found):
            continue
        names=[m[1].strip() if english else key(m[1])for m in found]
        if all(((_FOREIGN.fullmatch(x) or _is_person(x)) if english else _NATIVE.fullmatch(x)) for x in names):
            return s,names,[m[2]for m in found]


def _numbered(meta,art,rows):
    old=_old(meta)
    if not (len(old)==1 and key(old[0]) in {key(r.text)for r in rows[:4]}
            or all(re.search(r"\d+\)$",v)for v in old)):
        return
    if art.count<2:
        return
    for latin in [True,False]:
        front=_indexed(rows,latin)
        if not front:
            continue
        n=art.count;end=art.lines(n)
        back=_indexed(end,not latin)
        if not back or len(front[1])!=len(back[1]):
            continue
        native,roman=(back,front)if latin else(front,back)
        names=native[1];aliases=roman[1]
        if set(map(key,old)) & set(map(key,names+aliases)):
            return
        rule=RULES[9]
        new=[_person(s,rule,n if latin else 1,a,mark=m) for s,a,m in zip(names,aliases,native[2])]
        yield Offer(rule,{"authors":new},[(1,[front[0]]),(n,[back[0]])],
                    [(p,q)for p,u in [(1,front),(n,back)] for q in u[1]],
                    "journal_header_or_note_number_in_name",dict(first_page_latin=latin))


def _parallel(meta,art,rows):
    old=_old(meta)
    title=key(field_text(meta,"title_en"))
    if len(old)>=3 and len(key(old[-1]))>=7 and title.endswith(key(old[-1])) and all(_NATIVE.fullmatch(key(s))for s in old[:-1]):
        for i in range(1,len(rows)-2):
            r=rows[i]
            if (key(rows[i-1].text)!=key(old[-1]) or key(rows[i+2].text)!="abstract"
                    or not _LATIN_ORG.search(rows[i+1].text)or rows[i-1].size<1.15*r.size):
                continue
            aliases=re.split(r",\s+",r.text)
            if len(aliases)==len(old)-1 and all(_is_person(t) for t in aliases):
                new=deepcopy(meta["authors"][:-1])
                if any(p.get("roman") and key(p["roman"])!=key(a)for p,a in zip(new,aliases)):
                    continue
                for p,a in zip(new,aliases):
                    p["roman"]=a
                yield Offer(RULES[10],{"authors":new},[(1,rows[i-1:i+3])],
                            [(1,s)for s in aliases],"title_line_taken_as_name",dict(overlap=old[-1]))
                return
    if not set(map(key,old)) & {"교신저자","제1저자","저자","참여저자"}:
        return
    for i,r in enumerate(rows[:23]):
        if key(r.text)!="abstract" or i<6:
            continue
        group=[]
        for j in range(i-3,-1,-3):
            name=re.sub(r"^\d+\)\s*","",rows[j].text)
            match=re.fullmatch(r"(제1저자|참여저자|교신저자)\s*\|\s*(.+)",rows[j+1].text)
            if (not _FOREIGN.fullmatch(name) or not match or not _ORG.search(match[2])
                    or "@"not in rows[j+2].text):
                break
            group[:0]=[(name,match[1],_END_POST.sub("",match[2]))]
        if len(group)<2 or group[0][1]!="제1저자" or not _bounded(rows,i-len(group)*3,rows[i-3].size):
            return
        rule=RULES[11]
        new=[_person(s,rule,unit=t,role="corresponding" if tag=="교신저자" else None)for s,tag,t in group]
        yield Offer(rule,{"authors":new,"affiliations":ordered(t for _,_,t in group)},
                    [(1,rows[i-len(group)*3:i])],[(1,v)for s,_,t in group for v in (s,t)],
                    "role_label_instead_of_name",dict(cards=len(group)))


def _imprint(meta,art,rows):
    old=_old(meta)
    section={"서평","특별기고","기고","칼럼","권두언","논문"}
    cover=len(rows)<14 and any(key(t.text)in section for t in rows)
    if cover and any(key(a) in section for a in old):
        targets=range(2,min(4,art.count)+1)
    elif len(old)==1 and re.fullmatch(r'[가-힣]{2,7}',key(old[0])):
        targets=[1]
    else:
        return
    for n in targets:
        rr=art.lines(n) if n!=1 else rows
        for i,r in enumerate(rr[:12]):
            m=re.fullmatch(r"([가-힣]{2,4})(\*+)(?:\d+\))?",r.text)
            if not m or not i or not _bounded(rr,i,r.size) or key(m[1])in set(map(key,old)):
                continue
            if r.baseline>art.pdf[n-1].rect.height*.48 or not any(t.text.startswith(m[2]) and _ORG.search(t.text)for t in rr[i+1:]):
                continue
            if n==1:
                if i+1>=len(rr) or key(rr[i+1].text)not in _HEADER|{"차례"}:
                    continue
                if not (key(old[0])in {key(t.text)for t in rr[:3]} or
                        (len(key(old[0]))==len(m[1]) and sum(x!=y for x,y in zip(key(old[0]),m[1]))==1
                         and art.occurrence(n,m[1]) and any(key(row.text).strip('1') in key(field_text(meta,'title'))
                            and len(key(row.text))>=6 for row in rr[max(0,i-4):i]))):
                    continue
            elif not any(key(t.text)in section for t in rr[:4]):
                continue
            if len(old)!=1 and n==1:
                continue
            rule=RULES[12] if n>1 else RULES[13]
            p=_person(m[1],rule,n,meta["authors"][0].get("roman")if len(old)==1 else None,mark=m[2])
            yield Offer(rule,{"authors":[p]},[(n,rr[max(0,i-3):i+1])],[(n,m[1])],
                        "credit_under_formal_title",dict(cover=n>1))
            return


def proposals(meta,art):
    people=meta.get("authors")or[]
    if (not people or meta.get("abstain") or not art.count or any(not p.get("name") for p in people)
            or any(p.get("role") and p.get('name')!='저자' for p in people)):
        return
    rows=art.lines(1)
    for method in (_closing,_profile):
        yield from method(meta,art)
    for method in (_stack_or_grid,_adjacent,_translations,_numbered,_parallel,_imprint):
        yield from method(meta,art,rows)

