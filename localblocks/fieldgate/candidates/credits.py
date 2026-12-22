"""Byline lanes and constrained author → unit sets. Adapted from V2's
propose.py / structure.py. Only worker-local rows and unified OCR are accepted."""

import re
import unicodedata
from collections import Counter, defaultdict

from .core import (
    Group,
    distinct,
    flat,
    norm,
    seq,
)
from .index import HEAD
from .rosters import english_list, numeric


# Legacy lexicon, kept here so deployment does not import a training project.
def role_unit(v):
    return bool(
        re.search(
            r"(?i)대학교|대학원|대학|연구소|연구원|학과|학부|센터|학교|공단|생태원|조사팀|협회|병원|도서관|경찰청|경찰서|협력단|은행|진흥원|테크노파크|유산원|연합회|교육원|재단|university|institute|department|college|school|hospital",
            v,
        )
    )


def name_ok(t, en):
    if (
        not t
        or role_unit(t)
        or re.search(
            r"(?i)교수|연구|교신|논문|교사|박사|수료|설문|제목|목차|키워드|제\d|초록|주제|인식|대상|저자|이론|전공|학회|교육|의한|위한|위해|abstract|keyword|journals?|united|medical|abstracts?|study|effect|problem|education|based|using|through|towards|korea|design|development|analysis|the | of | in | on |professor|doctoral|Ph\.?\s*D\.?|University|college|department",
            t,
        )
    ):
        return False
    if en:
        return bool(
            re.fullmatch(r"[A-Z][A-Za-z.,'’ ––-]{2,55}", t) and len(re.findall(r"[A-Za-z]+", t)) in (2, 3, 4, 5)
        )
    return bool(re.fullmatch("[가-힣]{2,4}", re.sub(r"\s+", "", t)))


roles = (
    r"(?:제\s*1\s*저자|주저자|교신저자|공동저자|단독저자|대표저자|공저자|수석저자|제1자|제1저자 및 교신저자)"
)
jobs = r"(?:경위|경사|경감|경정|센터장|원장|주임교수|초빙강의\s*교수|박사과정생|전문위원|학생장교|부연구위원|초빙연구위원|재학생|연구보조원|HK연구교수|선임연구\s*위원|총장|교사|학술연구교수|준교수|석사연구원|기록연구사|학사과정|데이터 엔지니어|연구교수|초빙교수|겸임교수|계약교수|조교수|부교수|정교수|명예교수|객원교수|특임교수|교수|선임연구원|책임연구원|공동연구원|전임연구원|박사후\s*연구원|수석연구원|선임\s*연구위원|초청정책연구\s*위원|연구\s*위원|박사수료|석박통합과정|석박사통합과정|(?:석사|박사|학부)\s*(?:과정|재학|수료)|강사|소장|부장|과장|대학원생|학부생|학생|강의전담교수|전임강사|작업치료사|기록물관리전문요원|IT전문위원회?|메타버스 리더|매니저|중령|소령|팀장|근무|대표|(?:C4I )?\S{0,12}(?:대대장|교관|담당)|연구원)"


def units(s, names):
    s = re.sub(r"</?(?:sup|sub|em|b|i)>", "", s, flags=re.I)
    s = re.sub(r"센터장/\s*교수", "센터장", s)
    s = re.split(r"(?:\(?\b[\w.+-]+@|/前|(?i:e-?mail)|https?://)", s)[0].strip(" ,.|")
    if re.search(
        r"조성비|연구하였|학술연구|재원으로|지원받|연구비|지원.*받|이 [글논]|본 [논연]|투고|이루어|심사|수정|고마움|게재|학술대회|수행|발표|감사|접수|연구는|논문은|보고서|지원사업|본고|www\.|<table|용역",
        s,
    ):
        return []
    s = re.sub(r"^([*†‡•●①②③④\-¹²³⁴⁵⁶⁷⁸⁹\d. )]+)?(?:전 |前 )?", "", s)
    for name in names:
        if s.startswith(name + "."):
            s = s[len(name) + 1 :].strip()
    out = []
    for t in re.split(r"[,;┃│|⋅∙•]|(?<=총장)\. | / |–(?=[가-힣]{2,}대)", s):
        t = re.sub(r"^\s*(?:\(?" + roles + r"\)?\s*)+", "", t).strip(" ,·*.")
        t = re.sub(r"\s*\((?:" + roles + "|파견)\\)$", "", t)
        if t.endswith(" 연구"):
            t = t[:-3].rstrip()
        t = re.sub(
            r"(?<=경찰서)경위$|(?<=과)장$|(?<=협력단)기록물관리전문요원$|(?<=은행)기록물관리전문요원$", "", t
        )
        if not t or re.search(r"(?:학사|석사|박사|졸업|전직|前|박사수료)$|Ph\.?D|학위취득", t, re.I):
            continue
        if t.endswith(" 수료") and re.search("박사|석사", t):
            continue
        for it in range(2):
            t = re.sub(r"\s+" + jobs + r"(?:\s*\([^)]*\))?$", "", t)
        t = re.sub(r"(?<=학)(?:박사|석사)과정$", "", t)
        t = re.sub(r"\s+복수학위$|(?<=연구소)장$|(?<=센터)장$|(?<=팀)장$", "", t).strip(" .")
        if (
            re.fullmatch(jobs, t)
            or not 2 <= len(norm(t)) <= 50
            or re.search(r"[@;:!?]|[가-힣]다\.|저자|연구과제|학회지|20\d\d|[\u0600-\u06ff\ufffd]", t)
        ):
            continue
        if not (
            role_unit(t)
            or re.search(
                r"연구실$|시스템$|^주식회사|^\S+캠프$|[가-힣](?:대|군|부|시|청|\S+과|진흥원|관리원|관리단|시스템|학과|학부|전공|과정|연구단|연구팀|세무학|공학|기술원|공사)$|^(?:[A-Z]{3,9}|[㈜(]주?\)?\s*[가-힣]{2,}|[가-힣]+소프트)$",
                t,
            )
        ):
            continue
        out.append(t)
    return distinct(out)


person = re.compile(r"([가-힣](?:\s?[가-힣]){1,3})\s*\(([A-Za-z][A-Za-z,.\- ]{2,39})\)\s*([¹²³⁴⁵⁶⁷⁸⁹]?)")

