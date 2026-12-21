"""Close incomplete occupation suffixes before grouping signed organizations."""
import re

from printed.print_choice import Offer, key, ordered

VERSION="complete_appointment_rows_v1"
RULES=("shared_institution_job_stub","industry_academic_post","two_posts_in_signed_footnote",
       "employment_and_degree_line","disjoint_credit_grid")

_RESEARCH=r"(?:[A-Z]{1,4})?연구"
_ROLE=re.compile(r"(?:산학협력중점\s*교수|박사후연구원|"+_RESEARCH+r"교수|재학생|연구\s*보조원|부교수|조교수|석사과정|박사과정|교수|경위)")
_INSTITUTION=re.compile(r"[가-힣· ]+(?:대학교|대학|대학원|학과|연구소|경찰서|학부|센터|캠퍼스|학원)")
_LABEL=re.compile(r"(\*+) (주저자|교신저자): ([가-힣]{2,5}),? (.+?)\s*\|\s*[\w.%-]+@[\w.-]+\.[A-Za-z]+")
_CLOSE=re.compile(r"(\*+) (.+?),\s*[\w.+-]+@[\w.-]+\.[A-Za-z]+")


def _post(value):
    # A role is only separated after a full institution with a closed right edge.
    for m in _ROLE.finditer(value):
        first=value[:m.start()].rstrip()
        if m.end()==len(value) and _INSTITUTION.fullmatch(first) and m.start()>len(first):
            return first,m[0]


def _band(people,rows):
    names=[p.get("name")or ""for p in people]
    marks=["".join(p.get("markers")or[])for p in people]
    if not all(re.fullmatch("[가-힣]{2,5}",n)and re.fullmatch(r"\*{1,5}",m)for n,m in zip(names,marks)):
        return
    if len(set(names))!=len(names)or len(set(marks))!=len(marks):
        return
    expected=[v+m for v,m in zip(names,marks)]
    choices=[]
    for i,r in enumerate(rows[:18]):
        if re.split(r"\s*[·⋅∙,]\s*",r.text)==expected:
            choices.append(rows[i:i+1])
        elif (len(people)>1 and [v.text for v in rows[i:i+len(people)]]==expected
              and all(abs(x.size-r.size)<.25 for x in rows[i:i+len(people)])):
            choices.append(rows[i:i+len(people)])
    if len(choices)==1:
        return choices[0],names,marks


def _on_notes(people,old,art,rows,band,names,marks):
    if not len(people)==len(old)==2 or not any(s.endswith(" 산학협력중점") for s in old):
        return
    notes=[(r,m)for r in rows if (m:=_LABEL.fullmatch(r.text))]
    if (len(notes)!=len(people) or [m[1]for r,m in notes]!=marks or [m[3]for r,m in notes]!=names or
            rows.index(notes[1][0])!=rows.index(notes[0][0])+1 or notes[0][0].baseline<.55*art.pdf[0].rect.height):
        return
    links=[]
    for (row,m),s in zip(notes,old):
        if (key(m[4]) not in {key(s),key(s)+"교수"} or len(art.occurrence(1,row.text))<2
                or not (split:=_post(m[4]))):
            return
        links.append(dict(person=m[3],unit=split[0],job=split[1],role=m[2]))
    if len({v['unit']for v in links})!=1:
        return
    yield Offer(RULES[0],dict(affiliations=[links[0]["unit"]]),[(1,band+[r for r,m in notes])],
                [(1,m[4])for r,m in notes]+[(1,p)for p in names],
                "单位末尾残留职务的前半段，两条独立姓名脚注明确给出同一学校和不同职务",
                dict(positions=links))


