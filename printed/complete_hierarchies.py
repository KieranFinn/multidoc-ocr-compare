"""Read a full institution from the credit band, preserving subunit, parent and site.

A comma in one institutional address is not a list of appointments. Split only at
matching appointment identifiers. Never promote a correspondent's postal address.
"""
import re

from printed.print_choice import Offer, field_text, key, letters, normalize, ordered

VERSION="complete_hierarchies_v1"
RULES=("shared_department_line","linked_parent_organization","hospital_in_credit",
       "numbered_department_lines","current_and_original_institutions","campus_after_unit",
       "appointments_above_summary","parallel_identifiers_with_repeated_post","raised_school_indices")

_DEPT=re.compile(r"(?:Department|Division|School|Graduate School|Faculty) of [A-Za-z][A-Za-z '&.-]+")
_OTHER=re.compile(r"(?i)\b(?:institute|university|medical center|hospital|college|school)\b")
_STOP=re.compile(r"(?i)https?|received|copyright|issn|phone|ORCID|@|\d|[+:;{}]|\b(?:professor|researcher|director|author)\b")
_JOB=re.compile(r"(\d{1,2})\s*((?:Research|Associate|Assistant|Technical|Principal|Senior|Full|Adjunct|Visiting)?\s*(?:Director|Professor|Researcher|Engineer|Lecturer|Student)|(?:Ph\.?D\.?|M\.?S\.?)\s*Student),\s*(.+)")
_CJKJOB=re.compile(r"(?:연구교수|조교수|부교수|교수|석사과정|박사과정|소장|학생|(?:기술|대표|상무)이사|(?:수석|책임|선임|전임)(?:연구원|기술원))$")
_CREDIT=re.compile(r"^[A-Z][a-zA-Z .&'’()\-]+(?:,\s*[A-Z][a-zA-Z .&'’()\-]+)*$")


def _slots(people):
    return ["".join(re.findall(r'\d',normalize("".join(p.get("markers")or [])))) for p in people]


def _adjacent(start, end):
    return .42*end.size <= end.baseline-start.baseline <= 3.9*end.size


def _byline(rows,i,people):
    # At least a complete signed name in the line(s) immediately above the unit,
    # plus a larger heading or a full byline. Multi-line bylines must agree in size.
    if i<2 or not people:return
    line=rows[i-1]
    if line.size<1.06*rows[i].size or not _adjacent(line,rows[i]):return
    first=i-1
    while first>1 and abs(rows[first-1].size-line.size)<.34 and _adjacent(rows[first-1],rows[first]):
        first-=1
    if i-first>4 or not any(r.size>=1.12*line.size for r in rows[max(0,first-6):first]):return
    seq=letters(''.join(t.text for t in rows[first:i]))
    count=sum(any(len(letters(n))>=3 and letters(n)in seq for n in (p.get("name")or"",p.get("roman")or""))for p in people)
    if count and count>=len(people)*.5:return first


def _single(old,people,art,rows):
    if len(old)!=2 or not _DEPT.fullmatch(old[0]) or not _OTHER.search(old[1]):return
    for i,t in enumerate(rows[2:16],2):
        val=normalize(t.text)
        if (not val.startswith(old[0]+", ") or any(q in val for q in (";",":","*")) or _STOP.search(val)
                or not _CREDIT.fullmatch(val) or len(art.occurrence(1,val))<2):continue
        first=_byline(rows,i,people)
        if first is None or i+1>=len(rows):continue
        chunks=[u.strip()for u in val.split(",")]
        if key(old[0])!=key(chunks[0]):continue
        nextline=rows[i+1].text
        if len(chunks)==2:
            term=key(chunks[-1]);former=key(old[1])
            if not term.endswith(former) or not _OTHER.search(chunks[-1]) or len(former)<10:continue
            if not (re.match(r"(?i)E[\s-]?mail",nextline) and '@' in nextline
                    or key(nextline) in ("요약","abstract","초록","국문초록")):continue
            if abs((t.box[0]+t.box[2])-art.pdf[0].rect.width)>t.size*4:continue
            linked=[a["affiliation"]for a in people if a.get("affiliation")]
            if linked and any(key(q)!=key(val)for q in linked):continue
            if term==former:
                rule=RULES[0]
                why="同一居中地址行在逗号处被拆成互不关联的院系与大学，署名和邮件或摘要行限定上下界"
            elif linked and len(linked)==len(people) and chunks[-1].endswith(" "+old[1]):
                rule=RULES[1]
                why="机构的上级名称丢失开头，逐位署名附属单位、印本行和识别通道均可复证"
            else:continue
        elif (len(chunks)>=4 and len(people)==1 and key(chunks[2])==key(old[1]) and
              re.search(r"(?:Hospital|Medical Center)$",chunks[1]) and
              all(re.fullmatch(r"[A-Z][A-Za-z .-]+",x)for x in chunks[3:])and
              re.match(r"(?i)(?:Received[: ]|ABSTRACT)",nextline)and
              any(key(q.text)=="abstract" for q in rows[i+1:i+5])
              and abs(t.box[0]-rows[i-1].box[0])<t.size):
            rule=RULES[2]
            why="同一署名单址保留了科系和医学院，中间医院与末尾所在地被拆掉，截止收稿或摘要标签"
        else:continue
        return Offer(rule,dict(affiliations=[val]),[(1,rows[first:i+2])],[(1,val)],why,
                     dict(previous=old,components=chunks,upper=rows[i-1].text,lower=nextline,
                          attachment=[a.get('affiliation')for a in people]))