KO_MARK = re.compile(r"([가-힣](?:\s?[가-힣]){1,3})\s*(?:\(" + roles + r"\))?\s*(\*{1,10}|[†‡●•]+)")
NOTE = re.compile(r"^\s*(\*{1,10}|[¹²³⁴⁵⁶⁷⁸⁹]|[†‡•●-]+)\s*(.*)")
CREDENTIAL = re.compile(
    r"^(?:(?:Student|[BMD]\.?(?:H\.?)?(?:S\.?)?(?:Sc|A)?\.?|Ph\.?\s*D\.?|O\.?T\.?(?:\s*\(R\)|R\.)?(?:/L\.?)?|S\.?W\.?|P\.?T\.?|M\.?S\.?W\.?)\s*,\s*)+",
    re.I,
)
ROLE = re.compile(
    r"(?i)^(?:(?:assistant|associate|visiting|adjunct|full) )?(?:professor|lecturer|researcher),\s*"
)
AST = re.compile(r"\\?\$\s*\^?\s*\{([^{}]{1,11})\}\s*\$|<sup>(.*?)</sup>", re.I)
ORG = re.compile(r"(?i)university|department|studies|college|institute|academy|school|hospital|laboratory")


def tidy(s):
    return AST.sub(lambda m: m[1] or m[2], s.replace("＊", "*").replace("\x01", " ")).strip(" #\t")


def symbol(s):
    if s and s in "¹²³⁴⁵⁶⁷⁸⁹":
        return str(unicodedata.digit(s))
    return s.replace("●", "•")


def stream(ix, p, ch):
    """Only attributions near the title and foot of a page, once per lane."""
    for b in ix.lanes.get(p, {}).get(ch, ()):
        if p == 1 and b.uid in ix.parts and (b.role in ("Footnote", "Page-footer") or b.box[3] - b.y > 0.16):
            for member in ix.members(b.uid):
                if member.channel != ch or not 0.06 <= member.y <= 0.99 or len(member.text) > 255:
                    continue
                if member.y > 0.6 and (
                    member.role in ("Footnote", "Page-footer") or re.search(r"[*┃@¹²³•●]", member.text)
                ):
                    yield tidy(member.text), member.span(), member.y
            if b.role in ("Footnote", "Page-footer") and b.y < 0.6:
                continue
        if b.y < 0.045 or 0.54 < b.y < 0.6 or (b.y > 0.55 and p != 1):
            continue
        if len(b.text) > 1050 and b.role != "Footnote":
            continue
        if len(b.text) > 420 and not any(x in b.text for x in ("@", "*", "┃", "¹", "|", "•", "●")):
            continue
        i = 0
        for raw in b.text[:1200].splitlines(True):
            if len(raw) < 325 and raw.strip():
                yield tidy(raw.strip()), b.span(i, i + len(raw.rstrip("\r\n"))), b.y
            i += len(raw)


def korean(z):
    g = z.groups["AUTHOR"]
    names = z.base["AUTHOR"]
    keys = set(map(norm, names))
    z.lanes = {}
    for p in sorted({1, *[a.get("page") or 1 for a in z.meta.get("authors") or [] if isinstance(a, dict)]}):
        if p not in z.ix.by_page:
            continue
        for ch in ("pdf", "dots", "paddle", "mineru"):
            lines = list(stream(z.ix, p, ch))
            z.lanes[p, ch] = lines
            for t, s, y in lines:
                if y > 0.5 or len(t) > 185 or "@" in t:
                    continue
                if "*" in t or "†" in t:
                    marked = [norm(m[1]) for m in KO_MARK.finditer(t)]
                    if (
                        marked
                        and all(name_ok(v, False) for v in marked)
                        and (
                            keys <= set(marked)
                            or "".join(map(norm, names)) == "".join(marked)
                            or (
                                len(marked) >= 2
                                and set(marked) <= keys
                                and len(marked) < len(keys)
                                and not t.startswith("*")
                            )
                        )
                    ):
                        g.offer(marked, "printed_byline", 93, [s], features={"markers": len(marked)})
                if (
                    len(t) <= 85
                    and re.search(r"[·ㆍ,⋅․･•]", t)
                    and not re.search("[a-zA-Z가-힣]{5}|교수|대학|학회|년|목차|주제어", t)
                ):
                    v = [norm(u) for u in re.split("[·ㆍ,⋅․･•]", t) if norm(u)]
                    if (
                        len(v) >= 2
                        and all(name_ok(q, False) for q in v)
                        and keys
                        and keys.intersection(v)
                        and (len(v) >= len(names) or "".join(v) == "".join(map(norm, names)))
                    ):
                        g.offer(v, "byline_separator", 83, [s])
            pairs = [
                (norm(m[1]), m[2].strip(), s)
                for t, s, y in lines
                if 0.07 < y < 0.49 and len(t) < 230
                for m in person.finditer(t)
                if name_ok(m[2].strip(), True)
            ]
            if pairs and (keys <= set(p[0] for p in pairs) or len(pairs) == len(names) and len(pairs) >= 2):
                g.offer(distinct([r[0] for r in pairs]), "paired_byline", 92, [r[2] for r in pairs])
                z.pairs.append(pairs)
    numeric(z)
    numbered_panel(z)
    roster_sections(z)
    facing_byline(z)
    alternative_name(z)
    if len(names) > 1 and any(role_unit(v) for v in names):
        clean = [n for n in names if not role_unit(n)]
        if clean:
            g.offer(clean, "remove_job", 63)


def marked_names(line):
    """Accept suffix marks. Markdown italics and book titles are not bylines."""
    if "*" not in line or line.startswith("*"):
        return
    start = 0
    for m in re.finditer(r"\*+", line):
        rest = line[m.end() :].lstrip()
        if rest and rest[0] not in ",;·•･ㆍ․(&":
            return
        part = line[start : m.start()].strip(" ,;·•･ㆍ․")
        name = CREDENTIAL.sub("", part).strip(" ,")
        if (
            not name_ok(name, True)
            or "." in name
            or re.search(r"(?:^|\s)(and|of|between|in|on|the|with|for)(?:\s|$)|['’]s\b", name, re.I)
        ):
            return
        yield name
        start = m.end()