def _inline(people,old,art,rows,band,names,marks):
    if not len(people)==len(old)==1 or not old[0].endswith(" 산학협력중점"):
        return
    i=rows.index(band[0])
    if i+5>=len(rows)or not i or rows[i-1].size<band[0].size*1.3:
        return
    r=rows[i+1]
    if (r.size>band[0].size or r.baseline-band[0].baseline>2.5*band[0].size
            or key(r.text)!=key(old[0])+"교수" or not (split:=_post(r.text))):
        return
    roman=people[0].get("roman")
    hits=[j for j in range(i+2,min(i+11,len(rows))) if roman and key(rows[j-1].text)==key(roman)
          and re.match(r"Professor of .{2,80}, .{2,65}(?:University|College)$",rows[j].text)
          and abs(rows[j].size-r.size)<.4]
    if len(hits)!=1 or min(len(art.occurrence(1,v)) for v in (r.text,rows[hits[0]].text))<2:
        return
    j=hits[0]
    yield Offer(RULES[1],dict(affiliations=[split[0]]),[(1,band+[r]+rows[j-1:j+1])],
                [(1,r.text),(1,rows[j].text),(1,names[0]),(1,roman)],
                "单人双语署名分别明确校园与教授职务，原机构末尾误留部分职务",
                dict(unit=split[0],job=split[1],parallel=rows[j].text))


def _signed_foot(people,old,art,rows,band,names,marks):
    if (len(people)!=2 or len(old)!=3 or not any(re.search(_RESEARCH+"$",s)for s in old)):
        return
    groups=[]
    for i,r in enumerate(rows[:-1]):
        if not re.match(r"^\*{1,5} ",r.text) or r.baseline<.52*art.pdf[0].rect.height:
            continue
        lines=[r]
        if "@" not in r.text:
            extra=rows[i+1]
            if (not re.match(r"^보조원,",extra.text) or extra.baseline-r.baseline>2.1*r.size or
                    extra.font!=r.font or abs(extra.size-r.size)>.3 or
                    not 0<extra.box[0]-r.box[0]<3*r.size):
                continue
            lines.append(extra)
        m=_CLOSE.fullmatch(" ".join(t.text for t in lines))
        if m and m[1]in marks:
            groups.append((i,m,lines))
    if (len(groups)!=2 or [v[1][1]for v in groups]!=marks or
            groups[0][0]+len(groups[0][2])!=groups[1][0] or sum(len(t)for i,m,t in groups)!=3):
        return
    records=[];anchors=[]
    for k,(i,m,lines)in enumerate(groups):
        for raw in m[2].split(", "):
            assignment=_post(raw)
            if not assignment or len(art.occurrence(1,raw))<2:
                return
            records.append(dict(person=names[k],mark=m[1],unit=assignment[0],job=assignment[1]))
            anchors.append(raw)
    if (len(records)!=3 or records[0]['unit']!=records[-1]['unit']
            or records[0]['unit']==records[1]['unit']
            or key(anchors[0])!=key(old[0])+"교수" or key(anchors[1])!=key(old[1])
            or key(anchors[1]+anchors[2])!=key(old[2])):
        return
    yield Offer(RULES[2],dict(affiliations=ordered(rec["unit"]for rec in records)),
                [(1,band+[r for i,m,region in groups for r in region])],
                [(1,t)for t in names+anchors],
                "重复任职脚注夹有断行职务和错连单位，按两个星号序列恢复三段职务与其独立单位",
                dict(positions=records,anchor_lines=anchors))


def _studies(people,old,art,rows,band,names,marks):
    if len(people)!=2 or len(old)!=3 or len(band)!=1 or ", "not in old[0]:
        return
    i=rows.index(band[0])+1
    if i+2>=len(rows) or key(rows[i+2].text) not in {"abstract","요약","국문초록","초록"}:
        return
    first,second=rows[i:i+2]
    if (first.size>band[0].size or abs(second.size-first.size)>.25
            or second.baseline-first.baseline>2.4*first.size
            or not first.text.startswith(marks[0]+" ") or not second.text.startswith(marks[1]+" ")
            or not second.text.endswith("(교신저자)") or
            min(len(art.occurrence(1,t.text)) for t in (first,second))<2):
        return
    main=first.text.removeprefix(marks[0]+" ").split(", ")
    last=second.text.removeprefix(marks[1]+" ")
    if len(main)!=2 or key(" ".join(main))not in {key(old[0])+s for s in ("석사과정","박사과정")}:
        return
    segments=main+[last.removesuffix("(교신저자)")]
    parts=[_post(s) for s in segments]
    if (not all(parts) or key(parts[-1][0])!=key(old[1]) or key(last)!=key(old[-1])
            or len(set(key(p[0])for p in parts))!=3):
        return
    yield Offer(RULES[3],dict(affiliations=[p[0]for p in parts]),[(1,band+[first,second])],
                [(1,t)for t in names+segments],
                "作者行和摘要之间有独立的任职及就读单位，职务后逗号分隔，另一署名的通讯标签重复入列",
                dict(positions=[dict(person=who,unit=x,job=y)for who,(x,y) in zip(
                    [names[0],names[0],names[1]],parts)],corresponding=names[1]))



