"""Read institutional credits independently of the general NER and byline passes."""
from copy import deepcopy
import re
from printed.print_choice import Offer, field_text, key, letters, ordered


VERSION="complete_orgs_v1"
RULES=(
    "credit_korean_contacts", "credit_english_contacts", "academic_bio_contacts",
    "signed_primary_unit", "signed_shared_units", "affiliation_round_brackets",
    "medical_sidebar_units", "author_role_footnotes", "inside_issue_leaf",
    "institution_line_after_author", "continued_footnote", "multiple_appointments",
)
_CJK=re.compile(r"대학|대\s?학원|전문대|학교|학부|법대|학과|센터|연구소|연구원|검찰|경찰|병원|협회|위원회|기획평가원|정책원|교육원|기술원|공단|지원청|관리청|단체|진흥원|연구재단|사업평가단|대법원|교회|법무법인|세무법인|입법조사처|연합|법인|학회|학원|[가-힣]{2}대\s|칼리지|유치원|주식회사|인스티튜드|도청|시청|기획$|테크노파크|병무청|㈜|\(재\)")
_INST=re.compile(r"(?i)\b(?:department|dept|dep\.|faculty|college|academy|school|university|universidad|bureau|institute|office|ministry|hospital|center|clinic|laboratory|faculty|centre)\b")
_WEAK=re.compile(r"(?i)@|이메일|교신자|저자|지원[을받]|박사학위논문|사업으로|[0-9]면\.?$|www\.|(?:https?:|e-mail)|[?!]|[『』「」]|\bISSN\b")
_TITLE=re.compile(r"(?i)(?:[가-힣]다\.|있으며|하여|연구비|지원금|재원으로|이 논문|본 논문|본 연구|본고|지원[을받]|투고|수정한|발표한|자료를|연구임|학술대회|감사드|세미나|심사일|출간|발췌|[「」『』“”]|https?://)")
_KPOST=re.compile(r"(?:(?:전임|특임|객원강의|객원|강의|산학협력중점|산학중점부|산학중점|연구|HK연구|학술연구|외래|겸임|명예|초빙|부|조)?교수|박사과정(?:생|\s*수료)?|석박사통합과정|박사|석사과정|조교|전임강사|강사|대표이사|대표|공동대표|전문위원|공인회계사|교사|입법조사관|전문연구원|선임전문관리원|책임연구원|선임연구원|수석연구원|연구위원|연구실장|소장|단장|실장|담임목사|수련생|순경|CEO|부사장|전임연구원|연구원|기록연구사|초빙연구원|석사과정생|박사수료|박사과정수료|정교수|[가-힣]{2,5}학박사)")
_CRED=re.compile(r"^(?:공동|제\s*1|주|교신|공저|참여|책임|제일)\s*저\s*자\s*[,，:：]\s*")
_PHONE=re.compile(r"(?i)(?:^|[,，;|.\s(])(?:\(?\s*(?:e[- ]?mail|이메일|연락처)\s*[:;：]?\s*|\(?\s*[\w.+-]+@)")
_MARK=re.compile(r"^(\*{1,8}|†|[1-9]\))\s*(.*)$")
_CONTACT=re.compile(r"(?i)\b(?:(?:first and )?(?:correspondence|corresponding|first|co|senior)[- ]author(?: author)?)\b[,:; ]*")


def good(s):
    return (3<=len(key(s))<=195 and s.count("(")==s.count(")") and s.count("[")==s.count("]")
            and not _WEAK.search(s) and not re.search(r"(?:\bof|\bthe|\band|[-/;,·])$",s,re.I))


def _units(meta):
    orgs=meta.get("affiliations") or []
    if not isinstance(orgs,list) or not all(isinstance(x,str) for x in orgs):
        return []
    return [s for s in orgs if key(s)]