def english(z):
    g = z.groups["AUTHOR_EN"]
    count = max([len(z.base["AUTHOR"])] + [len(c.value()) for c in z.groups["AUTHOR"].choices])
    paired_counts = {
        len(c.value())
        for c in z.groups["AUTHOR"].choices
        if any(m in c.methods for m in ("role_roster", "byline_columns", "printed_byline", "byline_separator"))
    }
    clean_count = next((len(c.value()) for c in z.groups["AUTHOR"].choices if "remove_job" in c.methods), 0)
    if len(paired_counts) == 1:
        count = next(iter(paired_counts))
    elif clean_count:
        count = clean_count
    parallel_authors(z, count)
    for pairs in z.pairs:
        g.offer(distinct([r[1] for r in pairs]), "paired_byline", 93, [r[2] for r in pairs])
    pages = set(z.ix.captions) | {1}
    for f in ("title_en", "abstract_en"):
        if isinstance(q := z.meta.get(f), dict) and q.get("page"):
            pages.add(q["page"])
    for p in sorted(pages):
        if p not in z.ix.by_page:
            continue
        old_byline = z.base["AUTHOR_EN"]
        if not old_byline or any(not name_ok(n, True) or re.search(r"(?i)^dr\.", n) for n in old_byline):
            roman_frames(z, p, g, count)
        if p in z.ix.captions and len(old_byline) <= 1:
            stacked_credits(z, p, g)
        if not old_byline:
            if p == 1:
                english_list(z, p, g)
        for ch in ("pdf", "dots", "paddle", "mineru"):
            lines = z.lanes.get((p, ch))
            if lines is None:
                lines = list(stream(z.ix, p, ch))
            marked = []
            titles = []
            linked = []
            for j, (s, b, y) in enumerate(lines):
                if y > 0.51 or len(s) > 312 or re.search(r"[가-힣@]", s) or not re.search("[A-Z]", s):
                    continue
                s = re.sub(r"(?i)\(\s*corresponding author\s*\)", "", s).strip()
                if "*" in s and re.match(r"^\d{1,2}\)[A-Z]", s):
                    s = re.sub(r"^\d{1,2}\)", "", s)
                if "*" in s and b.src.role not in ("Section-header", "Page-header", "Footnote"):
                    marked.extend((val, b) for val in marked_names(s))
                if ROLE.match(s) or re.search(r"(?i)\((?:lecturer|professor|researcher)[,)]", s):
                    v = ROLE.sub("", s.split("(")[0]).strip()
                    if name_ok(v, True):
                        titles.append((v, b))
                # A byline printed in a title/affiliation block may occupy only its last line.
                parts = re.split(r"\s*[|┃│]\s*|\s+I\s+(?=The\s|[A-Z][a-z]+ University)", s, maxsplit=1)
                if len(parts) == 2 and ORG.search(parts[1]):
                    val = [u.strip() for u in re.split(r"\s*(?:[·•&;]| and )\s*", parts[0])]
                    if all(name_ok(v, True) for v in val):
                        titles.extend((v, b) for v in val)
                        linked.extend((v, parts[1], b) for v in val)
                paren = re.match(r"^([A-Z][A-Za-z.,'’ –-]{2,55})\s*\(([^()]+)\)\s*[*†‡]*$", s)
                if paren and ORG.search(paren[2]) and name_ok(paren[1].strip(), True):
                    v = paren[1].strip()
                    titles.append((v, b))
                    linked.append((v, paren[2], b))
                if (
                    count == 1
                    and name_ok(s, True)
                    and ("," in s or "-" in s)
                    and any(ORG.search(q[0]) for q in lines[j + 1 : j + 3])
                ):
                    titles.append((s, b))
                if (
                    (" and " in s or "·" in s or " & " in s)
                    and count >= 2
                    and b.src.role not in ("Section-header", "Page-header", "Footnote")
                    and (
                        any(ORG.search(q[0]) for q in lines[j + 1 : j + 3])
                        or any(norm(n) in norm(s) for n in z.base["AUTHOR_EN"])
                    )
                ):
                    names = re.split(r"\s*(?: and |·| & )\s*", s)
                    if len(names) == count and all(name_ok(n, True) for n in names):
                        titles.extend((n, b) for n in names)
            for group, method in ((marked, "credit_stars"), (titles, "roman_byline")):
                if not group:
                    continue
                names = distinct([v for v, _ in group])
                if (count and len(names) != count) or len(names) > 24:
                    continue
                if not count and not linked and not marked:
                    continue
                if len(names) == 1 and any(
                    "roman_inline" in c.methods
                    and len(c.value()) > 1
                    and norm(names[0]) in {norm(n) for n in c.value()}
                    for c in g.choices
                ):
                    continue
                if any(
                    re.search(r"(?i)\babstrac\b|\buniversit\b|doctorate|master[’\x27]s|course\b|degree\b", v)
                    for v in names
                ):
                    continue
                known = z.base["AUTHOR_EN"]
                if known and all(name_ok(v, True) for v in known) and not linked:
                    shared = set(norm(t) for v in known for t in v.split() if len(norm(t)) > 1)
                    if not any(norm(t) in shared for s in names for t in s.split()):
                        continue
                g.offer(
                    names,
                    method,
                    94 if marked is group else 91,
                    [b.src.find(v) for v, b in group],
                    features={
                        "byline_count": count,
                        "marks": int(group is marked),
                        "paired_unit": int(bool(linked)),
                    },
                )
                if linked:
                    z.english_units.extend(linked)
    for t in z.base["AUTHOR_EN"]:
        if role_unit(t):
            shorter = [v for v in z.base["AUTHOR_EN"] if name_ok(v, True)]
            if shorter:
                g.offer(shorter, "remove_job", 65)


