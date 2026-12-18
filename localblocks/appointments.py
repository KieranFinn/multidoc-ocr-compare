"""Missing-only address recovery. Keep a position separate from its organization."""

import re
from copy import deepcopy

from .anchors import support
from .paragraphs import bands
from .regions import letters, page_view,UNIT
from .roster import bylines
from .units import BAD, HANGUL, LABEL, TAG, canon, tag, unit

# These are word classes and inflections. No institution or individual lookup.
OFFICE=r"[가-힣A-Za-z· ]{2,38}(?:청|처|부|소|원|법인|과|계|서|지원|실|단|팀|회|법원|채널|조합)"
POST=(r"[가-힣 ]{0,10}(?:연구관|연구사|조사관|검사관|사무관|연구위원|연구원|팀장|계장|과장|"
      r"이사장|사무국장|판사|변호사|기록물관리전문요원)|경위|경장|경정|PD")
EMPLOYMENT = re.compile(r"(?P<office>"+OFFICE+r")\s*,?\s+(?P<job>"+POST+r")$")
JOB_FIRST=re.compile(r"(경위|경장|경정|판사|변호사|전문위원)\s*,?\s*("+OFFICE+r")$")
APPOINTMENT = re.compile(
    r"(?:현재\s*|^(?!.*현재))([가-힣A-Za-z· ]{3,46}?)(?:에서|에)?\s+"
    r"((?:부|명예|전문|책임|선임|연구|조|전임)?(?:교수|강사|연구원|연구위원))"
    r"(?:(?:으?로\s*(?:재직|있다))|이다[.])"
)
BIO = re.compile(r"^([가-힣]{2,5})\s*[(（][^\s()（）]{2,12}[)）]\s*[:：]\s*")
NOTE = re.compile(r"\([^()]*@[^()]*\)|\b[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+")
POSTFIX = re.compile(r"(?:,\s*(?:법학박사|[가-힣]{1,4}저자|목사))+$")


def address(value, name):
    txt = canon(value)
    if BAD.search(txt) and not ("@" in txt or "저자" in txt):
        return
    txt = NOTE.sub("", txt).strip(" ,.")
    label = LABEL.match(txt)
    if label:
        txt = txt[label.end() :].lstrip(" ,:")
    if name and txt.startswith(name):
        txt = re.sub(r"^" + re.escape(name) + r"(?:\s*\([A-Za-z .,-]+\))?\s*,\s*", "", txt)
    txt = POSTFIX.sub("", txt).strip(" ,.")
    txt = re.sub(r"(?<=교수)\([가-힣]{2,10}\)$", "", txt)
    if BAD.search(txt) or re.search(
        r"[。;]|[가-힣]다[.]|[0-9]{4}|[가-힣]+(?:받아|발췌|연구사업)", txt
    ):
        return
    public = EMPLOYMENT.fullmatch(txt)
    if public:
        return public["office"], public["job"]
    before=JOB_FIRST.fullmatch(txt)
    if before:return before[2],before[1]
    result = unit(txt)
    if result and (result[1] or (label and "@" in value)):
        return result


