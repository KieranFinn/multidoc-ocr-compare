"""Recover the employer inside explicit role, address and email delimiters."""
from copy import deepcopy
import re

from printed.print_choice import Offer, ordered, key
from printed.complete_orgs import _units, good, _CJK
from printed.complete_addresses import _MAIL

VERSION="complete_rolelines_v1"
RULES=("signed_credit_with_mail","side_by_side_role_brackets",
       "named_contact_inside_parentheses","mail_below_address")
_LABEL=r"(?:제\s*1\s*연구자|(?:제\s*1|단독|공동|주|교신)\s*저\s*자)"
_ROLE=r"(?:(?:부|조|겸임)?교수|(?:선임|전임|수석)?연구원|연구\s*위원|[가-힣]{2}학박사|박사학위 과정|석박사통합과정|박사과정|전문상담원|강사|박사수료)"
_SUSPECT=re.compile(r"^(?:\s*:|[가-힣]\)|(?:제\s*1|교신|단독|주\s*저|공동)\s*[^:]{0,6}:)|\|\s*$|(?i:corresponding\s*author)|저자$|\)\*+$")


def _labelled(meta,art,rows,prior,people):
    if not any(_SUSPECT.search(t) for t in prior):
        return
    names={key(v["name"])for v in people}
    groups=[];band=[];roles=[]
    for j,t in enumerate(rows):
        if not re.match(r"^\*+\s*"+_LABEL+r"\s*[:,]",t.text):
            continue
        text=t.text;part=[t]
        if "@" not in text and j+1<len(rows) and re.match(r"^\|\s*"+_MAIL,rows[j+1].text):
            if rows[j+1].baseline-t.baseline>2.45*t.size:
                return
            text+=" "+rows[j+1].text
            part.append(rows[j+1])
        m=re.fullmatch(r"\*+\s*("+_LABEL+r")\s*[:,]\s*(?:([가-힣]{2,4})\s*,\s*)?"
                       r"([^:|,]{2,85}?)\s*[,|]\s*"+_MAIL+r"\.?",text)
        if not m or m[2] and key(m[2])not in names:
            return
        unit=re.sub(r"\s+"+_ROLE+r"$","",m[3]).strip()
        if not good(unit) or not (_CJK.search(unit) or unit.endswith(("재단","학과","연구실","학부","전공"))):
            return
        if not any(key(unit) in key(v) or key(v) in key(unit) for v in prior):
            return
        if unit.startswith("(") and not any(unit in (u.get("main_text") or "") or
                any(unit in (v.get("text") or "") for v in u.get("readings",[])) for u in art.units(1)):
            return
        roles.append(m[1])
        groups.append(unit);band.extend(part)
    if len(groups)!=len(people) or any(not any(key(x) in key(p) or key(p) in key(x)
             for x in groups) for p in prior):
        return
    yield Offer(RULES[0],dict(affiliations=ordered(groups)),[(1,band)],[(1,g)for g in groups],
                "作者标签残留在机构内，或法人类型开括号被截断",
                dict(roles=roles,assignments=groups))


def _named(meta,art,rows,prior,people):
    if not any(_SUSPECT.search(p)or p.count("(")!=p.count(")") for p in prior):
        return
    names=[key(p["name"])for p in people]
    groups=[];band=[];found=[]
    for t in rows:
        m=re.fullmatch(r"(?:\*+\s*)?(?:"+_LABEL+r"\s*:\s*)?([가-힣 ]{2,8})[†‡]?\s*"
                       r"\(([^()]+)\)\s*\**",t.text)
        if not m or key(m[1])not in names:
            continue
        value=re.sub(r"\s+"+_ROLE+r"$","",m[2]).strip()
        if not good(value) or not _CJK.search(value):
            return
        found.append(key(m[1]));groups.append(value);band.append(t)
    if found!=names or not all(any(key(v) in key(p)for v in groups)for p in prior):
        return
    result=dict(affiliations=ordered(groups))
    staff=deepcopy(people)
    for p,v in zip(staff,groups):
        if p.get("affiliation"):
            if key(v) not in key(p["affiliation"]):
                return
            p["affiliation"]=v
    if staff!=people:
        result["authors"]=staff
    yield Offer(RULES[2],result,[(1,band)],[(1,g) for g in groups],
                "姓名或联系标签粘连在机构前，括号内为作者单位",dict(names=found,assignments=groups))


def _inside(meta,art,rows,prior,people):
    if not any(p.count("(")>p.count(")") and p.endswith("저자") for p in prior):
        return
    groups=[];band=[];labels=[]
    for t in rows:
        m=re.fullmatch(r"(\*+)\s*([^(),]{2,72}?)\s+"+_ROLE+r"\(("+_LABEL+r")(?:,\s*"+_MAIL+r")?\)",t.text)
        if not m:
            continue
        if not good(m[2]) or not _CJK.search(m[2]) or len(m[1])!=len(groups)+1:
            return
        band.append(t);groups.append(m[2]);labels.append(m[3])
    if len(groups)!=len(people) or not all(any(key(v)in key(p)for v in groups)for p in prior):
        return
    yield Offer(RULES[1],dict(affiliations=ordered(groups)),[(1,band)],[(1,g)for g in groups],
                "单位与括号内角色误切，漏收后续作者的单位",dict(labels=labels,assignments=groups))


def _mail(meta,art,rows,prior,people):
    if len(prior)!=1 or not prior[0].endswith("|") or len(people)!=1:
        return
    for i,r in enumerate(rows[:-1]):
        m=re.fullmatch(r"\*+\s*(?:Research |Associate |Assistant )?Professor,\s*([^|]+?)\s*\|",r.text)
        if (not m or "University" not in m[1] or not good(m[1]) or key(prior[0])!=key(m[1])
                or not re.match(_MAIL,rows[i+1].text)
                or not .5*r.size < rows[i+1].baseline-r.baseline < 2.3*r.size):
            continue
        yield Offer(RULES[3],dict(affiliations=[m[1]]),[(1,[r,rows[i+1]])],[(1,m[1])],
                    "联系地址折行后分隔符残留在机构末尾",dict(separator="|"))
        return


def proposals(meta,art):
    people=meta.get("authors") or []
    prior=_units(meta)
    if not people or not prior or not art.count or meta.get("abstain"):
        return
    for find in (_labelled,_named,_inside,_mail):
        yield from find(meta,art,art.lines(1),prior,people)