def _entries(rows):
    """Restrict continuation to the same note size and short leading. Break on new markers."""
    for j,v in enumerate(rows):
        match=_MARK.fullmatch(v.text)
        if not match:
            continue
        mark=match[1]
        parts=[match[2].replace("\u200c","").strip()]
        band=[v]
        for other in rows[j+1:j+7]:
            if (_MARK.match(other.text) or other.baseline-band[-1].baseline>2.25*max(v.size,other.size)
                    or abs(other.size-v.size)>1.45 or re.match(
                        r"(?i)^(?:received|submitted|abstract|접수|투고|key ?words?|논문접수|[-–]\s*\d+|©|ⓒ)",other.text)
                    or re.search(r"@|\.kr\)?$","".join(parts))):
                break
            parts.append(other.text.strip());band.append(other)
        yield mark," ".join(x for x in parts if x),band


def _ko_line(s):
    t=_PHONE.split(s)[0].strip(" ,.;:/")
    t=re.sub(r"\s*\((?:공동|교신|제1|주)저자\)\s*$","",t)
    if _TITLE.search(t):
        return []
    parts=[]
    for seg in re.split(r"[,，]\s*|(?<=교수)·|(?<=과정)·|(?<=연구원)·|(?<=기록연구사)/",t):
        if re.fullmatch(r"(?:박사|석사)과정 겸 연구원",seg):
            continue
        p=seg.strip(" ,.")
        if not p or p.endswith("변호사") or p in {"목사","회계사","세무사","변호사","연구위원","법학박사"}:
            continue
        if not _CJK.search(p) and " " not in p and _KPOST.fullmatch(p):
            continue
        if (m:=re.fullmatch(r"(?:겸임|부|조|초빙)?교수\(([^()]+)\)",p)):
            p=m[1]
        p=re.sub(r"^변호사\s+","",p)
        if " " in p:
            before_post=re.sub(r"(?:\s+|/\s*)"+_KPOST.pattern+r"(?:\(법학박사\))?$","",p).strip()
            if key(p.split(" ")[-1])!="연구원" or _CJK.search(before_post):
                p=before_post
        p=re.sub(r"(?<=학교)(?:학술연구|전임|부|조|초빙|명예|겸임)?교수$","",p)
        p=re.sub(r"(?<=진흥원)연구원$","",p)
        p=re.sub(r"(?<=연) 구(?=소)","구",p)
        p=re.sub(r"(?<=연구) 원(?= 연구)","원",p)
        p=re.sub(r"(?<=학과)교수$","",p)
        p=re.sub(r"(?<=실)장$","",p)
        p=re.sub(r"(?<=협회) (?:대리|과장)$","",p)
        p=re.sub(r"(?<=연구소)(?:\s*연구원|장)$","",p)
        if re.search(r"(?:센터|위원회|학교|학과) 연구원$",p):
            p=p.removesuffix(" 연구원")
        p=re.sub(r"(?<=학과)(?:교수|강사)$","",p)
        p=re.sub(r"(?<=센터)장$","",p)
        if re.search(r"\s박사$",seg) and re.search(r"학$",p) and not p.endswith(("대학","의학대학")):
            continue
        if _CJK.search(p) or p.endswith(("데이터","솔루션")) and "대표" in seg:
            if not good(p):
                return []
            parts.append(p)
        elif not _KPOST.fullmatch(p) and len(key(p))>2:
            return []
    return parts