def immediate(doc, who):
    """A closed byline in the opening or a second-language caption on the next page."""
    opening = []
    for number in (1, 2):
        if str(number) not in doc["pages"]:
            continue
        p = page_view(doc, number)
        if p.rotation:
            continue
        for r in p.lines:
            if r.y > 0.65 * p.height or r.bad or len(r.proof) < 2:
                continue
            if (
                letters(TAG.sub("", canon(r.raw))) != letters(who)
                or len(r.key) > len(letters(who)) + 2
            ):
                continue
            opening.append((p, r))
            marker = tag(r.marked)
            y = p.near([r])
            if not y or y.y - r.y > 2.7 * r.pt or y.pt > 1.03 * r.pt or len(y.proof) < 2:
                continue
            lit = canon(y.raw)
            prefix = TAG.match(lit)
            if prefix:
                if not marker or tag(prefix[0]) != marker:
                    continue
                lit = lit[prefix.end() :].strip()
            matched = address(lit, who)
            if (
                matched
                and y.aligned(r)
                and (
                    p.near([y]) is None
                    or p.near([y]).label
                    or p.near([y]).y - y.y > 1.75 * y.pt
                    or "@" in p.near([y]).raw
                )
            ):
                yield "caption", matched, [r, y]
    for p, r in opening:
        marker = tag(r.marked)
        if not marker:
            continue
        for j in (p.number, p.number + 1):
            if j > 2 or str(j) not in doc["pages"]:
                continue
            q = page_view(doc, j)
            for x in q.lines:
                if x.y < 0.60 * q.height or x.pt > r.pt or len(x.proof) < 2:
                    continue
                lit = canon(x.raw)
                prefix = TAG.match(lit)
                if prefix and tag(prefix[0]) == marker and x.margin:
                    matched = address(lit[prefix.end() :].strip(), who)
                elif j == p.number and not prefix and x.margin and x == q.lines[-1]:
                    matched = address(lit, who)
                else:
                    continue
                if matched:
                    yield "credit_note", matched, [r, x]


def profiles(doc, names):
    """The biography must explicitly attribute current employment to its named author.
    An education history or mention of an institution elsewhere is insufficient.
    """
    records = {}
    for n in range(max(3, doc["count"] - 2), doc["count"] + 1):
        if str(n) not in doc["pages"]:
            continue
        p = page_view(doc, n)
        if p.rotation:
            continue
        for i, r in enumerate(p.lines):
            head = BIO.match(canon(r.raw))
            if not head or head[1] not in names:
                continue
            found = []
            for j, t in enumerate(p.lines[i : i + 3]):
                if j and (BIO.match(canon(t.raw)) or t.y - p.lines[i + j - 1].y > 2.1 * r.pt):
                    break
                s = canon(t.raw)
                if not j:
                    s = s[head.end() :]
                for m in APPOINTMENT.finditer(s):
                    if j and not m[0].startswith("현재"):
                        continue
                    org = canon(m[1])
                    if re.search(r"취득|이후|졸업|거쳐|현재|및 |학위|역임|관심|연구분야", org):
                        continue
                    reading = unit(org)
                    if not reading or reading[1] or not t.proof:
                        continue
                    if len(support(p, t, org)) < 2:
                        continue
                    found.append(("profile", (org, m[2]), p.lines[i : i + j + 1]))
            if len(found) == 1:
                if head[1] in records:
                    return
                records[head[1]] = found[0]
    if set(records) == set(names):
        return [records[n] for n in names]

def repeated_credits(doc,names):
    """A repeated opening with the same complete byline and aligned address cells.
    This route allows a bare institutional name without inventing a job title.
    """
    if "2"not in doc["pages"]:return
    first,second=(page_view(doc,i)for i in (1,2))
    if first.rotation or second.rotation:return
    rows1,rows2=bands(first),bands(second)
    def same(b):
        return b.y<b.page.height*0.65 and b.supported and not b.margin and (
            re.sub(r"[\s·ㆍ⋅∙․•,＊*†‡]+","",b.text)=="".join(names))
    repeated=[r for r in rows1 if same(r)]
    positions=[i for i,b in enumerate(rows2)if same(b)]
    if len(repeated)!=1 or len(positions)!=1:return
    j=positions[0]
    by=rows2[j]
    if len(by.rows)!=len(names):return
    if not any(r.y<by.y and len(r.key)>=6 and len(r.proof)>=2 and r.pt>1.15*by.pt and r.head
               for r in second.lines):return
    if not any(r.label and "초록"in r.key and by.y<r.y<by.y+12*by.pt for r in second.lines):return
    result=[]
    for i,(person,name)in enumerate(zip(by.rows,names)):
        if re.sub("[^가-힣]","",person.raw)!=name or len(person.proof)<2:return
        group=[r for r in second.lines if 0.62*by.pt<r.y-person.y<2.4*by.pt and
               (abs(r.x-person.x)<1.4*by.pt or abs(r.mid-person.mid)<1.4*by.pt)
               and r.pt<0.97*person.pt and not r.head and not r.bad and len(r.proof)>=2]
        if len(group)!=1:return
        line=group[0]
        if any(abs(line.x-x.x)<=abs(line.x-person.x) for x in by.rows if x!=person):return
        raw=canon(line.value)
        parsed=address(raw,name)or unit(raw)
        if not parsed and re.fullmatch(r"[가-힣 ]{3,36}(?:학원|연구소|연구원|교육원|감정관실)",raw):
            parsed=(raw,"")
        if not parsed or not re.fullmatch(r"[가-힣a-zA-Z0-9· ]+",raw):return
        result.append(("repeated_credits",parsed,[person,line,*repeated[0].rows]))
    return result


