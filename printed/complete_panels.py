"""Recover unit components from independently labelled credit rows on the first page."""
from copy import deepcopy
import re

from printed.print_choice import Offer, key, letters
from printed.complete_plates import _STAFF, _row_chars, _glyphs, _bins


VERSION="complete_panels_v1"
RULES=("repeated_unit_separate_major","paired_unit_glyph_from_note",
       "shared_medical_parent","shared_hospital_parent","signed_location_and_degree")


def _raised(row):
    return [s.text.strip() for s in row.spans if s.text.strip().isdigit()
            and s.size<.71*row.size and .15*row.size<row.baseline-s.baseline<.68*row.size]


def _medical(meta,art,rows,prior):
    # The first language supplies all text. Both panels must encode exactly the same
    # ordered markers, and the second panel must explicitly share a single school.
    if not 2<=len(prior)<=5:
        return
    head=re.fullmatch(r"([가-힣]{2,13}대학교 의과대학( [가-힣]{2,13}병원)?) ([가-힣]{2,15})",prior[0])
    if not head:
        return
    suffix=r"[가-힣]{2,11}과" if head[2] else r"[가-힣]{1,10}교실"
    departments=[head[3]]+prior[1:]
    if (not all(re.fullmatch(suffix,t) for t in departments) or len(set(departments))!=len(departments)
            or any(re.search("대학|병원|센터",t) for t in departments)):
        return
    indices=list(map(str,range(1,len(prior))))
    joined=prior[0]+"".join(i+t for i,t in zip(indices,prior[1:]))
    native=[(j,t) for j,t in enumerate(rows[:16]) if key(t.text)==key(joined)
            and _raised(t)==indices and t.text.count(",")==len(indices)]
    if len(native)!=1 or not native[0][0]:
        return
    j,v=native[0]
    if letters(rows[j-1].text)!=letters("".join(t["name"]for t in meta.get("authors",[]))):
        return
    signs=[t for t in rows[j+1:j+10] if t.text.startswith("Departments of ")
           and _raised(t)==indices and t.text.count("University")==1
           and t.text.count("Departments of ")==1
           and not re.search(r";|\bDepartment of\b",t.text)
           and re.search(r"University (?:College|School) of Medicine,",t.text)]
    if len(signs)!=1 or not all(len(art.occurrence(1,t.text))>=2 for t in [v,*signs]):
        return
    english=signs[0]
    if bool(head[2])!=bool(re.search(r"\b(?:Hospital|Medical Center),",english.text)):
        return
    if not re.search(r"\band\s+"+indices[-1]+r"[A-Z]",english.text):
        return
    fixed=[head[1]+" "+part for part in departments]
    lookup=dict(zip(prior,fixed))
    people=deepcopy(meta.get("authors") or [])
    if any(t.get("affiliation") and t["affiliation"] not in lookup for t in people):
        return
    change=dict(affiliations=fixed)
    if any(t.get("affiliation") for t in people):
        for t in people:
            if t.get("affiliation"):
                t["affiliation"]=lookup[t["affiliation"]]
        change["authors"]=people
    yield Offer(RULES[3 if head[2] else 2], change, [(1,[rows[j-1],v,english])],
                [(1,v.text),(1,english.text)],"带编号的多个科室共用原刊中的同一上级机构",
                dict(parent=head[1],departments=departments,markers=indices,other=english.text))


