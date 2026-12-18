"""Close the byline and its address rows together, retaining unresolved alternatives."""

import re
import unicodedata
from copy import deepcopy
from dataclasses import dataclass,replace

from layoutx.printed_native_flow import _POST
from layoutx.printed_notes import _PLACE
from layoutx.printed_notes import _ROLES as _NOTEROLES
from layoutx.printed_pairs import _ROLE
from layoutx.printed_rosters import _ORG, _ROLES

from .paragraphs import bands
from .regions import UNREADABLE, flatten, letters, page_view

HANGUL = re.compile(r"^[가-힣]{2,5}$")
TAG = re.compile(r"[*＊†‡]+|[0-9]{1,2}[)）]?")
CONTACT = re.compile(
    r"(?i)(?:\(\s*(?:교신|주|제\s*\d+|공동)\s*저자|[|/]\s*[^|/]*@|[,;]\s*e[-\s]?mail|[,;]\s*[\w.+%-]+@[\w.-]+(?:\s*[.)]?)$)"
)
LABEL = re.compile(r"^(?:(?:교신|주|제\s*\d+|공동)\s*저자)\s*[:：]?\s*")
ROLE_ADDRESS=re.compile(r"^((?:(?:제\s*\d+|주|참여|교신|공동)\s*저자))\s*[|:：ㅣ]\s*(.{3,96})$")
JOB = re.compile(
    r"(?:(?:석|박)사(?:졸업생?|수료|과정생?)?|(?:조|부|정|연구|명예|주임)?교수|(?:책임|수석|선임|전임|전문|일반|부)?(?:연구원|연구위원)|강사|교사|조교|임상심리전문가|학생|수련생)"
)
QUALIFIER=r"(?:연구|객원|겸임|대우|초빙|특임|산학|비전임|계약|전임|수석)"
QUALIFIED_ROLE=QUALIFIER+r"\s*(?:(?:조|부|초빙)?교수|(?:연구)?위원|실장)"
POST_AT_EDGE = re.compile(
    r"(?:\s+|(?<=연구소)|(?<=학과)|(?<=센터)|(?<=대학교)|(?<=전공))"
    r"(?:"+QUALIFIED_ROLE+r"|주임교수|(?:전임|선임|책임|수석|부|전문|일반)(?:연구원|연구위원)|"
    r"조사역|CEO|사무총장|전문위원(?:/[가-힣]+박사)?|(?:석|박)사과정\s*학생)$"
)
BAD = re.compile(
    r"[@|:：$<>]|(논문|연구비|연구과제|지원으로|수행|기금|교신저자|이메일|신청|저자|수정일)"
)


def canon(t):
    return flatten(unicodedata.normalize("NFKC", t)).strip(" .")


def divided(value,office,post):
    role=re.match(QUALIFIER,post)
    return bool(role and re.fullmatch(QUALIFIED_ROLE,post) and
                letters(value)==letters(office+role[0]))


def tag(t):
    m = TAG.findall(canon(t))
    if len(m)==2:
        # A correspondence star and an institution number are independent.
        # Do not make a choice between two institution numbers.
        nums=[s.rstrip(")")for s in m if s.rstrip(")").isdecimal()]
        if len(nums)==1 and any(re.fullmatch(r"\*+",s)for s in m):return nums[0]
    return m[0].rstrip(")") if len(m) == 1 else ""