def _contacts(meta,art,rows,prior):
    groups=[];samples=[]
    for mark,s,band in _entries(rows):
        m=_CRED.match(s)
        if not m or "@"not in s or band[0].baseline<art.pdf[0].rect.height*.43:
            continue
        core=s[m.end():]
        for p in meta.get("authors",[]):
            name=p.get("name","")
            if name and core.startswith(name+" "):
                core=core[len(name):].lstrip(" ,")
        values=_ko_line(core)
        if not values:
            return
        groups.append(values)
        samples+=band
    if not groups or len(groups)!=len(meta.get("authors")or[]):
        return
    units=ordered(s for slot in groups for s in slot)
    if (not units or len({key(s)for s in prior})==len(units)
            and all(any(key(p)==key(s) for p in prior) for s in units)):
        return
    # Deficit in the list or a proven piece of a printed address. Don't replace an unrelated
    # full unit merely to standardize departments, punctuation, or job titles.
    if not (any(not any(key(s) in key(p)for p in prior) for s in units)
            or any(_WEAK.search(p) or p.count("(")!=p.count(")") for p in prior)):
        return
    if any(not any(key(p) in key(s) or key(s)in key(p) for s in units)
           and _CJK.search(p) and good(p) and key(p) in key(" ".join(t.text for t in samples)) and not any(key(p)[:6] in key(s) for s in units) for p in prior):
        return
    yield Offer(RULES[0],{"affiliations":units},[(1,samples)],[(1,s)for s in units],
                "ordered_affiliation_in_author_notes",dict(positions=groups))


def _en_line(s):
    s=_PHONE.split(s)[0].strip(" ,;.")
    s=re.sub(r"(?i)\s+(?:1st|Corresponding)\s+author\s*;?\s*$","",s).rstrip(" .")
    s=re.sub(r"(?i)^first author & corresponding author,\s*","",s)
    s=_CONTACT.sub("",s,count=1)
    s=re.sub(r"(?i)^(?:A[n]? )?(?:(?:Assistant|Associate|Visiting|Research) )?(?:Professor(?: of)?|Lecturer|Researcher|Director|Assistant Dean|Teacher|Head of|Doctoral Program)\s*,?\s*","",s)
    s=re.sub(r"(?i)^(?:Regional program Manager of [^,]+|Doctoral Philosophy of [^,]+),\s*","",s)
    if not (good(s) and _INST.search(s) and not re.search(r"[가-힣]|(?i:\b(?:paper|thesis|research grant|dissertation|presented|supported|acknowledge)\b)",s)):
        return
    return s


def _english(meta,art,rows,prior):
    groups=[];tail=[]
    for mark,s,band in _entries(rows):
        if band[0].baseline<.52*art.pdf[0].rect.height or not (_INST.search(s) or 'CEO('in s):
            continue
        if not (_CONTACT.match(s) or _CONTACT.search(s) or ("@"in s and mark.startswith("*"))
                or re.match(r"(?:Ministry of|Doctoral Philosophy of)",s)):
            continue
        word=_en_line(s)
        ceo=re.search(r"\bCEO\(([^()@]+)\)",s)
        if ceo and good(ceo[1]):word=ceo[1]
        if not word:
            return
        groups.append(word);tail+=band
    count=len(meta.get("authors") or [])
    if (not groups or len(groups)!=count and not (len(groups)>count and len(groups)==sum("@"in name.text for name in rows) and any(
            t.text.count(")")>=len(groups) and "·"in t.text for t in rows[:12]))):
        return
    values=ordered(groups)
    if (not any(any(letters(p)in letters(t) or (re.search(r"/\s*(?:Dep|Dept|Depart)$",p) and letters(p.split("/")[0]) in letters(t)) for t in groups)for p in prior)
            and not any(_CONTACT.search(p)for p in prior)):
        return
    if all(any(key(t) in key(p)for p in prior)for t in values) and not any(
            _CONTACT.search(p) or len(key(p))>100 for p in prior):
        return
    if any(key(p) and not any(key(p)in key(t) or key(t) in key(p) for t in groups)
           and _INST.search(p) and good(p) and key(p) not in key(" ".join(r.text for r in tail))
           and not re.search(r"(?:\d+|/ Dep)$",p)for p in prior):
        return
    yield Offer(RULES[1],{"affiliations":values},[(1,tail)],[(1,s)for s in values],
                "wrapped_credit_line",dict(positions=groups))