def _balanced_rows(group):
    return bool(group and all(abs(r.size-group[0].size)<.4 and
            .64*r.size<r.baseline-p.baseline<1.97*r.size and
            abs((r.box[0]+r.box[2])-(p.box[0]+p.box[2]))<5*r.size for p,r in zip(group,group[1:])))


def _trailing_index(old,people,art,rows):
    if len(old)<3 or not all("," not in x for x in old):return
    slots=_slots(people);indexes=ordered(slots)
    if not all(slots) or len(indexes)<2 or indexes!=[str(i+1)for i in range(len(indexes))]:return
    for j,s in enumerate(rows[:23]):
        if key(s.text) not in ("요약","abstract","초록","국문초록") or j<=len(indexes)+1:continue
        i=j-len(indexes);band=rows[i:j];first=_byline(rows,i,people)
        if first is None or not _balanced_rows(band):continue
        if re.findall(r"\d+","".join(r.text for r in rows[first:i]))!=slots:continue
        units=[];parts=[]
        for number,t in zip(indexes,band):
            v=normalize(t.text)
            if not v.endswith(number):break
            v=v[:-len(number)].strip()
            chunks=v.split(', ')
            if (len(chunks)<2 or not _DEPT.fullmatch(chunks[0]) or not _OTHER.search(chunks[-1])
                    or _STOP.search(v) or not _CREDIT.fullmatch(v) or len(art.occurrence(1,v))<2):break
            units.append(v);parts.extend(chunks)
        if (len(set(units))!=len(band) or set(map(key,parts))!=set(map(key,old)) or
              len({s.rsplit(', ',1)[-1] for s in units})!=1):continue
        return Offer(RULES[3],dict(affiliations=units),[(1,rows[first:j+1])],[(1,x)for x in units],
                     "尾部编号对应两个以上完整院系地址，原值按逗号打散并丢失共享上级的归属",
                     dict(previous=old,numbers=indexes,author_numbers=slots,units=units))


def _medical(old,people,art,rows):
    if len(old)<3 or not all("," not in s for s in old):return
    slots=_slots(people)
    if not any(slots)or all(slots):return
    for j,last in enumerate(rows[:20]):
        m=re.fullmatch(r"\*+\s*Current affiliation:\s*(.+)",normalize(last.text),re.I)
        if not m or j+1>=len(rows) or rows[j+1].baseline-last.baseline<1.65*last.size:continue
        for i in range(max(2,j-5),j):
            first=_byline(rows,i,people)
            if first is None or not _balanced_rows(rows[i:j+1]):continue
            lines=" ".join(normalize(t.text)for t in rows[i:j])
            if not lines.endswith(";"):continue
            seg=re.split(r"\s*;\s*",lines[:-1])
            if len(seg)<2 or len(seg)>len(people):continue
            labels=[];units=[]
            for idx,text in enumerate(seg):
                v=re.fullmatch(r"(\d*)\s*(.+)",text)
                if not v or v[1]!=(str(idx) if idx else ""):break
                labels.append(v[1]);units.append(v[2])
            if len(units)!=len(seg) or set(labels)!=set(slots):continue
            prior_line="".join(t.text for t in rows[first:i])
            if "*"not in prior_line or re.findall(r"\d+",prior_line)!=[q for q in slots if q]:continue
            units.append(m[1])
            if any(not _DEPT.fullmatch(q.split(',')[0])or not _OTHER.search(q.split(',',1)[-1])
                   or _STOP.search(q)or not _CREDIT.fullmatch(q)or len(art.occurrence(1,q))<2 for q in units):continue
            if not all(any(key(v) in key(x)for x in units)for v in old):continue
            return Offer(RULES[4],dict(affiliations=ordered(units)),[(1,rows[first:j+2])],[(1,x)for x in units],
                        "分号和作者序号区分多行院址，基础单位、科室或星号现职被漏收",
                        dict(previous=old,author_numbers=slots,primary=units[:-1],current=units[-1],marker="*"))