def unit(t):
    s = canon(t).strip(" .,†‡*")
    if re.fullmatch(r"\([^()]+\)", s):
        s = s[1:-1].strip()
    s = LABEL.sub("", CONTACT.split(s, maxsplit=1)[0]).strip(" .,")
    if (
        not 3 <= len(letters(s)) <= 52
        or not re.search("[가-힣]", s)
        or BAD.search(s)
        or UNREADABLE.search(s)
    ):
        return
    job = min(
        (m for patt in (_ROLES, _ROLE, _POST, _NOTEROLES, POST_AT_EDGE) if (m := patt.search(s))),
        key=lambda m: m.start(),
        default=None,
    )
    name = s[: job.start()].strip(" ,") if job else s
    role = job[0].strip(" ,") if job else ""
    if not (
        _ORG.search(name)
        or _PLACE.search(name)
        or re.match(r"^\((?:사|주|재)\)[가-힣]", name)
        or (role and name.endswith(("연대", "기관", "단체")))
    ):
        return
    if not 3 <= len(name) <= 52 or name.endswith(
        ("은", "을", "는", "에서", "으로", "까지", "과정이", "대학의", "의한")
    ):
        return
    if name.count("(") != name.count(")") or "," in name:
        return
    if re.search(r"/|및\s+|교수|연구위원|학박사|연구원연구원|[가-힣]센터장", name):
        return
    return name, role


@dataclass(frozen=True)
class Reading:
    method: str
    lines: tuple
    links: tuple
    matrix_votes: tuple=()
    indices: tuple=()
    printed_marks: tuple=()

    def key(self):
        return tuple((n, tuple(letters(v[0]) for v in vs)) for n, vs in self.links)


def floating(prev,x):
    """A superscript may be drawn by a separate text object."""
    return (
        prev.key.isdecimal()
        and prev.pt < 0.82 * x.pt
        and 0 < x.y - prev.y < 0.80 * x.pt
        and abs(prev.rows[0].x - x.rows[-1].end) < x.pt
        and len(prev.rows) == 1
    )


def byline(seq, names):
    """Find a complete contiguous byline. A detached superscript can be its own PDF row."""
    pattern = r"[\s,.·ㆍ⋅∙․•･・/|*†‡\d)(\-]*"
    test = re.compile("^" + "".join(re.escape(n) + "(" + pattern + ")" for n in names) + "$")
    for start, b in enumerate(seq):
        if b.y > 0.67 * b.page.height:
            break
        if b.margin or names[0] not in letters(b.text):
            continue
        group = []
        for i, x in enumerate(seq[start : start + len(names)], start):
            if x.margin or (group and x.y - group[-1].y > 2.6 * b.pt):
                break
            group.append(x)
            joined = canon("".join(t.text for t in group)).replace(" ", "")
            m = test.fullmatch(joined)
            if not m:
                continue
            tags=list(m.groups())
            marks = [tag(v) for v in tags]
            if not marks[-1] and start and len(group) == 1:
                prev = seq[start - 1]
                if floating(prev,x):
                    tags[-1]=prev.text
                    marks[-1]=tag(prev.text)
                    group.insert(0, prev)
            printed=tuple(tuple(x.rstrip(")")for x in TAG.findall(canon(s)))for s in tags)
            yield tuple(group), marks, i + 1,printed
            break


def index_cells(s,marks,parse):
    lookup={}
    for piece in re.split(r"\s*[,;·ㆍ⋅∙•･・]\s*(?=\d)",s):
        m=re.fullmatch(r"(\d{1,2})[)]?\s*(\D.*)",piece)
        if not m or m[1] in lookup:return
        entry=parse(m[2])
        if not entry:return
        lookup[m[1]]=entry
    if set(lookup)==set(marks):return [lookup[m]for m in marks]


def numbered(prefix, marks, seq, names):
    if not seq or not all(m.isdecimal() for m in marks):
        return
    if len(set(marks))<2 and not canon(seq[0].text).startswith(marks[0]+")"):return
    seq = seq[:2]
    rows = []
    for x in seq:
        if not x.supported or x.y - (rows or prefix)[-1].y > 2.7 * x.pt:
            return
        rows.append(x)
        s = canon(" ".join(b.text for b in rows))
        if not s or s.endswith(","):
            continue
        cells=index_cells(s,marks,unit)
        if cells:
            return Reading(
                "indexed",
                prefix + tuple(rows),
                tuple((n, (cell,)) for n, cell in zip(names, cells)),
                indices=tuple(marks),
            )
        return