def _parse(lines, names):
    keys = {norm(s) for s in names}
    marks = defaultdict(list)
    notes = []
    inline = []
    all_names = []
    for j, (t, b, y) in enumerate(lines):
        if len(t) > 270 or not t:
            continue
        if 0.06 < y < 0.54 and len(t) < 240:
            if re.search(r"[＊*†‡•●]", t):
                for m in KO_MARK.finditer(t):
                    k = norm(m[1])
                    if k in keys:
                        marks[symbol(m[2])].append((k, b))
            for m in person.finditer(t):
                k = norm(m[1])
                if k not in keys:
                    continue
                all_names.append(k)
                if m[3]:
                    marks[symbol(m[3])].append((k, b))
                rest = t[m.end() :]
                if re.search(r"[┃│|]", rest):
                    vs = units(re.split("[┃│|]", rest, maxsplit=1)[1], names)
                    if vs:
                        inline.append((k, vs, [b], "inline"))
            if len(names) == 1 and ("|" in t or "┃" in t) and t.startswith(names[0]) and "(" not in t:
                vs = units(re.split("[┃|]", t, maxsplit=1)[1], names)
                if vs:
                    inline.append((norm(names[0]), vs, [b], "inline"))
            if (
                len(names) == 1
                and re.fullmatch(r"\(?[가-힣]{2,16}(?:여대|대학교|대학)\)", t)
                and j
                and norm(lines[j - 1][0]) in keys
            ):
                inline.append((norm(names[0]), [t.strip("()")], [lines[j - 1][1], b], "adjacent"))
        if y < 0.1 or 0.52 < y < 0.62:
            continue
        m = NOTE.match(t)
        if (
            not m
            and y > 0.65
            and (b.src.role == "Footnote" or t.startswith("전 ") or re.search(r"\b(?:교수|강사|연구원)\s*$", t))
            and len(t) < 92
        ):
            m = re.match("()(.*)", t)
        if not m:
            continue
        marker = symbol(m[1])
        body = m[2].strip()
        if not body or (y < 0.53 and not marker.isdigit() and not role_unit(body)):
            continue
        if j + 1 < len(lines) and re.fullmatch(r"사과정|공 [석박]사과정", lines[j + 1][0]) and marker.isdigit():
            body += lines[j + 1][0]
        if marker and (
            a := re.match(
                r"(?i)^(?:first|corresponding|correspondence|co-?)\s*author[,:]\s*(.+?)(?:\s+\(?[\w.+-]+@|$)",
                body,
            )
        ):
            org = a[1].strip(" ,.")
            if (
                ORG.search(org)
                and 12 <= len(org) < 148
                and not re.search(r"(?i)grant|paper|degree|thesis|https?:|@", org)
            ):
                notes.append((marker, [org], b, body))
            continue
        if not re.search(r"@|" + jobs + r"|학교|연구소|연구원|센터|국방부", body):
            continue
        slot = re.match(r"^(?:" + roles + r")\s*[:：]\s*([가-힣]{2,4})\s+(.+)$", body)
        if slot and norm(slot[1]) in keys:
            body = slot[2]
        vs = units(body, names)
        if not vs or any(
            re.search(r"\*|지원|맥락에서|[가-힣]교수$|[가-힣]박사과정$|발현조건", v)
            or not re.search("[가-힣]", v)
            and not v.isupper()
            for v in vs
        ):
            continue
        notes.append((marker, vs, b, body))
    if inline and len({v[0] for v in inline}) == len(names):
        return inline, marks, set(), True
    note_marks = {m for m, *_ in notes if m}
    values_by_mark = defaultdict(set)
    for m, vs, *_ in notes:
        values_by_mark[m].add(tuple(map(norm, vs)))
    edges = []
    for m, vs, b, t in notes:
        targets = marks.get(m, []) if m and len(values_by_mark[m]) == 1 else []
        typ = "printed_mark"
        if not targets and len(names) == 1 and len(notes) == 1:
            targets = [
                (norm(names[0]), a)
                for s, a, y in lines
                if y < 0.52 and len(s) < 85 and norm(names[0]) in norm(s)
            ][:1]
            typ = "single_note"
        if not targets and re.match(r"^(?:제1저자|주저자)", t) and names:
            targets = [
                (norm(names[0]), a)
                for s, a, y in lines
                if y < 0.52 and len(s) < 85 and norm(names[0]) in norm(s)
            ][:1]
            typ = "first_role"
        if not targets:
            edges.append(("", vs, [b], "unmatched"))
        for k, src in targets:
            edges.append((k, vs, [src, b], typ))
    if (
        len(names) > 1
        and len(notes) == len(names)
        and len({tuple(map(norm, vs)) for _, vs, _, _ in notes}) == 1
    ):
        # Multiple explicit first/corresponding author notes, all naming the
        # same unit. No inference from a lone loose affiliation line.
        if all(re.search(r"제1저자|주저자|교신저자|공동저자", t) for *_, t in notes):
            head = next(
                (span for t, span, y in lines if y < 0.5 and all(norm(n) in norm(t) for n in names)), None
            )
            if head:
                edges = [(norm(n), vs, [head, s], "shared_notes") for n, (_, vs, s, _) in zip(names, notes)]
    return edges, marks, note_marks, False