def _campus(old,people,art,rows):
    if len(old)!=1 or len(people)!=1 or "University" not in old[0]:return
    for i,t in enumerate(rows[2:16],2):
        m=re.fullmatch(r"(?:(?:Assistant|Associate|Visiting) )?Professor,\s+(.+ University(?: [\w-]+){0,4} Campus)",normalize(t.text))
        if (not m or not m[1].startswith(old[0]+" ") or len(art.occurrence(1,m[1]))<2 or
              abs(t.box[2]-rows[i-1].box[2])>t.size or i+1>=len(rows) or len(rows[i+1].text)<28):continue
        first=_byline(rows,i,people)
        if first is None:continue
        return Offer(RULES[5],dict(affiliations=[m[1]]),[(1,rows[first:i+2])],[(1,m[1])],
                     "同一右对齐署名行的校区后缀脱落，保留大学全名和校区，不含行首职称",
                     dict(previous=old,unit=m[1],credit=rows[i-1].text))


def _appointments(meta,old,people,art,rows):
    # Two parallel signatures with the same ordered marks. Losing a whole line or
    # the parent name is detectable before identifying the unit's language.
    slots=_slots(people)
    if (len(set(slots))<2 or not all(slots) or not 2<=len(people)<=25
            or not (any(re.match(r"^of ",v) for v in old) or
                    (len(old)>=3 and any(x.count("(")!=x.count(")")for x in old)))):return
    sequence=ordered(slots)
    if sequence!=[str(i+1)for i in range(len(set(slots)))]:return
    for i,r in enumerate(rows[:24]):
        if i<5 or not _JOB.fullmatch(normalize(r.text)):continue
        band=[];indices=[];units=[];roles=[]
        for t in rows[i:i+25]:
            match=_JOB.fullmatch(normalize(t.text))
            if not match:break
            u=match[3]
            if (not _CREDIT.fullmatch(u) or _STOP.search(u) or u.count("(")!=u.count(")")
                    or len(art.occurrence(1,u))<2):break
            indices.append(match[1]);units.append(u);roles.append(match[2]);band.append(t)
        if (ordered(indices)!=sequence or indices!=sorted(indices,key=int)or not _balanced_rows(band)
                or i+len(band)>=len(rows) or not key(rows[i+len(band)].text).startswith(("요약","초록","abstract"))
                or rows[i+len(band)].baseline-band[-1].baseline<=1.55*r.size):continue
        j=i-1
        if rows[j].size<r.size*1.12:continue
        while j>1 and abs(rows[j-1].size-rows[j].size)<.25 and _adjacent(rows[j-1],rows[j]):j-=1
        if j<=2 or rows[j-1].size<1.14*rows[j].size:continue
        byline=" ".join(t.text for t in rows[j:i])
        roman=[re.fullmatch(r"([A-Z][A-Za-z .’'-]+)\s*([1-9])\s*\*?",piece.strip())for piece in byline.split(",")]
        if not all(roman)or [a[2]for a in roman]!=slots:continue
        roman=[m[1].strip()for m in roman]
        if any(len(art.occurrence(1,f))<2 for f in roman)or len(set(roman))!=len(people):continue
        if any(p.get("roman")and letters(p["roman"])!=letters(f)for p,f in zip(people,roman)):continue
        tr=next((a for a in range(j-1,max(j-8,1),-1)
                 if letters("".join(t.text for t in rows[a:j]))==letters(field_text(meta,"title_en"))),None)
        if tr is None:continue
        native=next((a for a in range(tr) if
                   letters(rows[a].text)==letters("".join(p['name']for p in people)) and
                   re.findall(r"\d+",rows[a].text)==slots),None)
        if native is None or native+1>=tr:continue
        local=" ".join(normalize(t.text)for t in rows[native+1:tr])
        native_ids=re.findall(r"(\d+)(?=[가-힣])",local)
        if native_ids!=indices:continue
        labels=[];appointments=[]
        for q in re.split(r",\s*(?=\d+[가-힣])",local):
            q=re.sub(r"^\d+\s*","",q).strip()
            job=_CJKJOB.search(q)
            if not job:break
            appointments.append(job[0]);labels.append(q[:job.start()].strip())
        if len(labels)!=len(indices)or any(len(art.occurrence(1,x))<2 for x in labels):continue
        if len(set(labels))!=len(set(units)) or any(
                (a==b)!=(units[k]==units[h]) for k,a in enumerate(labels)for h,b in enumerate(labels)):continue
        joint=letters(" ".join(units)+" "+local)
        if not all(letters(q)in joint for q in old):continue
        if any(re.search("[가-힣]",x)for x in old):
            if (not any(x.startswith("of ")for x in old) or len(indices)==len(sequence)
                    or not all(any(letters(t)in letters(v)for v in units) for t in old if not re.search("[가-힣]",t))):continue
            rule=RULES[7];names=ordered(labels+units)
            why="同一编号有多个任职，原值夹入英文科系后半截，按双语编号行复原两侧全部单位"
        else:
            if not all(any(letters(v)in letters(t)for t in units)for v in old):continue
            if not any(not any(letters(v)in letters(t) for v in old)for t in units):continue
            rule=RULES[6];names=ordered(units)
            why="多行编号任职中存在整行漏收、上级名称被截去或括号缺尾，按双语署名序号和单位次序核实"
        updates=dict(affiliations=names)
        if all(not p.get("roman") for p in people):
            updates["authors"]=[dict(p,roman=t)for p,t in zip(people,roman)]
        return Offer(rule,updates,[(1,rows[native:i+len(band)+1])],[(1,x)for x in (*units,*roman,*labels)],
                     why,dict(previous=old,author_numbers=slots,unit_numbers=indices,native=labels,roman=roman,
                              roles=roles,native_roles=appointments,units=units))