def grid(prefix,seq,names):
    return rectangular(prefix,seq,names) or columns(prefix,seq,names)

def columns(prefix,seq,names):
    """Read separate name/address columns until every column reaches its own job.
    Rows can have different lengths. A missing cell is allowed only AFTER
    that column is closed, never by shifting remaining people to its left.
    """
    if len(prefix)!=1 or len(names)<2 or len(seq)<2:return
    opening=prefix[0]
    if not opening.supported:return
    compact_row=len(opening.rows)==1
    if compact_row:
        labels=re.split(r"\s{4,}",opening.rows[0].raw)
        if [letters(x)for x in labels]!=names:return
    elif [r.key for r in opening.rows]!=names:return
    cells=[[]for _ in names]
    posts={}
    seen=[opening]
    for band in seq[:4]:
        previous=seen[-1]
        if (not compact_row and (not band.supported or any(len(x.proof)<2 for x in band.rows))or
            not 0.68*previous.pt<band.y-previous.y<2.7*previous.pt or band.pt>=1.04*opening.pt):return
        active=[i for i in range(len(names))if i not in posts]
        if compact_row:
            if len(band.rows)!=1 or len(active)!=len(names):return
            values=re.split(r"\s{4,}",band.rows[0].raw)
            if len(values)!=len(names):return
        else:
            if len(active)!=len(band.rows):return
            values=[x.value for x in band.rows]
            for i,row in zip(active,band.rows):
                x=opening.rows[i].mid
                gap=abs(row.mid-x)
                if gap>1.9*row.pt or any(abs(anchor.mid-row.mid)<=gap for j,anchor in enumerate(opening.rows)if j!=i):return
                if any(abs(v.mid-x)<=gap for v in band.rows if v!=row):return
        for i,txt in zip(active,values):
            key=letters(txt)
            if JOB.fullmatch(key) or re.fullmatch(
              r"(?:(?:임상|상담)?심리사|팀장|소장|겸임교수|(?:석|박)사과정졸업|(?:연구|전임|초빙)교수)",key):
                if not cells[i]:return
                posts[i]=txt
            else:
                if not 2<=len(key)<=23 or BAD.search(txt):return
                cells[i].append(txt)
        seen.append(band)
        if len(posts)==len(names):break
    if len(posts)!=len(names):return
    links=[]
    for i,name in enumerate(names):
        address=" ".join(cells[i])
        org=unit(address)
        if not org and re.fullmatch("[가-힣 ]{3,22}전문기관",address):org=(address,"")
        if not org or org[1]:return
        links.append((name,((org[0],posts[i]),)))
    votes=[]
    if compact_row:
        # A single PDF row may have been read by column in one OCR member.
        # Both orders must cover every name, address and job exactly once.
        row_key="".join(x.key for x in seen)
        col_key="".join(letters(n+org+post)for n,((org,post),)in links)
        common=set.intersection(*({v["uid"]for v in x.rows[0].proof.values()}for x in seen))
        for uid in sorted(common):
            for ch,value in opening.page.blocks[uid]["votes"]:
                key=letters(value)
                for order,expected in (("rows",row_key),("columns",col_key)):
                    if key.count(expected)==1:votes.append((ch,uid,order))
        if len({x[0]for x in votes})<2:return
    return Reading("columns",tuple(seen),tuple(links),tuple(votes))