def affiliations(z):
    g = z.groups["AFFILIATION"]
    prior = z.base["AFFILIATION"]
    names = z.base["AUTHOR"]
    for c in z.groups["AUTHOR"].choices:
        if (
            "numeric_roster" in c.methods
            or "repeated_panel" in c.methods
            or any(m in c.methods for m in ("printed_byline", "paired_byline"))
            and len(c.value()) >= len(names)
        ):
            names = c.value()
            break
    cases = []
    conflict = False
    matched_lanes = []
    disagree = []
    complete_maps = []
    for (p, ch), lines in z.lanes.items():
        if p != 1 and names and any((a.get("page") or 1) == 1 for a in z.meta.get("authors", ())):
            continue
        rows, marks, notes, inline = _parse(lines, names)
        if not rows:
            continue
        vals = distinct([x for _, vs, _, _ in rows for x in vs])
        if len(vals) > 2 * len(names) + 2:
            continue
        byline = {m for m in marks if "*" in m}
        foot = {m for m in notes if "*" in m}
        if len(names) > 1 and len(byline) == len(foot) == len(names) and byline != foot:
            disagree.append(ch)
            if ch != "pdf":
                continue
        if byline == foot and byline and {k for key in byline for k, _ in marks[key]} == set(map(norm, names)):
            matched_lanes.append(ch)
            complete_maps.append((ch, marks))
        cases.append((ch, rows, vals, inline, marks))
    conflict = "pdf" in disagree or (bool(disagree) and not matched_lanes)
    consensus = {}
    if not conflict and complete_maps:
        # Reuse complete OCR mark → person readings on a PDF row only
        # if that row's mark is explicit. Never align by array position.
        # Prefer a scheme that preserves all distinct printed markers.
        best = max(len(a) for _, a in complete_maps)
        complete_maps = [(ch, a) for ch, a in complete_maps if len(a) == best]
        for m in sorted(set.union(*(set(a) for _, a in complete_maps))):
            owners = {tuple(sorted({k for k, _ in a[m]})) for _, a in complete_maps if m in a}
            if len(owners) == 1:
                consensus[m] = next(a[m] for _, a in complete_maps if m in a)
    support = Counter(norm(v) for _, _, vals, _, _ in cases for v in vals)
    links = defaultdict(list)
    for ch, rows, vals, inline, marks in cases:
        complete = len({k for k, *_ in rows if k})
        agree = sum(support[norm(v)] for v in vals) / len(vals)
        if not (complete or inline or agree >= 2 or ch == "pdf" and len(names) == 1):
            continue
        score = (
            81
            + int(inline) * 9
            + min(4, complete)
            + 3.2 * (ch == "pdf")
            + 1.2 * (ch == "dots")
            + agree
            - 3 * any("?" in v for v in vals)
        )
        ids = [s for _, _, ss, _ in rows for s in ss]
        g.offer(
            vals,
            "inline_unit" if inline else "marked_unit",
            score,
            ids,
            features={"coverage": complete, "marker_conflict": int(conflict), "unit_agreement": agree},
        )
        if conflict and not inline:
            continue
        found = defaultdict(list)
        source = defaultdict(list)
        method = {}
        for k, vs, ss, via in rows:
            m = NOTE.match(tidy(ss[-1].text())) if ss and not inline else None
            mark = symbol(m[1]) if m else None
            if not k:
                if ch == "pdf" and mark in consensus and mark not in marks:
                    for name, origin in consensus[mark]:
                        found[name] += vs
                        source[name] += [origin, ss[-1]]
                        method[name] = "aligned_mark"
                continue
            if mark in consensus and k not in {who for who, _ in consensus[mark]}:
                continue
            found[k] += vs
            source[k] += ss
            method[k] = via
        for k, vs in found.items():
            links[k].append((distinct(vs), method[k], score, source[k]))
    parsed = [units(tidy(v), names) for v in prior]
    simple = distinct([q for group in parsed for q in group])
    if (
        simple
        and all(parsed)
        and all(v.count("(") == v.count(")") and not re.search(r"[{}$]|[0-9]{2,}|@", v) for v in simple)
    ):
        spans = []
        for v in simple:
            for lines in z.lanes.values():
                b = next(
                    (
                        s
                        for t, s, y in lines
                        if len(t) < 220
                        and norm(v) in norm(t)
                        and (y > 0.61 or "┃" in t or "*" in t or "@" in t)
                    ),
                    None,
                )
                if b:
                    spans.append(b.src.find(v))
                    break
        if not spans and g.choices:
            spans = g.choices[0].spans[:4]
        g.offer(simple, "job_boundary", 80, spans, features={"marker_conflict": int(conflict)})
        if len(simple) == len(names) == len(prior) == 1 and spans and not conflict:
            links[norm(names[0])].append((simple, "single_note", 75, spans))
    z.result.info["mark_conflict"] = conflict
    z.result.info["disagree_channels"] = disagree
    if z.english_units:
        z.result.info["parallel_units"] = distinct([v for _, v, _ in z.english_units])
        if not prior and not g.choices:
            g.offer(z.result.info["parallel_units"], "parallel_unit", 70, [s for _, _, s in z.english_units])
    parallel_units(z, names, g, links, prior, conflict)
    if hasattr(z, "numeric"):
        roster, table, heads, band = z.numeric
        cleaned = {}
        for marker, unit in table.items():
            parts = units(unit, names)
            cleaned[marker] = parts[0] if len(parts) == 1 else unit
        table = cleaned
        g.offer(distinct(table.values()), "numeric_units", 98, band, features={"markers": len(table)})
        if not conflict and [n for n, m in roster] == names:
            for n, ms in roster:
                # A leading unnumbered institution is an explicit slot only
                # when the other printed numbers form a complete matched table.
                # Collective authors have no implied personal appointment.
                personal = len(n) <= 4 and not n.endswith(("위원회", "연구단", "연구팀"))
                indices = ms or ((0,) if 0 in table and personal else ())
                if indices and all(i in table for i in indices):
                    links[norm(n)].append(
                        (distinct([table[i] for i in indices]), "numeric_link", 99, heads + band)
                    )
    if hasattr(z, "panel_name"):
        name, unit, proof = z.panel_name
        g.offer([unit], "repeated_panel", 93, proof)
        if not conflict and names == [name]:
            links[norm(name)].append(([unit], "adjacent", 92, proof))
    current_unit(z, names, g, links, conflict)
    z.links = links
    z.names = names


def relations(z):
    allowed = {norm(v) for c in z.groups["AFFILIATION"].choices for v in c.value()}
    raw = {norm(a.get("name")): a.get("affiliation") for a in z.meta.get("authors") or () if a.get("name")}
    for name in z.names:
        k = norm(name)
        rel = Group("AFFILIATION", "relation", name)
        rel.meta["conflict"] = z.result.info["mark_conflict"]
        rel.meta["origin"] = "meta.authors[].affiliation"
        if raw.get(k):
            vals = [flat(t) for t in seq(raw[k]) if flat(t)]
            if vals:
                proof = []
                row = next((a for a in z.meta.get("authors", ()) if norm(a.get("name")) == k), None)
                anchor = z.ix.anchor(row, name, 1)
                if anchor:
                    proof.append(anchor.find(name))
                for v in vals:
                    mark = norm(v)
                    if not mark:
                        continue
                    spot = next(
                        (b for b in z.ix.by_page.get(1, ()) if len(b.text) < 600 and mark in b.key), None
                    )
                    if spot:
                        proof.append(spot.find(v))
                rel.offer(vals, "keep", 10000, proof, features={"marker_conflict": int(rel.meta["conflict"])})
        for vals, via, score, ss in z.links.get(k, ()):
            if all(norm(v) in allowed for v in vals):
                rel.offer(
                    vals,
                    via,
                    score,
                    ss,
                    features={
                        "explicit": int(via in ("inline", "printed_mark", "numeric_link", "current_unit")),
                        "shared": int(len(z.names) > 1 and len(allowed) == 1),
                    },
                )
        z.result.local.append(rel)
        # A spelling alternative in a single physical byline occupies the
        # same author slot, not a new author or unconstrained cross-product.
        if len(z.names) == 1 and rel.choices and not rel.meta["conflict"]:
            rel.meta["same_slot_names"] = [
                c.value()[0]
                for c in z.groups["AUTHOR"].choices
                if "isolated_name" in c.methods and c.value()[0] != name
            ]


