"""Address lists with explicit ordinal, credit or signed contact evidence."""
from copy import deepcopy
import re

from printed.print_choice import Offer, field_text, key, letters, normalize, ordered
from printed.complete_orgs import good, _units, _entries, _CJK

VERSION="complete_addresses_v1"
RULES=("ordinal_role_contacts","marker_indexed_addresses","department_before_contact",
       "paired_position_cards","primary_contact_above_copyright","parallel_affiliation_indices",
       "address_in_personal_biographies","expert_before_fellowships","labelled_corporate_employer",
       "appointment_before_disclaimer","employer_followed_by_english","marked_byline_and_job")

_TITLE=re.compile(r"저자|이메일|당시|학술대회|주요어|수정|투고|참고|연구비|논문|학회지|기자|주소|연락처|[<>{}@?]|\d{4}년")
_MARKER=re.compile(r"^(\*{1,7})\s*([^*]+)$")
_MAIL=r"[\w.%+-]+@[\w.-]+\.\w+"
_POST=r"(?:(?:부|조|외래|겸임|명예|초빙)?교수|파견교사|교사|강사|대학원생|과장|차장대우|조사역|입법조사관|대표|CEO)"
_CREDIT=r"(주|교신|공동|공저|제1)저자"


def _emit(rule,groups,rows,reason,n=1,*,extra=None,anchors=None,**detail):
    return Offer(RULES[rule],dict(affiliations=ordered(groups),**(extra or {})),
                 [(n,rows)],[(n,s)for s in (anchors or groups)],reason,
                 dict(assignments=groups,**detail))


def _ordinal(meta,art,rows,prior,people):
    if not 2<=len(people)<=9:
        return
    groups,band,labels=[],[],[]
    for t in rows:
        m=re.fullmatch(r"([1-9])\.\s+([^,@()]+?)\s+"+_POST+r"\s*,\s*"+_MAIL+
                       r"\s*\("+_CREDIT+r"\)\.?",normalize(t.text))
        if not m:
            continue
        idx,unit,label=m.groups()
        if (int(idx)!=len(groups)+1 or not good(unit) or _TITLE.search(unit)
                or not (_CJK.search(unit) or unit.endswith('교육청')) or t.baseline<art.pdf[0].rect.height*.48):
            return
        labels.append(label)
        groups.append(unit)
        band.append(t)
    if (len(groups)!=len(people) or "교신" not in labels
            or not any(any(key(v)in key(x) for x in prior) for v in groups)
            or all(any(key(v)in key(x)for x in prior) for v in groups)):
        return
    if not all(str(j) in [normalize(m) for m in (p.get("markers") or [])]for j,p in enumerate(people,1)):
        return
    yield _emit(0,groups,band,"编号脚注跳过第二及后续作者单位",labels=labels)


def _markers(meta,art,rows,prior,people):
    if len(people)<2:
        return
    labels=["".join(p.get("markers",[])) for p in people]
    if not all(re.fullmatch(r"\*+",s) for s in labels):
        return
    want=list(dict.fromkeys(labels))
    if len(want)<2 or want!=["*"*(i+1)for i in range(len(want))]:
        return
    name=letters("".join(p["name"]for p in people))
    title=[t for t in rows[:14] if letters(t.text)==name and t.text.count("*")==sum(map(len,labels))]
    if len(title)!=1:
        return
    units={};matches={}
    for t in rows:
        m=_MARKER.fullmatch(t.text)
        if not m or m[1]not in want or title[0].baseline>=t.baseline:
            continue
        v=m[2].strip()
        if (len(v)>50 or not good(v) or _TITLE.search(v) or re.search(r"[,.:|]|(?:교수|강사|과정|교사)$",v)
                or not re.fullmatch(r"[가-힣A-Za-z ]{3,50}",v)):
            continue
        if not _CJK.search(v) and not re.search(r"경찰청|사령부|수사부|과학수사|연구소",v) and not (
                any(("("+v+")")in x.text for x in rows[:rows.index(t)]) and len(v)<=10):
            continue
        if m[1]in matches:
            return
        matches[m[1]]=t
        units[m[1]]=v
    if list(matches)!=want or not any(key(u)in key(p)for u in units.values() for p in prior):
        return
    if all(any(key(v)==key(p)for p in prior)for v in units.values()):
        return
    if any(not any(key(u) in key(p)or key(p)in key(u)for u in units.values())
           and good(p) and not p.startswith("▎")for p in prior):
        return
    band=list(matches.values())
    if max(v.size for v in band)-min(v.size for v in band)>1.2:
        return
    yield _emit(1,list(units.values()),title+band,"带星号的单位列表仅保留了部分，或场地混入",
                author_markers=labels,unit_markers=want)