def rectangular(prefix, seq, names):
    """Prove column order independently from the byline and the job row.
    A department row may sit in between. Only a centred, single organization
    can span columns. All other cells need a unique, reciprocal nearest owner.
    """
    if len(names)<2 or len(seq)<2 or len(prefix)!=1:return
    opening=prefix[0]
    cols,posts=seq[:2]
    rows=[cols,posts]
    if len(seq)>=3 and len(posts.rows)==len(names) and all(
        re.search(r"(?:학과|학부|전공|연구실|연구소|센터)$",r.key)for r in posts.rows):
        posts=seq[2];rows.append(posts)
    if len(cols.rows)not in (1,len(names)) or len(posts.rows)!=len(names):return
    if not all(JOB.fullmatch(r.key) or re.fullmatch(
        r"[가-힣]{0,8}(?:심리사|과장|원장|학과장|연구교수|강사)",r.key)for r in posts.rows):return
    if len(opening.rows)==sum(map(len,names)) and all(len(x.key)==1 for x in opening.rows):
        centers=[];start=0
        for n in names:
            cells=opening.rows[start:start+len(n)]
            centers.append((cells[0].x+cells[-1].end)/2)
            start+=len(n)
    elif len(opening.rows)==len(names):
        centers=[x.mid for x in opening.rows]
    else:return
    for previous,band in zip([opening]+rows,rows):
        if not band.supported or not 0.7<(band.y-previous.y)/previous.pt<(2.8 if previous is opening else 2.6):return
        if len(band.rows)==1:
            if abs(band.rows[0].mid-(centers[0]+centers[-1])/2)>2*band.pt:return
            continue
        for i,cell in enumerate(band.rows):
            gap=abs(centers[i]-cell.mid)
            if gap>2*cell.pt or any(j!=i and min(abs(c-cell.mid),abs(centers[i]-band.rows[j].mid))<=gap
                                   for j,c in enumerate(centers)):return
    values=[]
    for i,n in enumerate(names):
        location=" ".join(row.rows[i%len(row.rows)].value for row in rows[:-1])
        org=unit(location)
        if not org or org[1]:return
        values.append((n,((org[0],posts.rows[i].value),)))
    return Reading("columns", prefix+tuple(rows),tuple(values))

def column_credits(page,names):
    seq=bands(page)
    for lines,_,after,_ in byline(seq,names):
        layout=grid(lines,seq[after:],names)
        if layout:yield layout


def signed(prefix, marks, seq, names):
    if not marks or not all(marks) or len(set(marks)) != len(marks):
        return
    matches = {}
    rows = []
    for x in seq:
        s = canon(x.text)
        m = TAG.match(s)
        if not m or tag(m[0]) not in marks:
            continue
        marker = tag(m[0])
        if not x.supported or marker in matches:
            return
        parts = [p.strip() for p in CONTACT.split(s[m.end() :].strip(), maxsplit=1)[0].split(",")]
        if len(parts)>=2 and LABEL.fullmatch(parts[0]):parts=parts[1:]
        # With an explicit slot for position, a word such as 연구원 means a
        # research post, not an additional institution. Validate the other slots.
        post=parts.pop()if len(parts)==2 and JOB.fullmatch(letters(parts[-1])) else ""
        found = [unit(t) for t in parts]
        if not all(found) or len(found) > 2:
            return
        if post:
            if found[0][1]:return
            found=[(found[0][0],post)]
        if not any(role for _, role in found) and not (LABEL.match(s[m.end() :].strip()) or "@" in s):
            return
        matches[marker] = tuple(found)
        rows.append(x)
    if set(matches) == set(marks):
        return Reading(
            "signed", prefix + tuple(rows), tuple((n, matches[m]) for n, m in zip(names, marks))
        )


def attached(prefix, marks, seq, names):
    if not seq or not seq[0].supported:
        return
    first = seq[0]
    if first.margin or not 0.75 < (first.y - prefix[-1].y) / first.pt < 2.5:
        return
    if len(names) > 1 and (not marks[0] or len(set(marks)) != 1):
        return
    text=first.text
    if re.match(r"^\d", text):
        spans=first.rows[0].original["spans"]
        if (len(first.rows)!=1 or len(spans)<2 or not marks[0].isdigit()
            or spans[0]["text"].strip()!=marks[0] or spans[0]["pt"]>=0.8*first.pt
            or first.y-spans[0]["y"]<0.12*first.pt):
            return
        text=text[len(marks[0]):].strip()
    value = unit(text)
    if not value or (not value[1] and not marks[0]):
        return
    if first.pt > prefix[-1].pt * 1.08 or len(first.rows) != 1:
        return
    if len(seq) > 1 and (seq[1].y - first.y < 1.8 * first.pt and not seq[1].rows[0].label):
        return
    return Reading("shared", prefix + (first,), tuple((n, (value,)) for n in names))