ROLE_NAME = re.compile(
    r"^\s*(?:제\s*1|주|공동|교신|대표)\s*저\s*자\s*[:：|]?\s*([가-힣](?:\s*[가-힣]){1,3})\s*[*†‡]*$"
)


def roster_sections(z):
    """Handle explicit byline islands, not arbitrary names from body text."""
    g = z.groups["AUTHOR"]
    base = z.base["AUTHOR"]
    known = {norm(u) for u in base}
    for ch in ("pdf", "dots", "mineru", "paddle"):
        lane = z.ix.lanes.get(1, {}).get(ch, ())
        names = []
        en = []
        source = []
        for b in lane:
            if b.y < 0.065 or b.y > 0.86 or len(b.text) > 370:
                continue
            t = tidy(b.text)
            if len(t) < 110 and b.y < 0.57:
                if ch == "pdf" and "   " in t:
                    gaps = [len(v) for v in re.findall(r"\s{3,}", t)]
                    parts = [norm(n) for n in re.split(r"\s{%d,}" % max(3, min(6, max(gaps) - 1)), t)]
                    if (
                        2 <= len(parts) <= 15
                        and all(name_ok(n, False) for n in parts)
                        and (known.intersection(parts) or "".join(map(norm, base)) == "".join(parts))
                    ):
                        g.offer(parts, "byline_columns", 93, [b.span()])
                match = re.fullmatch(r"(?:\d+\))?\s*([가-힣]{2,4})\s*[*†‡]?\s*\(([^)@]{2,54})\)", t)
                if (
                    match
                    and name_ok(match[1], False)
                    and (role_unit(match[2]) or "*" in t and norm(t).endswith(norm(match[2])))
                    and any(norm(n).startswith(match[1]) for n in base)
                ):
                    g.offer([match[1]], "byline_unit", 88, [b.find(match[1])])
                if re.search(r"[*†‡]", t) and ("ꞏ" in t or "･" in t):
                    parts = [m[1] for m in re.finditer(r"([가-힣]{2,4})[*†‡]+", t)]
                    if (
                        len(parts) >= 2
                        and all(name_ok(n, False) for n in parts)
                        and "".join(map(norm, base)).replace("ꞏ", "") == "".join(parts)
                    ):
                        g.offer(parts, "byline_separator", 91, [b.span()])
            if "저" not in t or "자" not in t:
                continue
            lines = t.splitlines()
            for j, line in enumerate(lines[:6]):
                m = ROLE_NAME.match(line)
                if not m or not name_ok(norm(m[1]), False):
                    continue
                names.append(norm(m[1]))
                source.append(b.find(line))
                companion = next(
                    (v.strip() for v in lines[j + 1 : j + 4] if "," in v and name_ok(v.strip(), True)), None
                )
                if companion:
                    en.append(companion)
        if len(names) >= 2 and (known.intersection(names) or len(names) == len(base)):
            if len(names) == len(en):
                # In an explicit grid compare members of a single row left
                # to right, even when unified baselines differ within a cell.
                items = sorted(zip(names, en, source), key=lambda it: it[2].src.y)
                bands = []
                for item in items:
                    if not bands or item[2].src.y - bands[-1][0][2].src.y > 0.047:
                        bands.append([])
                    bands[-1].append(item)
                names, en, source = map(
                    list, zip(*(item for band in bands for item in sorted(band, key=lambda it: it[2].src.x)))
                )
            g.offer(names, "role_roster", 94, source)
            if len(en) == len(names):
                z.pairs.append(list(zip(names, en, source)))


def parallel_authors(z, count):
    g = z.groups["AUTHOR_EN"]
    pages = set(z.ix.captions) | {1, z.ix.n}
    for p in sorted(pages):
        rows = z.ix.rows.get(p, ())
        names = []
        spans = []
        for i, r in enumerate(rows[:33]):
            t = r.text.strip()
            if not 0.09 < r.y < 0.565 or not 4 <= len(t) <= 185 or not re.match("[A-Z]", t):
                continue
            nxt = rows[i + 1].text if i + 1 < len(rows) else ""
            supported = bool(
                ORG.search(nxt) or re.match(r"^\(.{3,75}\)$", nxt) or re.search(r"(?i)univ\.?|council", nxt)
            )
            if not supported:
                continue
            if "   " in t:
                a = [v.strip() for v in re.split(r"\s{3,}", t)]
                if 2 <= len(a) == count and all(name_ok(v, True) for v in a):
                    g.offer(a, "roman_columns", 95, [r.span(), rows[i + 1].span()])
            elif count >= 2 and t.count(",") == count:
                a = re.split(r"\s+(?=[A-Z][a-zA-Z-]{1,16},\s*[A-Z])", t)
                if len(a) == count and all(name_ok(v, True) for v in a):
                    g.offer(a, "roman_columns", 89, [r.span(), rows[i + 1].span()])
            elif (
                name_ok(t, True)
                and len(t) < 50
                and r.size <= 14
                and not re.search("[@|:]|Studies|Policy|Research|Institute|Review", t)
            ):
                names.append(t)
                spans.append(r.span())
        if (
            len(names) == count
            and count
            and (
                count >= 2
                or p in z.ix.captions
                and (
                    re.search("[,-]", names[0])
                    or not z.base["AUTHOR_EN"]
                    and re.fullmatch(r"[A-Z][a-zA-Z]+(?: [A-Z][a-zA-Z]+){1,2}", names[0])
                    and ORG.search(spans[0].src.after)
                )
            )
        ):
            g.offer(names, "name_above_unit", 91, spans)


def alternative_name(z):
    """A single-name OCR island can disagree on the last character."""
    if len(z.base["AUTHOR"]) != 1:
        return
    name = z.base["AUTHOR"][0]
    k = norm(name)
    if not re.fullmatch("[가-힣]{2,4}", k):
        return
    a = z.meta["authors"][0]
    b = z.ix.anchor(a, name, 1)
    if not b or b.y > 0.56 or b.role in ("Footnote", "Page-number", "Page-footer"):
        return
    for s in z.ix.peers(b):
        if len(s.text) > 33:
            continue
        m = re.fullmatch(
            r"\s*([가-힣](?:\s*[가-힣]){1,3})\s*(?:[*†‡•●▪.]+|\^?\s*\{[•●▪*]+\})?\s*", tidy(s.text)
        )
        if not m:
            continue
        v = norm(m[1])
        if len(v) == len(k) and v[0] == k[0] and sum(x != y for x, y in zip(k, v)) <= 1 and name_ok(v, False):
            z.groups["AUTHOR"].offer([v], "isolated_name", 80, [s.find(m[1])], features={"byline_count": 1})