def _bios(meta,art,rows,prior):
    if not any(re.search(r"©|ⓒ|(?i:\breview\b|\bjournal\b)",s) for s in prior):
        return
    start=None
    end=None
    for i,r in enumerate(rows):
        if (re.search(r"^\d+\s+[A-Z]",r.text) and r.baseline>.45*art.pdf[0].rect.height
                and re.search("(?i)student|lecturer|professor|manager|director|MBA",r.text)):
            start=i
        if start is not None and "@" in r.text:
            end=i
    if start is None or not end or end<=start:
        return
    band=rows[start:end+1]
    text=re.sub(r"^\d+ +",""," ".join(t.text for t in band))
    groups=[]
    names=[]
    for s in re.split(r"\s*\((?:[Ee]-?mail\s*:?\s*)?[\w@.+-]+@[\w.+-]+\)",text)[:-1]:
        s=re.sub(r"\s*\(Corresponding Author\)","",s,flags=re.I).strip(" .,")
        match=re.fullmatch(r"(.{4,60}?)(?:,? is (?:an? )?|, (?:an? )?)(.+)",s)
        if not match:
            return
        who,position=match.groups()
        if not (re.fullmatch(r"[A-Za-zÀ-ž ,.'’-]+",who) and re.search(
                r"(?i)student|professor|lecturer|MBA|director|manager|chair",position)):
            return
        m=re.split(r"(?i)\s+at (?:the )?|^(?:student of |(?:associate )?professor in )|,\s+",position,maxsplit=1)
        if len(m)!=2:
            return
        inst=m[1].strip()
        if not good(inst) or not _INST.search(inst) or re.search(r"(?i)\b(?:student|lecturer|professor|manager|MBA)\b",inst):
            return
        groups.append(inst);names.append(who)
    if not (2<=len(groups)==len(meta.get("authors")or[]) and len(groups)==text.count("@")):
        return
    values=ordered(groups)
    yield Offer(RULES[2],{"affiliations":values},[(1,band)],[(1,s)for s in values],
                "copyright_instead_of_author_institutions",dict(names=names,positions=groups))


def _single(meta,art,rows,prior):
    if not 1<=len(meta.get("authors",[]))<=4:
        return
    names=[key(p.get("name"))for p in meta["authors"]]
    parts=[];notes=[];labels=[]
    for r in rows:
        m=_MARK.fullmatch(r.text)
        if not m or m[1][0]not in "*†":
            continue
        t=m[2].replace("\u200c","").strip()
        if re.search(r",\s*[가-힣]{2,10}\s+[가-힣]$",t):
            continue
        if not t or _TITLE.search(t) or _CRED.match(t) and "@"in t and len(names)>1:
            continue
        t=re.split(r"\.\s*\d+\)",t)[0]
        t=_CRED.sub("",t)
        t=_PHONE.split(t)[0].strip(" ,.;")
        if not _CJK.search(t) or re.search(r"\d{4}|[|:：]|저자",t) or len(t)>92:
            continue
        if not (_KPOST.search(t) or re.search("센터장|목사|세무사|변호사",t)):
            continue
        if any(t.startswith(p) for p in names if p):
            continue
        if re.search(r"(?:법학박사\s*과정|외래)$",t):
            # A wrapped biographical note may list several positions.
            if "담임목사" not in t:
                continue
            fields=[]
            for piece in t.split(","):
                part=re.sub(r"\s+(?:담임목사|석·박사|겸임교수|발행인|법학박사\s*과정)$","",piece.strip())
                if part!=piece.strip() and good(part):
                    fields.append(part)
        else:
            fields=_ko_line(t)
        if fields and all(good(v)for v in fields):
            parts.extend(fields);notes.append(r);labels.append(m[1])
    if not parts or len(notes)!=len(names):
        return
    values=ordered(parts)
    raw=" ".join(v.text for v in notes)
    old=[key(p) for p in prior];new=[key(v) for v in values]
    if set(old)==set(new):
        return
    clipped=any(x in y and x!=y and len(x)>2 for x in old for y in new)
    partial=any(p.endswith((" 연구"," 지원"," 학술연구"," 산학중점"," 산학협력중점"," 객원강의"," 외래","/"," 전임"," HK연구"))
                or p.count("(")!=p.count(")") for p in prior)
    tail_interrupt=any(_WEAK.search(p) or re.search(r"(?:에서|관련|대학의|자료|^I\.|연구를|발표|세미나|\s관한\s|의\s[가-힣]{3,}$|학회$|도서관$|재단$)",p)
                       for p in prior)
    if not (clipped or partial or tail_interrupt or any(re.search(r"^I+\.|[가-힣]인\s",v)for v in prior) or
            len(new)>len(old) and all(any(a in b for b in new)for a in old)):
        return
    # Do not discard other strong units already present in a clean byline.
    if any(_CJK.search(p) and good(p) and key(p)not in key(raw)
           and not any(v in key(p) for v in new) and not tail_interrupt and not re.search(r"^I+\.|[가-힣]인\s",p)for p in prior):
        return
    if any(key(p) in key(v.text) and _CJK.search(p) and not re.search(r"^I+\.",p) and not any(key(p) in t or t in key(p) for t in new)
           for p in prior for v in rows[:10] if v.baseline<art.pdf[0].rect.height*.48):
        return
    rule=RULES[4] if len(values)>1 else RULES[3]
    yield Offer(rule,{"affiliations":values},[(1,notes)],[(1,v)for v in values],
                "unit_in_signed_author_note",dict(markers=labels))