def _profile(meta,art,rows,prior):
    people=meta.get("authors")or[]
    if (len(people)!=2 or len(prior) not in (1,2)
            or not all("대학교"in a for a in prior)
            or any(p.get("affiliation") or not re.fullmatch("[가-힣]{2,4}",p.get("name",""))for p in people)):
        return
    names=[t["name"] for t in people]
    # A corresponding author's signed credit repeats the university and department
    # on one line. It must independently agree with both name columns.
    foot=[]
    for t in rows:
        if "교신저자" not in t.text or t.baseline<art.pdf[0].rect.height*.65:
            continue
        m=re.search(re.escape(names[-1])+r"\s*/\s*([가-힣]{2,12}대학교)\s*([가-힣]{1,8}학과)\s*"
                    r"(?:조|부|정)?교수\s*/",t.text)
        if m and len(art.occurrence(1,m[1]+m[2]))>=2:
            foot.append((t,m[1],m[2]))
    if len(foot)!=1:
        return
    note,parent,unit=foot[0]
    bands=[]
    for r in rows[:18]:
        if not bands or abs(bands[-1][0].baseline-r.baseline)>.18*r.size:
            bands.append([])
        bands[-1].append(r)
    for j,group in enumerate(bands):
        if letters("".join(t.text for t in group))!="".join(names):
            continue
        parts=bands[j+1:j+3+int(len(prior)==1)]
        if (len(parts)!=2+int(len(prior)==1)
                or not all(.9*group[0].size<y[0].baseline-x[0].baseline<2.45*group[0].size
                           for x,y in zip([group]+parts,parts))
                or group[0].size<=parts[0][0].size):
            continue
        glyphs=_glyphs(art)
        who=_row_chars(glyphs,group)
        if "".join(c for x,c in who)!="".join(names):
            return
        centers=[]
        for s in names:
            centers.append(sum(v[0]for v in who[:len(s)])/len(s))
            who=who[len(s):]
        if centers[1]-centers[0]<6*group[0].size:
            return
        cells=[_bins(_row_chars(glyphs,g),centers,g[0].size)for g in parts]
        if not all(_STAFF.fullmatch(x)for x in cells[-1]):
            return
        if len(prior)==1:
            if (cells[0]!=[parent]*2 or cells[1]!=[unit]*2 or not prior[0].endswith("대학교")
                    or key(prior[0])==key(parent)):
                return
            value=[parent+" "+unit]
            rule=RULES[0]
        else:
            if cells[0]!=[parent+"대학원"+unit,parent+unit] or not all(
                    key(x).endswith("대학교"+tail+unit) for x,tail in zip(prior,("대학원",""))):
                return
            value=[parent+" 대학원 "+unit,parent+" "+unit]
            rule=RULES[1]
        if value==prior:
            return
        if not all(art.occurrence(1,s) for s in prior):
            return
        yield Offer(rule,dict(affiliations=value),[(1,group+[q for g in parts for q in g]+[note])],
                    [(1,parent),(1,unit),(1,note.text)],
                    "署名列中的大学与学科，独立通讯脚注再次列出同一单位",
                    dict(cells=cells,centers=centers,credit=note.text))
        return


def _foreign(meta,art,rows,prior):
    people=meta.get("authors")or[]
    if len(people)!=len(prior) or len(people)!=2 or any(p.get("affiliation")for p in people):
        return
    tags=["".join(v.get("markers")or[])for v in people]
    if tags!=["**","***"] or not re.fullmatch(r"[가-힣]+대학교 [A-Z]{2,5}과정",prior[1]):
        return
    for a,b in zip(rows,rows[1:]):
        if (not a.text.startswith("** ") or not b.text.startswith("*** ")
                or a.baseline<.63*art.pdf[0].rect.height or abs(a.size-b.size)>.3
                or not .8*a.size<b.baseline-a.baseline<2.1*a.size or prior[0] not in a.text):
            continue
        m=re.fullmatch(r"\*\*\* (([가-힣]{2,5}) ([가-힣]{2,18}대학교) ([A-Z]{2,5}과정))",b.text)
        if (not m or not prior[1].endswith(m[4]) or not art.occurrence(1,b.text)
                or len(art.occurrence(1,m[2]+m[3][:2]))<2 or not art.occurrence(1,prior[1])):
            continue
        yield Offer(RULES[4],dict(affiliations=[prior[0],m[1]]),[(1,[a,b])],
                    [(1,a.text),(1,b.text)],"脚注定位符后印有地域限定，校名字形以原页为准",
                    dict(markers=tags,region=m[2],course=m[4]))
        return


def proposals(meta,art):
    if meta.get("abstain") or not art.count:
        return
    prior=meta.get("affiliations")or[]
    if not prior or not all(isinstance(v,str)for v in prior)or not any("대학교" in v for v in prior):
        return
    for method in (_profile,_medical,_foreign):
        yield from method(meta,art,art.lines(1),prior)