def parallel_units(z, names, g, links, prior, conflict):
    """Use name/department rows aligned in columns or a single institution
    explicitly printed beside/below the complete roster. Never guess an
    assignment from the mere presence of several organisations."""
    if not names or conflict:
        return
    if len(prior) == 1:
        split = [t.strip(" ()") for t in re.split("[·⋅ㆍ;]", prior[0])]
        if len(names) == len(split) > 1 and all(role_unit(t) for t in split):
            ss = z.ix.by_page.get(1, ())
            proof = [
                b.span()
                for b in ss
                if len(b.text) < 200
                and all(norm(t) in b.key for t in split)
                and all(norm(n) in b.key for n in names)
            ]
            if proof:
                g.offer(distinct(split), "parallel_units", 95, proof[:2])
    keys = [norm(n) for n in names]
    if not all(keys) or len(set(keys)) != len(keys):
        return
    roster = "".join(keys)
    if not roster or len(roster) > 90:
        return
    for ch in ("pdf", "dots", "mineru", "paddle"):
        lines = z.lanes.get((1, ch), ())
        for j, (line, span, y) in enumerate(lines):
            if not 0.06 < y < 0.54 or len(line) > 180 or "@" in line:
                continue
            text = norm(line.replace("ꞏ", ""))
            if not text.startswith(roster):
                continue
            if len(names) > 1 and ch == "pdf" and re.search(r"\s{4,}", line) and j + 1 < len(lines):
                second, ss, top = lines[j + 1]
                parts = re.split(r"\s{4,}", second)
                if len(parts) == len(names) and 0 < top - y < 0.055:
                    vals = [units(part, names) for part in parts]
                    byline = [norm(v) for v in re.split(r"\s{4,}", line)]
                    if byline == keys and all(len(v) == 1 for v in vals):
                        g.offer(distinct([v[0] for v in vals]), "unit_columns", 97, [span, ss])
                        for name, v in zip(keys, vals):
                            links[name].append((v, "unit_columns", 97, [span, ss]))
            if len(prior) != 1:
                continue
            v = prior[0]
            pk = norm(v)
            if not 3 <= len(pk) <= 58 or not role_unit(v) or re.search(r"[*†@;]|연구비|지원받|학술대회", v):
                continue
            if text == roster + pk:
                loc = [span]
            elif text == roster and j + 1 < len(lines):
                after, ss, top = lines[j + 1]
                if not 0 <= top - y < 0.06 or norm(after) != pk:
                    continue
                if len(names) > 1 and len(set(re.findall(r"\*+", line))) > 1:
                    continue
                loc = [span, ss]
            else:
                continue
            for k in keys:
                links[k].append(([v], "shared_byline" if len(keys) > 1 else "adjacent", 88, loc))
            break


# Entire short native rows must parse as one roster. A separator by itself
# cannot promote a title to a list of authors.
ROMAN_NUM = re.compile(r"([A-Z][A-Za-z.,'’ -]{2,42}?)\s*(\d{1,2}(?:,\d{1,2}){0,2})\)?[*†‡]*")
ROMAN_ORG = re.compile(r"([A-Z][A-Za-z.,'’ -]{2,48}?)\s*\(([^()]{4,98})\)")
SEP = re.compile(r"^[,·•․ㆍ･&;ž*\s\d)]*$")


def roman_frames(z, p, g, count):
    rows = z.ix.rows.get(p, ())
    if not rows:
        return
    labels = bool(p in z.ix.captions)
    main = norm(z.base["TITLE_EN"] or "")
    sign = []
    paired = []

    def clear(line, pat):
        items = list(pat.finditer(line))
        if not items or not SEP.fullmatch(pat.sub("", line)):
            return []
        if not all(name_ok(t[1].strip(), True) for t in items):
            return []
        return items

    for i, r in enumerate(rows[:36]):
        if not 0.075 < r.y < 0.65 or not 7.2 < r.size < 15.5 or len(r.text) > 240:
            continue
        t = r.text.strip()
        if not re.match(r"^\d{0,2}[A-Z]", t) or not re.search(r"[a-z]", t) or re.search(r"[@가-힣]", t):
            continue
        if not labels and not main:
            continue
        if main and norm(t) in main:
            continue
        if "(" in t:
            matches = clear(t, ROMAN_ORG)
            if matches and all(ORG.search(a[2]) for a in matches):
                paired.extend((a[1].strip(), a[2], r) for a in matches)
            elif (
                len(matches) == 1
                and count == 1
                and re.match(r"(?i)(?:former |visiting )?(president|professor|lecturer)\b", matches[0][2])
                and i + 1 < len(rows)
                and HEAD.match(rows[i + 1].text)
            ):
                g.offer([matches[0][1].strip()], "roman_role", 91, [r.span()])
        if re.search(r"[a-zA-Z]\s*\d", t):
            hits = clear(t, ROMAN_NUM)
            if len(hits) >= 2:
                sign.extend((a[1].strip(), r) for a in hits)
        if labels and " & " in t and t.count(",") >= 2 and r.votes:
            names = t.split(" & ")
            if len(names) >= 2 and all(n.count(",") == 1 and name_ok(n.strip(), True) for n in names):
                g.offer([v.strip() for v in names], "roman_columns", 87, [r.span()])
    if sign and len(sign) <= 24 and len({norm(a) for a, r in sign}) == len(sign):
        spans = list(dict.fromkeys(r for a, r in sign))
        tokens = [norm(v) for v, r in sign]
        corroborated = any(r.votes for r in spans)
        if not corroborated and labels:
            corroborated = any(
                len(s.text) < 2700 and abs(s.y - spans[0].y) < 0.05 and all(x in s.key[:245] for x in tokens)
                for b in z.ix.by_page[p]
                for s in z.ix.members(b.uid)
            )
        if (
            max(r.y for r in spans) - min(r.y for r in spans) < 0.087
            and corroborated
            and (len(sign) == count or labels)
        ):
            g.offer(
                [a for a, r in sign],
                "numbered_names",
                93,
                [r.span() for r in spans],
                features={"markers": len(sign)},
            )
    if 2 <= len(paired) <= 18 and len({norm(a) for a, b, r in paired}) == len(paired):
        spans = list(dict.fromkeys(r for a, b, r in paired))
        if max(r.y for r in spans) - min(r.y for r in spans) < 0.095 and any(r.votes for r in spans):
            g.offer(
                [a for a, b, r in paired],
                "roman_inline",
                93,
                [r.span() for r in spans],
                features={"paired_unit": 1},
            )
            z.english_units.extend((a, b, r.span()) for a, b, r in paired)