def _brackets(meta,art,rows,prior):
    # A contributor tag is not a lost legal form or a department in parentheses.
    if any(re.match(r"^\(?(?:제1저자|주저자|교신저자|공동저자)\)",s)for s in prior):
        return
    def printed(s, row):
        return s in row.text or (s.startswith("(") and
                re.sub(r"\s+", "", s) in re.sub(r"\s+", "", row.text))

    def fixed(s):
        if (s and re.match(r"^[가-힣]{2,6}\)",s) and "(" not in s and _CJK.search(s)
                and s.count(")") == 1 and any(printed("("+s,t) for t in rows)
                and any("("+s in u.get("main_text","") for u in art.units(1))):
            return "("+s
        if (not s or s.count("(")!=s.count(")")+1 or "저자" in s or ":" in s
                or re.search(r"\([A-Za-z][.]",s)):
            return s
        if any(s+")"in t.text for t in rows):
            return s+")"
        return s
    changes={}
    new=[fixed(s)for s in prior]
    if prior!=new:
        changes["affiliations"]=new
    people=deepcopy(meta.get("authors")or[])
    repaired=[]
    for p in people:
        a=p.get("affiliation")
        if isinstance(a,str)and fixed(a)!=a:
            p["affiliation"]=fixed(a);repaired.append(fixed(a))
    if repaired:
        changes["authors"]=people
    if not changes:
        return
    terms=ordered([x for x,y in zip(new,prior)if x!=y]+repaired)
    proof=[v for v in rows if any(printed(s,v) for s in terms)]
    yield Offer(RULES[5],changes,[(1,proof)],[(1,s)for s in terms],
                "unclosed_institution_parenthesis",dict(printed=terms))


def _under_name(meta,art,rows,prior):
    if len(meta.get("authors",[]))!=1 or len(prior)!=1:
        return
    name=key(meta["authors"][0].get("name"))
    for i,v in enumerate(rows[:16]):
        t=re.sub(r"^(\d+\))|(\*+|\d+\))$","",v.text)
        if key(t)!=name or not i or i+1>=len(rows):
            continue
        r=rows[i+1]
        if not (r.size<=v.size and 0<r.baseline-v.baseline<3*v.size and _CJK.search(r.text)):
            continue
        m=re.fullmatch(r"(.+?)\s+(?:전임\s*강사|대표|교수|강사|박사)(?:,\s*법학박사,\s*변호사)?",r.text)
        if m and good(m[1]) and (key(prior[0])in key(m[1]) or prior[0].endswith(" 전임")
                                 or not _CJK.search(prior[0]) and not _INST.search(prior[0])):
            if key(prior[0])!=key(m[1]):
                yield Offer(RULES[9],{"affiliations":[m[1]]},[(1,[v,r])],[(1,m[1])],
                            "bounded_byline_appointment",dict(role_line=r.text))
                return