def aligned_run(group,expected,marks):
    pg,_,slots=group
    if [letters(t.name)for t in slots]!=expected or len({t.row.id for t in slots})!=1:return
    first=slots[0].row
    if re.findall(r"\*+",canon(first.raw))!=marks:return
    next_row=pg.near([first])
    if (not next_row or next_row.bad or next_row.head or next_row.label or not next_row.proof
            or next_row.pt>=first.pt or not next_row.aligned(first)
            or not 0.75*first.pt<next_row.y-first.y<2.4*first.pt):return
    notes={}
    for i,r in enumerate(pg.lines):
        if r.y<0.65*pg.height or r.pt>first.pt:continue
        mark=re.match(r"^(\*+)\s*",canon(r.raw))
        if not mark or mark[1]not in marks:continue
        if mark[1]in notes or not r.proof:return
        section=[r]
        for line in pg.lines[i+1:i+4]:
            if ("@"in section[-1].raw or not line.proof or line.y-section[-1].y>2*r.pt
                    or re.match(r"^\s*\*",canon(line.raw))or line.pt>1.05*r.pt):break
            section.append(line)
        notes[mark[1]]=section
    if set(notes)==set(marks):return first,next_row,[notes[t]for t in marks]


def account_foreign(pg,old,captions):
    """Account for each inherited fragment in one of the two printed objects.
    A second reading may explain the origin of a typo in the incumbent.
    The replacement is always taken from the supported native row.
    """
    key=letters(old)
    if len(key)<6:return
    for i,rows in enumerate(captions):
        if key in "".join(r.key for r in rows):return dict(place=i,match="print")
        for r in rows:
            if len(r.proof)>1:continue
            block=next(iter(r.proof.values()))["uid"]
            voices=sorted(ch for ch,t in pg.blocks[block]["votes"]if key in letters(t))
            if len(voices)>=2 and key[:8]in r.key:
                return dict(place=i,match="variant",block=block,channels=voices)