def facing_byline(z):
    """A repeated opening on the second leaf may give a missing Hangul byline."""
    names = z.base["AUTHOR"]
    key = norm(z.base["TITLE"])
    if len(key) < 10 or len(names) > 1 or names and re.search("[가-힣]", names[0]):
        return
    rows = z.ix.rows.get(2, ())[:17]
    for j, r in enumerate(rows[:-2]):
        if not name_ok(r.text.strip(), False) or r.y > 0.52:
            continue
        org, label = rows[j + 1 : j + 3]
        if not HEAD.match(label.text) or not (role_unit(org.text) or re.search("[가-힣]+원$", org.text)):
            continue
        if org.y - r.y > 0.06 or len(org.text) > 75:
            continue
        if not "".join(x.key for x in rows[:j]).endswith(key):
            continue
        name = norm(r.text)
        if not any(
            name in s.key and norm(org.text) in s.key
            for b in z.ix.by_page.get(2, ())
            if abs(b.y - r.y) < 0.06
            for s in z.ix.peers(b)
        ):
            continue
        z.groups["AUTHOR"].offer([name], "repeated_panel", 92, [r.span(), org.span()])
        z.panel_name = name, org.text.strip(), [r.span(), org.span()]
        return


CURRENT = re.compile(r"(?:현재|現)\s+([가-힣A-Za-z0-9 ·]{3,64}?)(?:으?로|에서)\s*(?:재직|근무)")


def current_unit(z, names, g, links, conflict):
    """Only named, current-employment statements. Exclude education history."""
    if len(names) != 1 or conflict or g.choices:
        return
    name = norm(names[0])
    if not re.fullmatch("[가-힣]{2,4}", name):
        return
    for p in range(max(2, z.ix.n - 2), z.ix.n + 1):
        for b in z.ix.by_page.get(p, ()):
            if not 25 <= len(b.text) <= 870 or "현재" not in b.text and "現" not in b.text:
                continue
            if not norm(b.text[:22]).startswith(name):
                continue
            for s in z.ix.peers(b):
                hit = CURRENT.search(s.text[:365])
                if not hit or not norm(s.text[:22]).startswith(name) or not role_unit(hit[1]):
                    continue
                t = hit[1].strip()
                if re.search("졸업|학위|취득|전공하|박사|석사", t):
                    continue
                clean = units(t, names)
                if len(clean) != 1:
                    continue
                proof = [s.span(0, min(22, hit.start())) if hit.start() > 0 else s.span(), s.span(*hit.span())]
                g.offer(clean, "current_unit", 86, proof, features={"present_job": 1})
                links[name].append((clean, "current_unit", 86, proof))


def stacked_credits(z, p, g):
    """One short comma-form name per block, each followed immediately by
    a quieter affiliation, within a labelled summary's byline frame."""
    rows = z.ix.rows.get(p, ())[:24]
    found = []
    for i, r in enumerate(rows[:-1]):
        name = r.text.strip()
        if (
            not 0.095 <= r.y <= 0.54
            or not r.votes
            or len(name) > 45
            or name.count(",") != 1
            or not name_ok(name, True)
        ):
            continue
        if not re.fullmatch(r"[A-Z][A-Za-z'’.-]{1,18},\s*[A-Z][A-Za-z'’. -]{1,26}", name):
            continue
        unit = rows[i + 1]
        if not 0.0 < unit.y - r.y < 0.058 or not unit.size < r.size or not unit.votes:
            continue
        if not re.search(
            r"(?i)\b(?:Foundation|university|institute|college|Partners|Professor|Research Fellow|department|school|lecturer)\b",
            unit.text,
        ):
            continue
        found.append((name, r, unit))
    if not found or len(found) > 6:
        return
    if (
        len(found) == 1
        and z.base["AUTHOR_EN"]
        and not any(re.match(r"(?i)^dr\.|^ph\.|^prof\.", v) for v in z.base["AUTHOR_EN"])
    ):
        return
    if len({round(r.size) for _, r, _ in found}) != 1:
        return
    if len(found) > 1 and found[-1][1].y - found[0][1].y > 0.19:
        return
    g.offer(
        [v for v, _, _ in found],
        "stacked_byline",
        91,
        [s.span() for _, r, u in found for s in (r, u)],
        features={"paired_unit": 1},
    )


def numbered_panel(z):
    """A sidebar serial number can sit amid same-column title lines in
    reading order. Keep a physical name row immediately below the heading."""
    base = z.base["TITLE"] or ""
    opening = re.match(r"^\s*(\d{1,3})\s+", base)
    if not opening:
        return
    rows = z.ix.rows.get(1, ())[:18]
    for i, serial in enumerate(rows):
        if serial.text.strip() != opening[1] or serial.y > 0.43 or not serial.votes:
            continue
        heading = [
            r
            for r in rows[max(0, i - 2) : i + 4]
            if r is not serial
            and r.size > 12
            and r.x > serial.box[2]
            and -0.04 <= r.y - serial.y < 0.115
            and re.search("[가-힣]", r.text)
        ]
        if len(heading) < 2 or max(abs(r.size - heading[0].size) for r in heading) > 1.2:
            continue
        if max(abs(r.x - heading[0].x) for r in heading) > 0.035:
            continue
        j = rows.index(heading[-1]) + 1
        if j >= len(rows):
            continue
        n = rows[j]
        name = norm(n.text)
        if (
            not re.fullmatch("[가-힣]{2,4}", name)
            or n.size >= heading[0].size
            or n.votes < 2
            or not norm(base).endswith(name)
        ):
            continue
        if abs(n.x - heading[0].x) > 0.05 or not 0 < n.y - heading[-1].y < 0.1:
            continue
        value = " ".join(r.text.strip() for r in heading)
        hangul = lambda s: "".join(re.findall("[가-힣]", s))
        if hangul(value) + name != hangul(base):
            continue
        z.panel_title = value, [r.span() for r in heading]
        z.groups["AUTHOR"].offer([name], "folio_name", 95, [n.span()], features={"byline_count": 1})