def proposals(meta,art):
    prior=_units(meta)
    if not prior or not art.count or meta.get("abstain"):
        return
    rows=art.lines(1)
    for method in (_contacts,_english,_bios,_appointments,_single,_roles,_sidebar,_continued,_brackets,_under_name,_leaf):
        yield from method(meta,art,rows,prior)


def _roles(meta,art,rows,prior):
    count=len(meta.get("authors") or [])
    if count<3 or not any(re.search(r"(?:제1|공동|교신)저자",s)for s in prior):
        return
    credits={};band=[]
    for i,v in enumerate(rows):
        m=re.fullmatch(r"(\*{1,9})\s*(.*)",v.text)
        if not m or i+1>=len(rows):
            continue
        t=m[2]or rows[i+1].text
        if not re.search(r"\((제1|공동|교신)저자\)$",t):
            continue
        vals=_ko_line(t)
        if len(vals)!=1 or m[1]in credits:
            return
        credits[m[1]]=vals[0]
        band.append(v if m[2]else rows[i+1])
    for r in rows[:16]:
        slots=re.findall(r"([가-힣]{2,4})(\*+)",r.text)
        if len(slots)!=count or {t[1]for t in slots}!=credits.keys() or len(credits)<2:
            continue
        values=ordered(credits[mk] for _,mk in slots)
        yield Offer(RULES[7],{"affiliations":values},[(1,[r]+band)],[(1,x)for x in values],
                    "marked_role_notes",dict(positions=credits))


def _sidebar(meta,art,rows,prior):
    if not any(re.search("[가-힣]",s)for s in prior):
        return
    extra=[p.get("affiliation") for p in meta.get("authors",[]) if p.get("affiliation")]
    parts=ordered(s for s in prior+extra if _INST.search(s))
    if not parts:
        return
    page=art.pdf[0]
    # A narrow, smaller type column to the right of a separate English title.
    side=[r for r in rows if r.box[0]>.61*page.rect.width and r.baseline<.77*page.rect.height]
    for i,r in enumerate(side):
        if not re.match(r"^Departments? of ",r.text) or not i or r.size>=side[i-1].size:
            continue
        group=[]
        for u in side[i:]:
            if (abs(u.size-r.size)>.32 or abs(u.box[0]-r.box[0])>2*r.size
                    or group and u.baseline-group[-1].baseline>2.1*r.size or re.match(
                        r"(?i)(?:Correspond|E-mail|Received|Tel|Fax|Abstract|Purpose)",u.text)):
                break
            group.append(u)
        text=" ".join(u.text for u in group)
        if (len(group)<2 or not all(key(s)in key(text)for s in parts)
                or not re.search(r"\b(?:University|College|Hospital)\b",text)
                or not re.search(r", [A-Z][a-z]+$",text)):
            continue
        full=re.split(r",\s*\d+(?=Department)",text)
        if not all(good(s)and "Department" in s for s in full):
            continue
        if not any(all(key(s)!=key(t) for t in full)for s in parts):
            continue
        new=[s for s in prior if s not in parts]
        if len(full)>1:
            for u in rows[:12]:
                if not any(key(t)in key(u.text) for t in new):
                    continue
                entries=re.split(r",\s*\d+(?=[가-힣])",u.text)
                if len(entries)==len(full) and all(_CJK.search(x) and good(x) for x in entries):
                    group=[u]+group;new=entries
                    break
        changes={"affiliations":ordered(new+full)}
        if extra:
            people=deepcopy(meta["authors"])
            for p in people:
                if not p.get("affiliation"):
                    continue
                hit=[t for t in full if key(p["affiliation"])in key(t)]
                if len(hit)!=1:
                    return
                p["affiliation"]=hit[0]
            changes["authors"]=people
        yield Offer(RULES[6],changes,[(1,group)],[(1,x.text) for x in group if len(key(x.text))>=4],
                    "side_column_across_lines",dict(full=full))
        return


