"""Separate printed honorifics from signatures. Keep both the literal row and the title."""
from copy import deepcopy
import re

from printed import complete_signatures
from printed.print_choice import Offer, field_text, key

VERSION="complete_honorifics_v1"
RULES=("honorific_parallel_profile","honorific_running_signature")

_PREFIX=re.compile(r"(Dr\.|Prof\.) ([A-Z][a-zA-Z'’-]+(?: [A-Z][a-zA-Z'’.-]+){1,4})")
_POST=re.compile(r"([가-힣]{2,5}) (목사|신부|교수|박사)")
_SIGN=re.compile(r"\s*\*+(?:\d+\))?$")


def separated(a,b):
    """Exact, reversible change to one attribute in an already verified ordered roster."""
    if not a or len(a)!=len(b):
        return False
    count=0
    for before,after in zip(a,b):
        if before==after:
            continue
        m=_PREFIX.fullmatch(before.get("roman") or "")
        if (not m or before.get("honorific") or before.get("honorific_source")
                or before.get("name")==before.get("roman") or not before.get("native_source")
                or before["native_source"].get("roman")!=before["roman"]):
            return False
        expect=dict(before,roman=m[2],honorific=m[1],
                    honorific_source=dict(source=VERSION,field="roman",printed=before["roman"],page=1))
        if expect!=after:
            return False
        count+=1
    return count>0


def _paired(meta,art):
    people=meta["authors"]
    if not any(_PREFIX.fullmatch(p.get("roman") or "")for p in people):
        return
    for match in complete_signatures._ending(meta,art):
        # The closing panel must have the same number of *individually* signed profiles.
        if match.rule!="closing_profile_lines":
            continue
        ids=match.proof["latin_rows"]
        if len(ids)!=len(people) or ids!=list(range(ids[0],ids[0]+len(people))):
            continue
        rows=art.lines(1)
        if ids[-1]+1>=len(rows) or key(rows[ids[-1]+1].text)!="abstract":
            continue
        printed=[rows[i]for i in ids]
        if (max(r.size for r in printed)-min(r.size for r in printed)>.3 or
                not all(_SIGN.sub("",line.text)==(p.get("roman")or p.get("name")) and
                        line.text.count("*")==len(p.get("markers")or()) and "*" in line.text and
                        len(art.occurrence(1,line.text))>=2 for line,p in zip(printed,people))):
            continue
        first=match.changes["authors"]
        revised=deepcopy(first)
        for p in revised:
            m=_PREFIX.fullmatch(p.get("roman") or "")
            if m:
                p.update(roman=m[2],honorific=m[1],honorific_source=dict(
                    source=VERSION,field="roman",printed=m[0],page=1))
        if not separated(first,revised):
            continue
        yield Offer(RULES[0],dict(authors=revised),match.bands+[(1,[rows[ids[-1]+1]])],
                    match.anchors+[(1,p["roman"])for p in revised if p.get("honorific")],
                    "英文逐行署名含独立敬称，末页本语逐人署名与编号同序，敬称保留为单独属性",
                    dict(prerequisite=dict(field="authors",rule=match.rule,value=first),
                         boundary=rows[ids[-1]+1].text,profiles=match.proof["native_page"]))
        return


def _running(meta,art):
    if len(meta["authors"])!=1 or art.count<3:
        return
    person=meta["authors"][0]
    m=_POST.fullmatch(person.get("name")or "")
    if (not m or person.get("honorific") or person.get("honorific_source")
            or person.get("page")!=1 or not person.get("markers")
            or not complete_signatures._ROMAN.fullmatch(person.get("roman")or "")):
        return
    name,role=m.groups()
    title=key(field_text(meta,"title"))
    rows=art.lines(1)
    if len(rows)<4 or len(title)<7:
        return
    for j,credit in enumerate(rows[2:9],2):
        if (_SIGN.sub("",credit.text)!=m[0] or "*"not in credit.text
                or len(art.occurrence(1,credit.text))<2 or rows[j-1].size<credit.size*1.2
                or key(_SIGN.sub("",rows[j-1].text))!=title):
            continue
        bands=[(1,[rows[j-1],credit])]
        anchors=[(1,m[0])]
        folios=[]
        for n in range(1,min(art.count,6)+1):
            page=art.lines(n)
            if not page:
                continue
            running=page[0]
            sig=re.fullmatch(re.escape(name)+r"\s*/\s*(.+?)\s+(\d{1,5})",running.text)
            if (not sig or key(sig[1])!=title or running.size>=credit.size*.9
                    or running.box[1]>=credit.box[1] or len(art.occurrence(n,running.text))<2):
                continue
            bands.append((n,[running]))
            anchors.append((n,running.text))
            folios.append((n,int(sig[2])))
        if len(folios)<2 or folios[0][0]!=1 or len({f-n for n,f in folios})!=1:
            continue
        revised=dict(deepcopy(person),name=name,honorific=role,honorific_source=dict(
            source=VERSION,field="name",printed=m[0],page=1))
        yield Offer(RULES[1],dict(authors=[revised]),bands,anchors,
                    "首页单人署名含职称，至少两页同题署名页眉均只印姓名且页码连续，职称单列",
                    dict(heading=title,numbers=folios,literal=m[0],role=role))
        return


def proposals(meta,art):
    if (art.count<3 or meta.get("abstain") or not meta.get("authors")
            or any(v.get("native_source")for v in meta["authors"])):
        return
    yield from _paired(meta,art)
    yield from _running(meta,art)