def appointment_cell(text):
    """A parenthetical address can contain a separate job after a comma."""
    s=canon(text)
    match=re.fullmatch(r"(.{2,55}?)(?:,\s*|\s+)((?:상근|상임)?이사|한의사|변호사|[A-Za-z ]{0,32}Manager)",s)
    if match:
        org=unit(match[1])
        if org and not org[1]:return org[0],match[2]
        if re.fullmatch("[A-Z]{3,12}",match[1]) and ","in s:return match[1],match[2]
    return unit(s)

def inline(seq, names):
    for i, b in enumerate(seq):
        if b.y > 0.65 * b.page.height:
            break
        if not letters(b.text).startswith(names[0]):
            continue
        records = []
        for n, x in zip(names, seq[i:]):
            if not x.supported or x.margin:
                break
            suffix = re.fullmatch(re.escape(n) + r"\s*[*†‡]*\s*\(([^()]+)\)\s*[*†‡]*",canon(x.text))
            if suffix:
                value=appointment_cell(suffix[1])
            else:
                head = re.match(re.escape(n) + r"(?:\s*[*†‡]+\s*|\s+)", canon(x.text))
                if not head:
                    break
                value = unit(canon(x.text)[head.end() :])
            if not value:
                break
            records.append((n, (value,)))
        if len(records) == len(names):
            yield Reading("inline", tuple(seq[i : i + len(names)]), tuple(records))


def sources(page, names):
    seq = bands(page)
    pairs=[]
    for i,row in enumerate(seq[:-1]):
        if row.key not in names or row.margin or not row.supported:continue
        addr=seq[i+1]
        match=ROLE_ADDRESS.fullmatch(canon(addr.text))
        if (not match or not addr.supported or len(addr.rows)!=1 or len(row.rows)!=1
            or addr.pt>=row.pt or addr.y-row.y>2.6*row.pt
            or not row.rows[0].aligned(addr.rows[0])):continue
        location=unit(match[2])
        if location:pairs.append((row,addr,location))
    if pairs and [r.key for r,_,_ in pairs]==names:
        yield Reading("labelled",tuple(z for row,addr,_ in pairs for z in (row,addr)),
                      tuple((r.key,(link,))for r,_,link in pairs))
    yield from inline(seq, names)
    for lines, marks, after, printed in byline(seq, names):
        if not all(x.supported for x in lines if not x.key.isdecimal()):
            # Separated syllables have no individual OCR tokens. Require a complete grid.
            decision = grid(lines, seq[after:], names)
            if decision:
                yield decision
            continue
        # A single unmarked affiliation in the footnote strip must occupy an entire
        # row. A grant, e-mail, contact or numbered citation cannot license this link.
        if len(names) == 1 and not any(marks):
            foot = [
                b
                for b in seq[after:]
                if b.y > 0.6 * page.height
                and b.supported
                and len(b.rows) == 1
                and b.rows[0].margin >= 2
                and b.pt < lines[0].pt
                and re.fullmatch("[가-힣 ]{3,28}", b.text)
                and unit(b.text)
            ]
            if len(foot) == 1:
                yield Reading("foot", lines + tuple(foot), ((names[0], (unit(foot[0].text),)),))
        for reading in (
            numbered(lines, marks, seq[after:], names),
            signed(lines, marks, seq[after:], names),
            grid(lines, seq[after:], names),
            attached(lines, marks, seq[after:], names),
        ):
            if reading:
                yield replace(reading,printed_marks=printed)if reading.method in ("signed","indexed")else reading