def _division(meta,art,rows,prior,people):
    groups=[];band=[];labels=[]
    for t in rows:
        m=re.fullmatch(r"(\*{1,6})\s*([가-힣 ]{2,28}대학교)\s*,\s*([가-힣· ]{2,25})\s*,\s*"+_POST+
                       r"\s*,\s*"+_MAIL+r"\s*,\s*"+_CREDIT+r"\.?",t.text)
        if m:
            if len(m[1])!=len(groups)+1 or _TITLE.search(m[3]):
                return
            groups.append(m[2]+" "+m[3])
            labels.append(m[4])
            band.append(t)
    if len(groups)==len(people)>1 and "교신" in labels and any(
            not any(key(v)==key(s)for s in prior) for v in groups):
        yield _emit(2,groups,band,"逗号分开的大学和院系被拆散或丢失",labels=labels)


def _cards(meta,art,rows,prior,people):
    if len(people)<2 or not any(re.search(r"\b(?:Professor|course|Lecturer)$",x)for x in prior):
        return
    groups=[];band=[]
    for j,r in enumerate(rows[:18]):
        if j+2>=len(rows) or not re.fullmatch(r"[A-Za-zÀ-ž. '-]+\*+",r.text):
            continue
        unit,post=rows[j+1:j+3]
        if (not re.fullmatch(r"(?i)Professor|(?:Doctorate|Master.s) course|Lecturer",post.text)
                or not re.search(r"(?:Institute|School|University|College) of",unit.text)
                or not good(unit.text) or not r.baseline<unit.baseline<post.baseline or
                post.baseline-r.baseline>5.6*r.size):
            continue
        if len(groups)>=len(people)or key(people[len(groups)]["name"])!=key(r.text):
            return
        groups.append(unit.text)
        band.extend((r,unit,post))
    if len(groups)!=len(people)or len(set(groups))!=1:
        return
    fixed=deepcopy(people)
    for p,v in zip(fixed,groups):
        if p.get("affiliation") and key(p["affiliation"]) not in key(v):
            return
        p["affiliation"]=v
    yield _emit(3,groups,band,"机构开头被漏读，独立职务行被并入",
                extra=dict(authors=fixed),anchors=[groups[0]])


def _copyright(meta,art,rows,prior,people):
    if not (len(people)==1 and len(prior)==1 and
            any(t.text.endswith("*") and key(t.text)==key(people[0]["name"]) for t in rows[:10])):
        return
    for i,t in enumerate(rows):
        m=re.fullmatch(r"\*\s*([가-힣 ]{2,38}(?:정보원|대학교|연구원|공단|연구소|연구센터))\s+"
                       r"(?:부연구위원|연구위원|교수|선임연구원),\s*E-?mail:\s*"+_MAIL,t.text,re.I)
        if (m and i>len(rows)*.5 and key(m[1]) not in key(prior[0]) and
                any(re.search(r"©|ⓒ|Copyright",v.text)for v in rows[i+1:i+4])):
            yield _emit(4,[m[1]],[t]+rows[i+1:i+2],"误取期刊主办方，署名脚注位于版权声明之前")
            return