def dual_credit(doc,m,offers):
    """Recover author-to-institution links where an entire English workplace
    line or several job descriptions were treated as one person's address."""
    prior=m.get("affiliations")or[]
    authors=m.get("authors")or[]
    if len(authors)<2 or not prior or not all(isinstance(s,str)for s in prior):return
    if not all(a.get("roman")for a in authors):return
    fields=list(dict.fromkeys(prior+[a["affiliation"]for a in authors if a.get("affiliation")]))
    if not all(isinstance(s,str)and re.fullmatch("[a-z]+",letters(s))for s in fields):return
    marks=[canon("".join(a.get("markers")or[]))for a in authors]
    if len(set(marks))!=len(marks)or not all(re.fullmatch(r"\*+",s) for s in marks):return
    names=[letters(a.get("name"))for a in authors]
    roman=[letters(a["roman"])for a in authors]
    if len(set(names))!=len(names)or len(set(roman))!=len(roman):return
    ko=bylines(doc,offers,m,"ko")
    en=bylines(doc,offers,m,"lat")
    if not ko or not en or en[0].number!=1 or not 1<ko[0].number<=4:return
    native=aligned_run(ko,names,marks)
    other=aligned_run(en,roman,marks)
    if not native or not other:return
    row,below,notes=native
    parallel,caption,footnotes=other
    if len(below.proof)<2 or not UNIT.search(caption.raw):return
    parts=[unit(x)for x in re.split(r"[,·⋅∙•･・‧]",canon(below.value))]
    if len(parts)==1:parts*=len(names)
    if len(parts)!=len(names)or any(not x or x[1]for x in parts):return
    result=[]
    for (org,_),runs in zip(parts,notes):
        s=runs[0]
        if len(s.proof)<2 or not ("@"in s.raw or "저자"in s.key):return
        credit=re.sub(r"^(?:(?:제?\d+|교신|공동|주)저자)?","",s.key)
        if not credit.startswith(letters(org)):return
        result.append(("dual_credit",(org,""),[row,below,*runs]))
    locations={v:account_foreign(en[0],v,[[caption],*footnotes])for v in fields}
    if not all(locations.values()):return
    # A clean list of translated institutional names is already valid.
    fragments=any(v["place"] for v in locations.values())
    combined=any(len(letters(x))>=0.72*len(caption.key)and
                re.search(r"(?i),|\band\b",x) for x in fields)
    crossed=False
    for i,a in enumerate(authors):
        current=letters(a.get("affiliation"))
        if not current:continue
        # A literal previous university attached to the wrong coauthor:
        # each signed English note must identify its own distinct office.
        places=[j for j,note in enumerate(footnotes)if current in "".join(r.key for r in note)]
        if len(places)==1 and places[0]!=i and any(letters(t)==current for t in prior):
            if len(prior)==len(authors) and all(
                    letters(v)in "".join(r.key for r in note) for v,note in zip(prior,footnotes)):
                crossed=True
    if not(fragments or combined or crossed):return
    for i,a in enumerate(authors,1):
        location=a.get("affiliation")
        if location and locations[location]["place"]not in (0,i):return
    return attach(m,result,"printed_",dict(parallel=[r.evidence()for r in [parallel,caption]
                                    +[line for g in footnotes for line in g]],accounted=locations,
                                    crossed=crossed))


def missing(doc, m,offers=()):
    authors = m.get("authors") or []
    if m.get("affiliations"):return dual_credit(doc,m,offers)or{}
    if not authors or any(a.get("affiliation") for a in authors):
        return {}
    names = [a["name"].strip() for a in authors]
    if not all(names) or len(set(names)) != len(names):
        return {}
    rows = []
    if len(names) == 1:
        offers = list(immediate(doc, names[0]))
        if len({letters(o[1][0]) for o in offers}) > 1:
            return {}
        if offers:
            rows = offers[:1]
    if not rows and all(HANGUL.fullmatch(n) for n in names):
        rows = repeated_credits(doc,names) or profiles(doc, names)
    if not rows:
        return {}
    return attach(m,rows,"missing_",{})


def attach(m,rows,prefix,extra):
    parsed = deepcopy(m["authors"])
    orgs = []
    ev = []
    evidence = {}
    for author, (source, (org, job), lines) in zip(parsed, rows):
        if letters(org) == letters(author["name"]):
            return {}
        author["affiliation"] = org
        author.setdefault("evidence", {})["local_unit"] = dict(
            source=source, rows=[x.id for x in lines]
        )
        evidence[author["name"]] = [dict(org=org, post=job)]
        orgs.append(org)
        ev.extend(x.evidence() for x in lines)
    note = dict(page=ev[0]["page"], rows=list({x["id"]:x for x in ev}.values()), links=evidence, boundary=rows[0][0],**extra)
    result = dict(authors=parsed, affiliations=list(dict.fromkeys(orgs)))
    return {
        f: dict(
            before=m.get(f),
            after=v,
            evidence=note,
            reason=prefix + rows[0][0],
            switch="appointment",
        )
        for f, v in result.items() if v!=m.get(f)
    }