SUMMARY_ROW=re.compile(r"^([가-힣]{2,5})\s*:\s*([^,:]{3,48}),\s*([^,:]{1,35}),\s*((?:제\s*\d+|공동|주|교신|단독)저자)$")

def staff_summary(doc,names):
    """Use an ordered, aligned name / organization / job / contribution strip.
    A bibliography or a sentence referring to an author is not a record.
    """
    found=[]
    for no in range(max(2,doc["count"]-2),doc["count"]+1):
        if str(no)not in doc["pages"]:continue
        pg=page_view(doc,no)
        if pg.rotation:continue
        rows=[]
        for r in pg.lines:
            if "저자"not in r.raw or len(r.proof)<2:continue
            m=SUMMARY_ROW.fullmatch(canon(r.raw))
            if not m:continue
            org=unit(m[2])
            if not org or org[1]:return
            rows.append((m[1],org[0],m[3],m[4],r))
        if [k[0] for k in rows]!=names:continue
        if any(abs(b[-1].x-a[-1].x)>a[-1].pt or not 0.75*a[-1].pt<b[-1].y-a[-1].y<2.6*a[-1].pt
                for a,b in zip(rows,rows[1:])):continue
        found.append(rows)
    if len(found)==1:return found[0]


def parallel_index(page,authors,marks):
    """Bind a translated institutional line by the *same* full sequence of
    printed names and indices. A matching count alone cannot map two lists.
    """
    expected=[letters(a.get("roman"))+m for a,m in zip(authors,marks)]
    if any(not a.get("roman")for a in authors):return
    seq=bands(page)
    matches=[]
    def workplace(value):
        if re.fullmatch(r"[A-Za-z &'.-]{5,95}",value)and len(value.split())>=2:return value
    for i,(row,following)in enumerate(zip(seq,seq[1:])):
        attached=[row]
        if row.key!="".join(expected):
            if not i or not floating(seq[i-1],row)or row.key+seq[i-1].key!="".join(expected):continue
            attached.insert(0,seq[i-1])
        if (row.margin or not row.supported or not following.supported
                or not 0.65*row.pt<following.y-row.y<2.65*row.pt):continue
        cells=index_cells(canon(following.text),marks,workplace)
        if cells:matches.append((cells,attached,following))
    if len(matches)==1:return matches[0]


def reconcile_index(doc,base,read,page):
    names=[k for k,_ in read.links]
    units=[letters(cells[0][0])for _,cells in read.links]
    bio=staff_summary(doc,names)
    extra={}
    if bio:
        if not all(letters(row[1]).startswith(org)for row,org in zip(bio,units)):return
        extra["named"]=[dict(person=n,org=org,post=post,contribution=role,row=r.evidence())
                         for n,org,post,role,r in bio]
    foreign=parallel_index(page,base["authors"],read.indices)
    mapped={}
    if foreign:
        cells,rows,line=foreign
        extra["parallel"]=dict(orgs=cells,rows=[r.evidence()for b in (*rows,line)for r in b.rows])
        for n,org in zip(names,cells):
            mapped.setdefault(letters(org),set()).add(n)
        # Some extractors store the first superscript separately from the row.
        if line.key.startswith(read.indices[0]) and len(set(read.indices))>1:
            mapped[line.key]=mapped[line.key[len(read.indices[0]):]]=set(names)
    return extra,mapped