def _multilingual(meta,art,rows,prior,people):
    if (not 2<=len(people)<=7 or not all(
            str(i) in [normalize(x) for x in (p.get("markers") or [])] for i,p in enumerate(people,1))):
        return
    indices=list(range(1,len(people)+1))
    panels={}
    for i,row in enumerate(rows[:23]):
        text=normalize(row.text)
        parts=re.split(r"\s*[·,∙⋅]\s*(?=\d)",text)
        group=[row]
        if not re.match(r"^1(?:[A-Z가-힣]|\(주\))",text):
            continue
        if len(parts)==1:
            group=rows[i:i+len(people)]
            parts=[normalize(v.text) for v in group]
        if len(parts)!=len(people) or not all(v.startswith(str(j)) for j,v in enumerate(parts,1)):
            continue
        values=[v[1:].strip()for v in parts]
        if not all(good(v) and not _TITLE.search(v) for v in values):
            continue
        if all(re.search(r"학교|대학교|교육청|연구소|센터|사무소|^\(주\)",v) for v in values):
            lang="ko"
        elif all(re.search(r"\b(?:University|School|Agency|Center|Inc|Corporation|Institute)\b",v) for v in values):
            lang="en"
        else:
            continue
        if lang in panels or i<1:
            return
        panels[lang]=(values,group)
    if set(panels)!={"ko","en"}:
        return
    native,krows=panels["ko"]
    english,erows=panels["en"]
    def symbol(t):
        return key(t).replace("natl","national")
    if (not any(symbol(v)==symbol(p)for v in english for p in prior) or
            all(any(symbol(v)==symbol(p)for p in prior)for v in english)):
        return
    if any(not any(symbol(v)==symbol(p) for v in english) and
           not any(re.search(r"©|ⓒ|Copyright",r.text) and symbol(p) in symbol(r.text) for r in rows)for p in prior):
        return
    groups=[next((p for p in prior if symbol(p)==symbol(v)),v)for v in english]
    yield _emit(5,groups,krows+erows,"遗漏非大学单位，双语编号表顺序相互印证",
                anchors=native+english,parallel=native,indices=indices)


def _biographies(meta,art,rows,prior,people):
    if (len(prior)!=1 or not re.search(r"에서 얻어진|자료를|원 자료|에서 추출한",prior[0])
            or len(people)<2 or not all(re.fullmatch("[가-힣]{2,4}",p.get("name","")) for p in people)):
        return
    for n in range(art.count,max(1,art.count-4),-1):
        band=[];names=[];units=[]
        ls=art.lines(n)
        for i,r in enumerate(ls):
            m=re.match(r"^([가-힣]{2,4})\s*\([一-鿿]{2,4}\):",r.text)
            if not m:
                continue
            for v in ls[i:i+4]:
                job=re.search(r"\s([가-힣]{2,20}(?:연구원|대학교|연구소))\s+"
                              r"(?:선임|전임|책임|수석)?(?:연구위원|교수|연구원)으로 재직",v.text)
                if job:
                    units.append(job[1]);names.append(m[1])
                    band.extend((r,v))
                    break
        if names==[p["name"] for p in people] and all(key(s)in key(prior[0])for s in units):
            yield _emit(6,units,band,"资助项目说明误作机构，两位作者简介分别给出任职单位",
                        n,anchors=names+units,names=names)
            return


def _expert(meta,art,rows,prior,people):
    if len(people)<3 or not any(re.match(r"^\*+\s*(?:Senior\s+)?[A-Za-z ]+ Expert,",v.text) for v in rows):
        return
    groups=[];band=[]
    for label,s,lines in _entries(rows):
        if not s and not label.startswith("*"):
            continue
        m=re.match(r"^(?:(?:Senior )?[A-Z][a-z ]+ Expert|(?:Associate |Assistant )?Professor(?: Emeritus)?),\s+(.+)$",s)
        if not m or len(label)!=len(groups)+1 or len(lines)>3:
            return
        unit=m[1]
        if not good(unit) or not re.search(r"University|Institute|[A-Z]{2,}-[A-Z]{2,}",unit):
            return
        groups.append(unit)
        band.extend(lines)
    if (len(groups)==len(people) and len(prior)<len(ordered(groups)) and
            all(any(key(v) in key(t) for t in groups) for v in prior)):
        yield _emit(7,groups,band,"首位非高校机构和折行院系未被保留")