def _matrix(people,old,art,rows):
    n=len(people)
    if not 3<=n<=7 or not any("지원" in v for v in old):
        return
    names=[v.get("name","") for v in people]
    if not all(re.fullmatch("[가-힣]{2,5}",t)for t in names):
        return
    for i,r in enumerate(rows[:27]):
        if (i<1 or i+4*n>=len(rows)or key(r.text)!=names[0] or rows[i-1].size<1.18*r.size):
            continue
        bands=[rows[i+j*n:i+(j+1)*n]for j in range(4)]
        if (any(max(t.baseline for t in group)-min(t.baseline for t in group)>.22*r.size
                or max(t.size for t in group)-min(t.size for t in group)>.2*r.size for group in bands)
                or not all(.75*r.size<y[0].baseline-x[0].baseline<2.4*r.size
                           for x,y in zip(bands,bands[1:]))
                or any(y.center-x.center<5*r.size for x,y in zip(bands[0],bands[0][1:]))):
            continue
        if ([key(v.text) for v in bands[0]]!=names
                or not all(re.fullmatch(r"[가-힣]{2,18}(?:대학교|대학병원|대학교병원)",v.text)for v in bands[1])
                or not all(re.fullmatch(r"[가-힣·]{1,20}(?:학과|학부|연구소|의학과)",v.text)for v in bands[2])
                or not all(re.fullmatch(
                    r"(?:(?:부|조)?교수|(?:석사|박사)과정|(?:임상심리전문가 )?수련생)",v.text)for v in bands[3])):
            continue
        if any(abs(a.center-b.center)>1.7*r.size or b.size>=a.size for j,a in enumerate(bands[0])
               for b in [group[j] for group in bands[1:]]):
            continue
        raw=[t for group in bands[1:]for t in group]
        if not all(len(art.occurrence(1,v.text))>=2 for v in raw):
            continue
        flat=key("".join(t.text for t in raw))
        foot=[s for s in rows[i+4*n:]if s.text.startswith("*") and "지원"in s.text and
              s.baseline>.6*art.pdf[0].rect.height]
        if len(foot)!=1 or not all(key(p)in flat or key(p)in key(foot[0].text)for p in old):
            continue
        if key(''.join(v.text for v in bands[1]))not in [key(x)for x in old]:
            continue
        assignments=[dict(name=name,unit=u.text+" "+v.text,post=w.text)for name,u,v,w in zip(names,*bands[1:])]
        yield Offer(RULES[4],dict(affiliations=ordered(t["unit"]for t in assignments)),
                    [(1,bands[0]+raw+foot)],[(1,v.text)for v in bands[0]+raw],
                    "多栏署名压成横向字符串并混入资助脚注，对齐姓名、学校、院系和职务四行，按列还原",
                    dict(positions=assignments,separate_note=foot[0].text))
        return


def proposals(meta,art):
    old=meta.get("affiliations")
    people=meta.get("authors")
    if (not art.count or not people or not old or meta.get("abstain") or
            not all(isinstance(x,str)and key(x)for x in old) or any(p.get("affiliation") for p in people)):
        return
    rows=art.lines(1)
    yield from _matrix(people,old,art,rows)
    if len(people)>2:
        return
    detail=_band(people,rows)
    if detail:
        for method in (_on_notes,_inline,_signed_foot,_studies):
            yield from method(people,old,art,rows,*detail)