def _raised(old,people,art,rows):
    slots=_slots(people)
    if not all(slots) or len(old)<2 or not all(re.match(r"^[¹²³⁴⁵⁶⁷⁸⁹]",s)for s in old):return
    if any(p.get("affiliation")for p in people):return
    for i,r in enumerate(rows[:15]):
        if (i<2 or i+1>=len(rows) or key(rows[i+1].text)not in ("요약","국문초록","초록","abstract")
                or key(r.text)!=key(" ".join(old)) or not _adjacent(rows[i-1],r)):continue
        group=re.split(r"\s*,\s*",normalize(r.text));pairs=[re.fullmatch(r"(\d)([가-힣A-Z]{3,30})",u)for u in group]
        if (len(pairs)!=len(old) or not all(pairs)
                or [x[1]for x in pairs]!=ordered(slots)
                or any(key(o)!=key(x[0])for o,x in zip(old,pairs))
                or letters(rows[i-1].text)!=letters(" ".join(x["name"]for x in people))
                or re.findall(r"\d",rows[i-1].text)!=slots or len(art.occurrence(1,r.text))<2):continue
        if not all(x[2].endswith(("학교","대학원","연구소","대학"))or re.fullmatch("[A-Z]{3,12}",x[2])for x in pairs):continue
        return Offer(RULES[8],dict(affiliations=[x[2]for x in pairs]),[(1,rows[i-1:i+2])],[(1,r.text)],
                     "院名首字混入上标编号，保留姓名原有编号和全部机构字符",
                     dict(previous=old,numbers=slots,units=[x[2]for x in pairs]))


def proposals(meta,art):
    old=meta.get("affiliations")or[]
    people=meta.get("authors")or[]
    if (not old or not people or meta.get("abstain")or not all(isinstance(x,str)for x in old)
        or not any(re.search("[A-Za-z]{3,}",x)for x in old)):return
    rows=art.lines(1)
    if special:=_appointments(meta,old,people,art,rows):
        yield special
        return
    for reader in (_single,_trailing_index,_medical,_campus,_raised):
        if entry:=reader(old,people,art,rows):
            yield entry
            return