def _corporate(meta,art,rows,prior,people):
    groups=[];band=[];labels=[]
    for t in rows:
        m=re.fullmatch(r"(?:\*+|\d\))\s*"+_CREDIT+r"\s*[:,]\s*(.{2,75}?)\s+("+_POST+r")\s*[,|]\s*"
                       r"(?:(?:이메일|E-?mail)\s*[:：]\s*)?"+_MAIL, t.text)
        if not m:
            continue
        label,unit,post=m.groups()
        if (not good(unit) or _TITLE.search(unit) or (post!="CEO" and not _CJK.search(unit)
                and not re.search("본부|은행|팀$",unit)) or t.baseline<.41*art.pdf[0].rect.height):
            return
        labels.append(label);groups.append(unit);band.append(t)
    if len(groups)!=len(people)or len(people)<2 or "교신" not in labels:
        return
    if not any(re.search(r"조사역|CEO|본부",r.text)for r in band):
        return
    if (not all(any(key(v)in key(p) or key(p)in key(v)for v in groups)for p in prior)
            or all(any(key(v)in key(p) for p in prior)for v in groups)):
        return
    yield _emit(8,groups,band,"含企业职务的署名脚注被排除",labels=labels)


def _disclaimer(meta,art,rows,prior,people):
    if len(people)<2:
        return
    groups=[];suffix=False;band=[]
    for t in rows:
        first,stop,after=t.text.partition(". ")
        if stop and not re.match("본 (?:논문|연구|글)",after):
            continue
        m=re.fullmatch(r"\*+\s*"+_CREDIT+r"\s*[,：:]\s*([^,.;]{2,55}?)\s+"+_POST+
                       r"(?:/[가-힣]{1,5}박사)?\.?",first)
        if m and good(m[2]) and _CJK.search(m[2]):
            groups.append(m[2]);band.append(t)
            suffix=suffix or bool(stop)
    if suffix and len(groups)==len(people)>len(prior) and all(
            any(key(p)in key(x)for x in groups) for p in prior):
        yield _emit(9,groups,band,"单位和免责声明同一行，原抽取丢弃整行")


def _alternating(meta,art,rows,prior,people):
    if len(people)<2 or not any("@" in t.text and "저자" in t.text for t in rows):
        return
    korean=[];english=[];band=[]
    for i,t in enumerate(rows[:-1]):
        m=re.fullmatch(r"\*+\s*([가-힣 ]{2,47})\s+"+_POST+r"\("+_CREDIT+r",\s*"+_MAIL+r"\)",t.text)
        if not m:
            continue
        next_row=rows[i+1]
        unit=next_row.text
        if not good(m[1]) or not re.fullmatch(r"[A-Z][a-zA-Z '-]{4,78}",unit) or not good(unit):
            return
        if abs(next_row.size-t.size)>1.4 or not .5*t.size<next_row.baseline-t.baseline<2.4*t.size:
            return
        korean.append(m[1]);english.append(unit);band.extend((t,next_row))
    if len(korean)!=len(people) or not all(any(key(v)==key(p)for v in korean+english)for p in prior):
        return
    if not any(not any(key(v)==key(p)for p in prior)for v in korean):
        return
    yield _emit(10,korean+english,band,"双语任职单位逐行交替，首组机构漏读",parallel=english)


def _byline(meta,art,rows,prior,people):
    if len(people)<2 or not any(key(v.text) in ("국문초록","국문요약","요약","초록") for v in rows[:15]):
        return
    groups=[];band=[]
    for i,r in enumerate(rows[:14]):
        m=re.fullmatch(r"([가-힣](?:\s*[가-힣]){1,4})\s*\*+",r.text)
        if not m or i+1>=len(rows):
            continue
        v=rows[i+1]
        match=re.fullmatch(r"(.{3,52}?)\s+"+_POST,v.text)
        if (not match or not _CJK.search(match[1]) or not good(match[1])
                or v.size>r.size+.45 or len(groups)>=len(people)
                or key(m[1])!=key(people[len(groups)]["name"])):
            return
        groups.append(match[1]);band.extend((r,v))
    if len(groups)==len(people) and len(ordered(groups))>len(prior) and all(
            any(key(p)in key(x) for x in groups)for p in prior):
        yield _emit(11,groups,band,"交替的人名与职务行漏掉了首个单位")


def proposals(meta,art):
    prior=_units(meta)
    people=meta.get("authors")
    if not people or not prior or not art.count or meta.get("abstain"):
        return
    for fn in (_ordinal,_markers,_division,_cards,_copyright,_multilingual,_biographies,
               _expert,_corporate,_disclaimer,_alternating,_byline):
        yield from fn(meta,art,art.lines(1),prior,people)