def fault(old, read, page):
    """Do not drop a prior organization because a shorter one would also fit."""
    q = letters(old)
    orgs = [letters(v) for n, cells in read.links for v, _ in cells]
    if q in orgs:
        return "unchanged"
    if not q:
        return
    if read.indices and "sup>"in old:
        plain=letters(re.sub(r"</?sup>|^sup>|[<>]","",old))
        if plain in orgs or len(plain)>4 and plain in "".join(x.key for x in read.lines):
            return "markup_column"
    if read.method == "foot" and len(q) < 3 and any(z.startswith(q) for z in orgs):
        return "clipped_duplicate"
    if any(letters(v + job) == q and job for n, cells in read.links for v, job in cells):
        return "position"
    if any(divided(q,v,job)for n,cells in read.links for v,job in cells):
        return "partial_position"
    if read.method=="signed" and JOB.fullmatch(q) and any(
            q==letters(job)for n,cells in read.links for v,job in cells):
        return "position_column"
    if any(letters(n + v) == q for n, cells in read.links for v, _ in cells):
        return "joined_name"
    if any(ok.endswith(q) and len(q) >= 4 for ok in orgs) and any(
        q in r.key for b in read.lines for r in b.rows
    ):
        return "duplicate_tail"
    # Only fully re-located byline material can be classified as a joined row.
    stream = "".join(x.key for x in read.lines)
    if read.method=="columns" and len(q)>=3 and q in stream:
        for band in read.lines[1:-1]:
            if any(x.key in q and len(x.key)>=3 for x in band.rows):
                return "row_instead_of_column"
    if q in stream or read.method == "indexed" and re.sub(r"\d", "", q) in re.sub(r"\d", "", stream):
        if any(z in q for z in orgs):
            return "joined_row"
        if read.method == "indexed" and len(q) > 10 and any(c.isdigit() for c in q):
            return "joined_cells"
    if read.method == "indexed" and any(
        len(q) == len(z) >= 6 and sum(a != b for a, b in zip(q, z)) == 1 and z in stream for z in orgs
    ):
        return "printed_character"
    if read.method == "columns" and any(z in q for z in orgs):
        if any(letters(v + job) in q for n, cells in read.links for v, job in cells):
            return "joined_columns"
    if re.search("(?i)corresponding\\s+author", old) and any(z in q for z in orgs):
        return "contact_row"
    native = "".join(x.key for x in page.lines if x.y > read.lines[0].y)
    if q in native:
        if (len(q)>=10 and any(org in q for org in orgs)
            and re.search("연구비지원|의지원을받|바탕으로작성|기반하여작성|지원사업으로|수행결과",q)):
            return "funding"
        if re.search("의하여연구|연구과제로|연구비지원|수행되었", q):
            return "funding"
        if len(q) > 19 and not _ORG.search(old) and not _PLACE.search(old):
            return "prose"
    return None