def _continued(meta,art,rows,prior):
    if len(meta.get("authors")or[])!=1 or art.count<2 or len(prior)!=1 or not rows:
        return
    if not re.match(r"^\*\s*(?:이 글|이 논문|본 논문)",rows[-1].text):
        return
    byline=next((v for v in rows[:12]if v.text.endswith("**") and
                 key(v.text)==key(meta["authors"][0].get("name"))),None)
    if not byline:
        return
    for t in art.lines(2):
        if not t.text.startswith("**") or t.baseline<art.pdf[1].rect.height*.51:
            continue
        names=[]
        for v in t.text[2:].split(","):
            m=re.fullmatch(r"(.+?(?:대|대학교|교회|학회))\s*(?:명예교수|교수|목사|장)",v.strip())
            if m and good(m[1]):
                names.append(m[1])
        if len(names)>=2:
            yield Offer(RULES[10],{"affiliations":names},[(1,[byline]),(2,[t])],[(2,x)for x in names],
                        "continued_credit_on_next_page",dict(mark="**"))
        return


def _leaf(meta,art,rows,prior):
    # The short issue cover names the publishers. Look for a signed article credit inside.
    sections={"서평","특별기고","기고","칼럼","권두언","논문"}
    if (not 4<=len(rows)<14 or not any(key(t.text)in sections for t in rows)
            or not all(any(key(x)==key(t.text) for t in rows) for x in prior)
            or not any("호" in t.text and "년" in t.text for t in rows)):
        return
    for n in range(2,min(4,art.count)+1):
        rr=art.lines(n)
        if not any(key(t.text) in sections for t in rr[:4]):
            continue
        for i,r in enumerate(rr[:10]):
            m=re.fullmatch(r"([가-힣]{2,4})(\*+)",r.text)
            if not m or not any(v.size>=1.13*r.size for v in rr[:i]):
                continue
            notes=[t for t in rr[i+1:] if re.fullmatch(re.escape(m[2])+r"\s*[^*]+",t.text)]
            if len(notes)!=1:
                continue
            t=notes[0]
            match=re.fullmatch(r"\*+\s*(.+?(?:학과|학부|대학교|대학원|연구소))\s*(?:강사|교수|(?:석사|박사)(?:과정|수료))\.?",t.text)
            if not match or not good(match[1]):
                continue
            yield Offer(RULES[8],{"affiliations":[match[1]]},[(1,rows),(n,[r,t])],
                        [(n,m[1]),(n,match[1])],"publisher_on_cover_instead_of_credit",
                        dict(name=m[1],marker=m[2],page=n))
            return


def _appointments(meta,art,rows,prior):
    if len(meta.get("authors")or[])!=1 or len(prior)!=1:
        return
    for mark,t,band in _entries(rows):
        if (not mark.startswith("*") or _TITLE.search(t) or "," not in t or "@" in t
                or not re.search(r"(?:연구원|교수|목사)\s*,",t)
                or not re.search(r"(?:석사|박사)(?:수료|과정)?\.?$",t)
                or len(band)>3 or not key(prior[0])in key(t)):
            continue
        s=re.sub(r"([가-힣])\s(?=[가-힣]·)",r"\1",t)
        units=_ko_line(s)
        if len(units)<2 and not (len(units)==1 and "연구원," in t and "," in prior[0] and prior[0].endswith("학")):
            continue
        if not units:
            continue
        yield Offer(RULES[11],{"affiliations":ordered(units)},[(1,band)],[(1,p)for p in units],
                    "other_appointments_in_same_note",dict(note=t))
        return