def associate(doc, base):
    authors = base.get("authors") or []
    names = [letters(a.get("name")) for a in authors]
    if (
        not names
        or len(set(names)) != len(names)
        or any(not HANGUL.fullmatch(n) for n in names)
        or len(names) > 16
        or "1" not in doc["pages"]
    ):
        return {}, "no_verified_names"
    page = page_view(doc, 1)
    if page.rotation:
        return {}, "rotation"
    proposals = list(sources(page, names))
    if not proposals:
        return {}, "no_complete_link"
    if len({x.key() for x in proposals}) != 1:
        return {}, "conflicting_links"
    reading = proposals[0]
    extra,alias={},{}
    if reading.indices:
        checked=reconcile_index(doc,base,reading,page)
        if not checked:return {},"conflicting_summary"
        extra,alias=checked
    prior = base.get("affiliations") or []
    if any(not isinstance(a, str) for a in prior):
        return {}, "opaque_units"
    local = {
        letters(v): v
        for v in prior
        if re.fullmatch(r"[\w가-힣.ㆍ･・·\s()-]+", v) and v.count("(") == v.count(")")
    }
    associations = {
        name: [dict(org=local.get(letters(org), org), post=job) for org, job in cells]
        for name, cells in reading.links
    }
    jobs = {name: items[0]["org"] for name, items in associations.items() if len(items) == 1}
    printed = list(dict.fromkeys(it["org"] for items in associations.values() for it in items))
    if reading.method == "foot" and not any(letters(x) == letters(printed[0]) for x in prior):
        return {}, "no_full_value_for_detached_note"
    body = letters((base.get("abstract") or {}).get("value"))
    def account(x):
        key=letters(x)
        if key in alias:return "parallel_row"
        if len(key)>=22 and key in body and all(key!=letters(p)for p in printed):
            return "inside_paragraph"
        reason=fault(x,reading,page)
        if reason:return reason
        if not extra.get("named") or not alias:return
        if len(key)>=14 and key in letters((base.get("title")or{}).get("value")):
            return "inside_heading"
        if len(key)>=12 and key in body:return "inside_paragraph"
        for r in page.lines:
            if (r.y>0.82*page.height and re.match(r"^\s*[©ⓒ]\s*\d{4}",r.raw)
                    and key in [letters(y)for y in re.split(r"\d{4}[.]?|,",r.raw)[1:]]):
                extra["copyright"]=r.evidence()
                return "copyright"
    reasons=[account(x)for x in prior]
    if not all(reasons):
        return {}, "unaccounted_units"
    if prior and not all(
        any(letters(u) in letters(v) or letters(v) in letters(u) for v in prior) for u in printed
    ):
        if reading.method not in ("signed", "indexed", "columns") or not all(
            x.supported for x in reading.lines if not x.key.isdecimal()
        ):
            return {}, "unconfirmed_extension"
    if (
        not prior
        and reading.method not in ("indexed", "columns", "signed")
        and not all(z["post"] for cells in associations.values() for z in cells)
    ):
        return {}, "insufficient_role"
    ev = dict(
        page=page.number,
        boundary=reading.method,
        matrix_votes=reading.matrix_votes,
        rows=[r.evidence() for b in reading.lines for r in b.rows],
        links=associations,
        accounted=list(zip(prior, reasons)),
        **extra,
    )
    updated = deepcopy(authors)
    for i,(a, n) in enumerate(zip(updated, names)):
        if reading.printed_marks:
            printed_tags=reading.printed_marks[i]
            kept=canon("".join(a.get("markers")or[])).replace(")","")
            target="".join(printed_tags)
            if kept!=target and target:
                # The same stars occur at both the name and a unique note.
                # A truncated earlier reading may contain only a prefix.
                clipped=(reading.method=="signed" and re.fullmatch(r"\*+",target)
                        and target.startswith(kept)and len(kept)<len(target))
                if kept and not clipped and (kept not in printed_tags or len(printed_tags)<2):
                    return {}, "conflicting_mark"
                if a.get("page")not in (None,page.number):return {}, "different_credit_page"
                a["markers"]=list(printed_tags)
                a.setdefault("evidence",{})["local_marks"]=dict(tokens=list(printed_tags),
                        rows=[r["id"]for r in ev["rows"]])
        old = a.get("affiliation")
        if old and all(letters(old) != letters(v["org"]) for v in associations[n]):
            if n not in alias.get(letters(old),()) and (not fault(old, reading, page) or not any(
                letters(v["org"]) in letters(old) for v in associations[n]
            )):
                return {}, "conflicting_attachment"
        if n in jobs and (not old or letters(old) != letters(jobs[n])):
            a["affiliation"] = jobs[n]
            a.setdefault("evidence", {})["local_unit"] = dict(
                source=reading.method, rows=[r["id"] for r in ev["rows"]]
            )
    changes = {}
    for f, was, proposed in [("authors", authors, updated), ("affiliations", prior, printed)]:
        if was == proposed or (f == "affiliations" and set(was) == set(proposed)):
            continue
        changes[f] = dict(
            before=was,
            after=proposed,
            reason="printed_unit_" + reading.method,
            switch="credit_units",
            evidence=ev,
        )
    return changes, "verified_" + reading.method
