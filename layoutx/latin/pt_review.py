"""Portuguese articles with printed attribution, study credits or several works in one file.

All decisions use the current article's native type, its OCR and their page locations.
Call after given_names.apply, before restoring curated fields.
"""

from __future__ import annotations

import re
from collections import defaultdict
from copy import deepcopy
from itertools import groupby, pairwise

from layoutx.latin.affiliations import _join_column, fold
from layoutx.latin.portuguese import _entry
from layoutx.latin.readings import members

_CITE = "citations_or_footnotes"
_LINK = "author_affiliation"
_LAW = re.compile(
    r"(?i)\b(?:projeto de )?lei n\.\s*\d{1,3}(?:\.\d{3})?,\s+de "
    r"(?:(?:[1-9]|[12]\d|3[01]) de [a-zç]+ de )?((?:19|20)\d\d)\b"
)
_NAME = r"[A-ZÀ-Þ][a-zà-ÿ'’-]{2,}(?: (?:d[aeo][s]? )?[A-ZÀ-Þ][a-zà-ÿ'’-]{2,}){0,3}"
_TITLE = r'["“«][A-ZÀ-Þ][^"“»”\n]{8,126}["”»]'
_NAMED = (
    re.compile(r"\b(?:[Oo] )?(?:livro|artigo|ensaio) d[eoa] (" + _NAME + r"),\s*" + _TITLE),
    re.compile(
        r"\b(?:livro|artigo|ensaio) "
        + _TITLE
        + r" escrito por (?:um(?:a)? [a-zà-ÿ -]{5,50}, )?("
        + _NAME
        + r")(?=[;,.])"
    ),
)


def _value(m, k):
    v = m.get(k)
    return v.get("value") if isinstance(v, dict) else v


def _proof(a, lines, rule, **kw):
    return dict(
        a.location(lines),
        rule=rule,
        page_end=lines[-1].page,
        quote=" ".join(l.text for l in lines)[:650],
        **kw,
    )


def _link(index, ref):
    return {"index": index, "num": ref.get("num"), "uid": ref.get("uid")}


def _span(a, rows, text, m, kind, links=(), names=(), year=None):
    # A short, verbatim passage and character offsets enable exact highlighting.
    left = max(0, m.start() - 180)
    right = min(len(text), m.end() + 166)
    if left:
        left = max(left, text.find(" ", left, m.start()) + 1)
    if right < len(text):
        right = max(m.end(), text.rfind(" ", m.end(), right))
    raw = text[left:right]
    return dict(
        **a.location(rows),
        kind=kind,
        sentence=raw,
        raw=raw,
        citation_text=m[0],
        offset=[m.start() - left, m.end() - left],
        authors=list(names),
        year=year,
        linked_refs=list(links),
        n_candidates=len(links),
        confidence="exact" if links else "unlinked",
    )


def _raised(a, refs, first, last):
    """A full ordered series of elevated numbers must exhaust a later numbered bibliography."""
    if len(refs) < 3 or [r.get("num") for r in refs] != list(range(1, len(refs) + 1)):
        return []
    first_reference = min(r.get("page") or 0 for r in refs)
    out = []
    seen = []
    for p in range(first, min(first_reference, last + 1)):
        page = a.rows(p)
        for j, l in enumerate(page):
            if (
                not l.superscripts
                or len(l.baseline_text) < 34
                or not re.fullmatch(r"\d+(?:,\s*\d+)*", l.superscripts)
            ):
                continue
            if re.search(r"[@=:]|https?://|(?i:\buniversidade\b|\bhospital\b|\bdepartamento\b)", l.text):
                continue
            hits = list(
                re.finditer(r"(?<=[a-zA-ZÀ-ÿ)])\s+([1-9]\d{0,2}(?:,[1-9]\d{0,2})*)(?=[.,; ]|$)", l.text)
            )
            if not hits or ",".join(h[1] for h in hits) != l.superscripts.replace(" ", ""):
                continue
            stripped = l.text
            for h in hits[::-1]:
                stripped = stripped[: h.start(1)] + stripped[h.end(1) :]
            if " ".join(stripped.split()) != " ".join(l.baseline_text.split()):
                continue
            prev = page[j - 1] if j else None
            nxt = page[j + 1] if j + 1 < len(page) else None
            before = (
                prev.text + " " if prev and 0 < l.y - prev.y < 1.9 * l.size and abs(prev.x - l.x) < 25 else ""
            )
            after = " " + nxt.text if nxt and 0 < nxt.y - l.y < 1.9 * l.size and abs(nxt.x - l.x) < 25 else ""
            for h in hits:
                nums = list(map(int, h[1].split(",")))
                if max(nums) > len(refs):
                    return []
                seen.extend(nums)
                # Match only the superscript, not its preceding space or punctuation.
                raw = before + l.text + after
                hit = re.compile(re.escape(h[1])).match(raw, len(before) + h.start(1))
                links = [_link(n - 1, refs[n - 1]) for n in nums]
                out.append((_span(a, [l], raw, hit, "numeric", links), [l]))
    return out if seen == list(range(1, len(refs) + 1)) and len(out) > 1 else []


def _bands(a, first, last, refs):
    # No OCR grouping across columns. Stop before the first bibliography.
    end = min([last] + [r["page"] for r in refs if r.get("page")])
    for p in range(first, end + 1):
        rows = a.rows(p)
        cutoff = min(
            (l.y for l in rows if re.fullmatch(r"(?i)referências(?: bibliográficas)?|bibliografia", l.text)),
            default=None,
        )
        if refs and p == end and not cutoff:
            break
        band = []
        for l in rows:
            if cutoff and l.y >= cutoff:
                continue
            if band and not (
                0 < l.y - band[-1].y <= 2 * l.size
                and abs(l.x - band[-1].x) < 44
                and abs(band[-1].size - l.size) < 1
            ):
                yield band
                band = []
            band.append(l)
        if band:
            yield band
        if cutoff:
            break


def _citation_band(a, band, refs):
    text = _join_column(band)
    if len(text) < 40:
        return
    seen = set()

    def hit_rows(hit):
        first = next((i for i in range(len(band)) if len(_join_column(band[: i + 1])) > hit.start()), 0)
        end = next(
            (i for i in range(first, len(band)) if len(_join_column(band[: i + 1])) >= hit.end()),
            len(band) - 1,
        )
        return band[first : end + 1]

    for hit in _LAW.finditer(text):
        key = fold(hit[0])
        matches = []
        for index, ref in enumerate(refs):
            raw = ref.get("raw", "").replace("*", "")
            # An amending statute can repeat a previous act. Match only the
            # entry's own citation following the jurisdiction.
            if not re.match(r"^BRASIL\.\s+", raw):
                continue
            act = _LAW.search(raw)
            if act and fold(act[0]) == key:
                matches.append(_link(index, ref))
        if len(matches) != 1:
            continue
        selected = hit_rows(hit)
        yield _span(a, selected, text, hit, "narrative", matches, year=hit[1]), selected
    for pat in _NAMED:
        for hit in pat.finditer(text):
            if hit.span() in seen:
                continue
            seen.add(hit.span())
            selected = hit_rows(hit)
            yield _span(a, selected, text, hit, "narrative", names=[hit[1]]), selected


def _citations(a, m, limited=None):
    if m.get("citation_spans") or m.get("footnote_refs") or _CITE in a.flags or _CITE not in a.absences:
        return
    if not limited and a.evidence.get("collection_entries"):
        return
    first = getattr(a, "article_start", None) or a.start
    last = getattr(a, "article_end", None) or a.count
    refs = m.get("references") or []
    items = _raised(a, refs, first, last) if not limited else []
    if not items:
        for band in [limited] if limited else _bands(a, first, last, refs):
            items.extend(_citation_band(a, band, refs))
    if not items:
        return
    items.sort(key=lambda q: (q[1][0].page, q[1][0].y))
    previous = a.evidence.pop(_CITE, None)
    if previous:
        a.evidence["non_citation_credit"] = previous
    rule = "pt_verified_body_attribution"
    a.set(m, "citation_spans", [c for c, rows in items], items[0][1], rule)
    a.evidence["citation_spans"]["locations"] = [
        dict(a.location(rows), quote=c["citation_text"]) for c, rows in items
    ]
    a.absences.pop(_CITE, None)


def _absence(a, m, field, rows, rule, reason):
    if field not in a.absences or field in a.flags or _value(m, field):
        return
    pages = sorted(set(a.absences[field].get("pages", [])) | {l.page for l in rows})
    # Refine the reason without touching the field's value or confidence.
    a.absences[field] = {"reason": reason, "rule": rule, "pages": pages}
    a.evidence[field] = _proof(a, rows, rule)


def _labels(a, m):
    """Do not promote a preface, a table heading or a translation to a Portuguese abstract."""
    first = getattr(a, "article_start", None) or a.start
    last = getattr(a, "article_end", None) or a.count
    pages = sorted({1, first, last, (a.evidence.get("title") or {}).get("page") or first})
    for page in pages:
        rows = sorted(a.rows(page), key=lambda l: l.y)
        titles = {l.text.casefold(): l for l in rows}
        if _value(m, "abstract_en") and m.get("keywords_en") and "résumé" in titles and "abstract" in titles:
            fr = titles["résumé"]
            en = titles["abstract"]
            ends = next((l for l in rows if re.match("(?i)mots-clés?:", l.text) and l.y > fr.y), None)
            keys = next((l for l in rows if re.match("(?i)key words:", l.text) and en.y < l.y < fr.y), None)
            if ends and keys:
                _absence(
                    a,
                    m,
                    "abstract",
                    [en, fr],
                    "pt_translated_summaries",
                    f"第 {page} 页分列英文 Abstract 和法文 Résumé，未另列葡语摘要。",
                )
                _absence(
                    a,
                    m,
                    "keywords",
                    [keys, ends],
                    "pt_translated_keywords",
                    f"第 {page} 页分列英文 Key words 和法文 Mots-clé，未另列葡语关键词。",
                )
                return
        if (a.absences.get("keywords") or {}).get("rule") == "pt_no_printed_keywords" and m.get(
            "keywords_en"
        ):
            enkeys = next((l for l in rows if re.match("(?i)^keywords:", l.text)), None)
            if enkeys and all(fold(s) in fold(enkeys.text) for s in m["keywords_en"] if isinstance(s, str)):
                _absence(
                    a,
                    m,
                    "keywords",
                    [enkeys],
                    "pt_only_en_keywords",
                    f"第 {page} 页 Keywords 为英文关键词，已单独收录。未见葡语关键词。",
                )
        if (a.absences.get("abstract") or {}).get("rule") != "pt_no_printed_abstract":
            continue
        for j, l in enumerate(rows[:-1]):
            reason = None
            if l.text == "Resumo das visitas" and "resumo dos visitantes" in titles:
                reason = "Resumo das visitas 是网站访问统计表标题"
            elif re.fullmatch(r"(?i)apresentação(?:: .+)?", l.text):
                if re.match(r"Este trabalho tem sua origem\b", rows[j + 1].text):
                    reason = "Apresentação 介绍研究缘起，属于引言"
                elif re.match(r"No dia \d+ de \w+ de \d{4}", rows[j + 1].text) and re.search(
                    "(?i)entrevista", _value(m, "title") or ""
                ):
                    reason = "Apresentação 是采访背景介绍"
                elif l.y < a.pages[page - 1]["h"] * 0.12 and any(
                    fold(_value(m, "title")).startswith(fold(z.text)) and len(z.text) > 15
                    for z in rows[j + 1 : j + 5]
                ):
                    reason = "Apresentação 位于文章题名前，是栏目名"
                elif (
                    l.text.startswith("Apresentação:")
                    and re.search("(?i)entrevista", _value(m, "title") or "")
                    and "entrevista" in " ".join(z.text for z in rows[j + 1 : j + 6]).lower()
                ):
                    reason = "Apresentação 是访谈前另有署名的导言"
            if reason:
                _absence(
                    a,
                    m,
                    "abstract",
                    [l, rows[j + 1]],
                    "pt_non_summary_label",
                    f"第 {page} 页 {reason}。未见独立刊载的葡语摘要。",
                )
                break


def _unmarked_pair(a, m):
    """One shared lab precedes a complete list of personal occupations, not separate units."""
    us = m.get("authors") or []
    units = m.get("affiliations") or []
    if len(units) != 1 or not 2 <= len(us) <= 8 or not re.match(r"Laboratório de ", units[0]):
        return
    if [u.get("markers") for u in us] != [[str(j + 1)] for j in range(len(us))]:
        return
    if any(u.get("affiliation") and u["affiliation"] != units[0] for u in us):
        return
    page = us[0].get("page")
    if not page or any(u.get("page") != page for u in us):
        return
    native = a.rows(page)
    by = []
    for u in us:
        hits = [l for l in native if fold(l.text) == fold(u["name"]) + u["markers"][0]]
        if len(hits) != 1:
            return
        by.extend(hits)
    if not all(0 < r.y - l.y < 24 and abs(l.x - r.x) < 4 for l, r in pairwise(by)):
        return
    ordered = sorted(
        (l for l in native if abs(l.x - by[0].x) < 5 and l.y > by[-1].y and l.y < by[-1].y + 150),
        key=lambda l: l.y,
    )
    if not ordered or not ordered[0].text.startswith("Laboratório de "):
        return
    for n in range(1, min(len(ordered) - len(us), 4) + 1):
        lab = ordered[:n]
        if fold(_join_column(lab)) != fold(units[0]):
            continue
        roles = ordered[n : n + len(us)]
        if not all(
            re.fullmatch(
                rf"{j + 1}\s*(?:Farmacêutic[oa]|Bioquímic[oa]|Técnic[oa]|Médic[oa]|Enfermeir[oa])(?:[- ](?:bioquímic[oa]|em [A-Za-zÀ-ÿ ]{{4,28}}))?\.?",
                r.text,
            )
            for j, r in enumerate(roles)
        ):
            return
        if any(r.y - l.y > 32 or r.y <= l.y for l, r in pairwise([by[-1], *lab, *roles])):
            return
        if any(r.block != roles[0].block for r in roles) or lab[-1].block == roles[0].block:
            return
        if any(
            r.y > roles[-1].y
            and r.y < roles[-1].y + 19
            and (
                r.block == roles[-1].block
                or re.search("Laboratório|Universidade|Faculdade|Hospital|Instituto", r.text)
            )
            for r in ordered
        ):
            return
        rule = "pt_shared_laboratory_roles"
        proof = _proof(a, lab, rule)
        proof["notes"] = [dict(proof, marker="", text=units[0])]
        proof["roles"] = [
            _proof(a, [r], rule, marker=u["markers"][0], name=u["name"]) for r, u in zip(roles, us)
        ]
        for u, r in zip(us, roles):
            u["affiliation"] = units[0]
            u["affiliation_evidence"] = _proof(a, [*lab, r], rule)
        a.evidence["affiliations"] = proof
        a.changes["authors"] = rule
        a.flags.pop(_LINK, None)
        a.evidence.pop(_LINK, None)
        return


def _study(a):
    note = a.evidence.get("study_site")
    if not note or not note.get("quote") or "affiliations" not in a.flags:
        return
    if note.get("rule") != "pt_study_site" or len(note["quote"]) > 300:
        return
    q = note["quote"].strip(". ")
    a.flags["affiliations"] = f"第 {note['page']} 页载「{q}」。此处仅说明研究开展单位，未明确作者归属，待核。"


def _replace_units(a, m, groups, rule):
    old = m["affiliations"]
    # Each replacement must include every extant link, with its original person retained.
    replacements = {orig: value for value, _, orig in groups if orig}
    if set(replacements) != set(old) or any(
        u.get("affiliation") and u["affiliation"] not in replacements for u in m["authors"]
    ):
        return
    notes = [_proof(a, band, rule, text=value, marker="") for value, band, _ in groups]
    for person in m["authors"]:
        before = person.get("affiliation")
        if before and before != replacements[before]:
            person["affiliation"] = replacements[before]
            person["affiliation_evidence"] = next(n for n in notes if n["text"] == person["affiliation"])
            a.changes["authors"] = rule
    a.set(m, "affiliations", [v for v, _, _ in groups], [l for _, band, _ in groups for l in band], rule)
    a.evidence["affiliations"]["notes"] = notes


def _byline_units(a, m):
    """Repair split hospital names, funding tails and address text. Never assign an unmarked co-author."""
    units = m.get("affiliations") or []
    if not units:
        return
    page = (a.evidence.get("affiliations") or {}).get("page")
    if not page:
        return
    source = a.rows(page)
    for _, lines in groupby(source, key=lambda l: l.block):
        band = list(lines)
        if not 3 <= len(band) <= 20:
            continue
        if len(units) == 2 and band[0].text.startswith("Pedidos de separatas") and band[1].text.endswith("-"):
            if band[1].text[:-1] != units[0]:
                continue
            restored = _join_column(band[1:3]).split(", Rua ")[0]
            if (
                len(band) <= 3
                or not restored.endswith(units[1])
                or not band[3].text.startswith(units[1] + ". ")
            ):
                continue
            outer = _join_column(band[3:]).split("Recebido")[0].strip(" .")
            groups = [(restored, band[1:3], units[0]), (units[1], [band[3]], units[1])]
            extra = outer[len(units[1]) :].strip(". ")
            if re.fullmatch(
                r"Laboratórios de [^.]{12,160}Hospital Prof\. [^.,]{4,65}, Universidade [^\d.]{5,60}", extra
            ):
                groups.append((extra, [q for q in band[3:] if not q.text.startswith("Recebido")], None))
            _replace_units(a, m, groups, "pt_wrapped_hospital")
            return
        if (
            len(units) == 2
            and band[0].text.startswith("Trabalho dos Departamentos")
            and units[0].endswith(", realizado")
        ):
            statement = _join_column(band).split("Endereço")[0]
            stop = statement.find(", realizado com auxílio")
            if stop < 0 or not statement[:stop].endswith(units[0].split(", realizado")[0]):
                continue
            pairs = re.fullmatch(
                r"Trabalho dos (Departamentos de .+? da Universidade .+?) e (de [A-ZÀ-Þ][^,]+ da Universidade .+)",
                statement[:stop],
            )
            if not pairs:
                continue
            # The shared plural 'Departamentos' is omitted on the page for the
            # second item. Quote its printed discipline, without inventing a rank.
            notes = [l for l in band if l.y <= next((z.y for z in band if "realizado" in z.text), 0)]
            address = [
                l for l in band if l.y >= next((z.y for z in band if "Endereço" in z.text), float("inf"))
            ][:2]
            if not notes or not address:
                continue
            _replace_units(
                a,
                m,
                [(pairs[1], notes, units[0]), (pairs[2][3:], notes, None), (units[1], address, units[1])],
                "pt_separate_study_units",
            )
            return
        if (
            len(units) == 1
            and re.search(r", Bloco [A-Z]\b", units[0])
            and band[0].text.startswith("Instituto de ")
        ):
            lead = [
                r for r in band if r.y < next((z.y for z in band if z.text.startswith("Correspondência:")), 0)
            ]
            printed = _join_column(lead)
            if not lead or " - " not in printed or not units[0].startswith(lead[0].text.split(" - ")[0]):
                continue
            items = re.split(
                r" - (?=(?:Laboratório|Instituto|Departamento) de?\b|Instituto Nacional)", printed
            )
            if not 3 <= len(items) <= 6:
                continue
            cuts = re.fullmatch(
                r"(.+? - Centro de [^,]+), Bloco [A-Z]\s*[–-]\s*([A-Z]{3,7})\s*[-–].+", units[0]
            )
            if not cuts or items[0] not in cuts[1]:
                continue
            groups = [(cuts[1] + " – " + cuts[2], band[len(lead) : len(lead) + 2], units[0])]
            groups.extend((u, lead, None) for u in items[1:])
            _replace_units(a, m, groups, "pt_separate_correspondence")
            return


def _link_context(a, m):
    pending = [u for u in m.get("authors") or [] if not u.get("affiliation")]
    if not pending or _LINK not in a.flags:
        return
    marks = {mark for u in pending for mark in u.get("markers") or []}
    page = pending[0].get("page") or 1
    native = a.rows(page)

    def save(rows, why):
        a.evidence["link_review"] = _proof(a, rows, "pt_printed_link_context", reason=f"第 {page} 页{why}。")

    if (a.evidence.get("affiliations") or {}).get("rule") == "pt_conference_units":
        return
    for _, block in groupby(native, key=lambda l: l.block):
        group = list(block)
        first = group[0].text
        if first.startswith("Pedidos de separatas para") and "Hospital" in _join_column(group):
            save(group, "列有多家机构，索取抽印本地址只注明一位收件人，未标其余署名对应关系")
            return
        if first.startswith("Trabalho dos Departamentos") and _join_column(group).count("Universidade") >= 2:
            save(group, "列有多所大学参与研究，通讯地址只注明一人，未标其他作者与院系的对应关系")
            return
        if first.startswith("Trabalho das disciplinas") and "Endereço para correspondência:" in _join_column(
            group
        ):
            save(group, "列研究科室，只有通讯地址注明具体作者，未标其他作者的所属科室")
            return
        if (
            first.startswith("Instituto de ")
            and "Correspondência:" in _join_column(group)
            and _join_column(group).count("Instituto") >= 2
        ):
            save(group, "列举多家机构，通讯地址只注明一位作者，未见其他署名的单位标记")
            return
        if (
            len(pending) == 1
            and fold(first) == fold(pending[0]["name"])
            and len(group) > 1
            and group[1].text.startswith("Engenheiro")
            and "(Universidade" in group[1].text
        ):
            save(group, "所列学校见于个人学历或专业介绍，任职关系未明")
            qualifications = []
            for author in m["authors"]:
                hits = [l for l in native if fold(l.text) == fold(author["name"])]
                if len(hits) != 1:
                    break
                card = [l for l in native if l.block == hits[0].block and "@" not in l.text]
                if len(card) < 2 or not re.match(
                    r"(Doutor[a]? em \w+.+ pela Universidade|Engenheir[oa] de [^()]+ \(Universidade)",
                    _join_column(card[1:]),
                ):
                    break
                if re.search(
                    r"(?i)\b(?:professor|docente|servidor|trabalha|pesquisador|atua n[ao] (?!área))",
                    _join_column(card),
                ):
                    break
                qualifications.append(_proof(a, card, "pt_degree_card", name=author["name"]))
            if len(qualifications) == len(m["authors"]):
                a.evidence["academic_profiles"] = {"rule": "pt_degree_cards", "profiles": qualifications}
                a.flags.setdefault(
                    "affiliations",
                    f"第 {page} 页大学名称仅见于作者的学历或专业介绍。保留原有学校候选，任职单位待核。",
                )
            return
        if (
            re.search(r"\*+\s*,[^*]+\s+&\s+.+\*+", first)
            and any(fold(u["name"]) in fold(first) for u in pending)
            and not marks
        ):
            save(group, "中间署名无上标，前后两人的星号注未明确用于该人")
            return
        if marks and "**" in marks and "Estudo realizado" in first and "** Interno" in _join_column(group):
            save(group, "双星号只列实习年级，前文所列研究场所不代表其所属机构")
            return
        if (
            marks
            and "CNPq;" in _join_column(group)
            and len(marks) > 1
            and re.search(r";\s*\d+M\s*e\s*s\s*t\s*re", _join_column(group))
        ):
            save(group, "相关上标只列学位、科研资助及职业，其他上标的学校不可移用")
            return
    if not marks:
        for j, l in enumerate(native):
            if (
                j
                and re.match(r"^Graduad[oa] em Ciências", l.text)
                and fold(native[j - 1].text) == fold(pending[0]["name"])
            ):
                save([native[j - 1], l], "该人简介只列毕业专业，未注明所属机构")
                return
    patterns = (
        (r"Médic[oa] veterinári[oa],? autônom[oa]\.?$", "此处明确为独立执业，未标明任职机构"),
        (r".{1,40}\bex-aluno\b", "此处为往届学生和既往资助经历，未注明现单位"),
        (
            r"(?:Alun[ao] de .+bolsista|Bolsista (?:Jovem|de)|Técnico .{1,30}Bolsista|Engenheiro .+Bolsista)",
            "此处列有资助或奖学金信息，未标明获资助者所在单位",
        ),
        (
            r"(?:Nutricionistas?|Psicólog[oa]|Fonoaudiólog[oa] Clínica)\.",
            "此处只注明职业或所在城市，不能据此确认机构",
        ),
        (r"Contabilista, Analista de Sistemas", "此处列职业和通讯地址，未注明单位名称"),
        (r"Contador e profissional de Distribuidora", "此处仅列职业和行业，未注明单位名称"),
        (
            r"(?:Doutorando em Contabilidade|Especialista em Auditoria|Contador\. Especialista|Doutor em Contabilidade)",
            "此处列资历、职业或邮箱，邮箱域名不足以证明单位归属",
        ),
    )
    notes = []
    related = set()
    labels = set()
    for l in native:
        mark = re.match(r"^\(?(\d{1,2}|\*+|[a-z])\)?\.?\s*([A-ZÀ-Þ].+)", l.text)
        if not mark or mark[1] not in marks:
            continue
        for pattern, label in patterns:
            if re.search(pattern, mark[2]):
                notes.append(l)
                related.add(mark[1])
                labels.add(label)
                break
    if notes and related == marks and len(labels) == 1:
        save(notes, labels.pop())
        return
    if len(marks) == 1 and (number := next(iter(marks))).isdigit() and int(number) >= 3:
        digits = [
            l
            for l in native
            if l.y > a.pages[page - 1]["h"] * 0.75 and re.match(r"^\d+[A-ZÀ-Þ][a-zà-ÿ]{3}", l.text)
        ]
        seq = [int(re.match(r"^\d+", l.text)[0]) for l in digits]
        if seq == list(range(1, int(number))) and any(
            l.y > digits[-1].y and re.search("(?i)recebido", l.text) for l in native
        ):
            save(digits, f"上标 {number} 未见对应作者注，页下只列 1 至 {seq[-1]} 号")


def _thesis_credit(a, m):
    """A thesis advisor, the committee and the degree institution have distinct roles."""
    people = m.get("authors") or []
    if not people or m.get("affiliations") or "affiliations" not in a.absences:
        return
    page = people[0].get("page") or 1
    rows = sorted(a.rows(page), key=lambda l: l.y)
    raw = " ".join(l.text for l in rows)
    if not re.search(r"(?i)Resumo[s]? (?:de tese|das teses)|Tese (?:de mestrado )?apresentada", raw):
        return
    if len(people) == 2 and all(not u.get("affiliation") for u in people):
        column = [
            l
            for l in rows
            if any(abs(mark.x - l.x) < 5 for mark in rows if re.fullmatch(r"(?i)orientador[a]?:?", mark.text))
        ]
        for j, l in enumerate(column[1:-1], 1):
            if (
                re.fullmatch(r"(?i)orientador[a]?:?", l.text)
                and fold(column[j - 1].text) == fold(people[0]["name"])
                and fold(column[j + 1].text) == fold(people[1]["name"])
                and abs(l.x - column[j + 1].x) < 4
                and 0 < column[j + 1].y - l.y < 20
            ):
                rule = "pt_named_thesis_advisor"
                a.evidence["thesis_advisor"] = _proof(a, [l, column[j + 1]], rule, name=people[1]["name"])
                authors = deepcopy(people[:1])
                authors[0]["role"] = "author"
                a.set(m, "authors", authors, [column[j - 1]], rule)
                people = authors
                break
    if len(people) != 1:
        return
    for j, l in enumerate(rows):
        if (
            re.search(r"(?i)^Resumos das teses e dissertações (?:defendidas|apresentadas) no ", l.text)
            and "Data de defesa" in raw
        ):
            note = re.split(" no ", l.text)[-1].strip(" .")
            if not re.fullmatch(r"[A-Z]{2,}-[A-Z]{2,}/[A-Za-z]{2,}", note):
                continue
            lines = [l]
        elif re.match(r"^Tese (?:de mestrado )?apresentada ao Programa de Pós-Graduação", l.text):
            lines = [q for q in rows[j : j + 3] if abs(l.x - q.x) < 4 and q.block == l.block]
            if (
                len(lines) == 1
                and j + 1 < len(rows)
                and abs(rows[j + 1].x - l.x) < 4
                and abs(rows[j + 1].y - l.y) < 17
            ):
                lines.append(rows[j + 1])
            if len(lines) < 2:
                continue
            text = _join_column(lines)
            match = re.search(r"apresentada ao (.+?(?:Faculdade|Universidade).+?)[\s-]+para obtenção", text)
            if not match:
                continue
            note = match[1].strip(" .-")
        else:
            continue
        rule = "pt_program_not_appointment"
        a.evidence["degree_program"] = _proof(a, lines, rule, program=note)
        _absence(
            a,
            m,
            "affiliations",
            lines,
            rule,
            f"第 {page} 页「{note}」为论文提交或答辩项目，未另列作者任职单位。",
        )
        break


def _conference_mention(a, m, body, direct):
    """Keep a named but undated source as an unlinked, explicitly flagged candidate."""
    if len(direct) != 1 or m.get("references") or m.get("citation_spans") or m.get("footnote_refs"):
        return
    source = m.get("abstract") or {}
    if not isinstance(source, dict) or source.get("page") != direct[0].page or not source.get("uid"):
        return
    match = re.search(r"\bbasearam-se no trabalho de (([A-ZÀ-Þ]\w+) et al\.)", direct[0].text)
    if not match or source.get("value", "").count(match[0]) != 1:
        return
    page = direct[0].page
    blocks = [
        b for b in a.ocr(page).get("unified", []) if b.get("uid") == source["uid"] and b.get("type") == "Text"
    ]
    if len(blocks) != 1:
        return
    channels = sorted(
        {
            r["ch"]
            for r in blocks[0].get("readings", [])
            if r.get("ch") and fold(r.get("text") or "").count(fold(match[0])) == 1
        }
    )
    if len(channels) < 2:
        return
    j = body.index(direct[0])
    text = _join_column(body[max(0, j - 2) : j + 2])
    if text.count(match[1]) != 1:
        return
    start = text.index(match[1])
    span = dict(
        a.location(direct[0]),
        kind="narrative",
        sentence=text,
        raw=text,
        citation_text=match[1],
        offset=[start, start + len(match[1])],
        authors=[match[2]],
        year=None,
        linked_refs=[],
        n_candidates=0,
        confidence="unlinked",
        source_review={"reason": "undated_conference_mention"},
    )
    span["uid"] = source["uid"]
    a.set(m, "citation_spans", [span], direct, "pt_undated_conference_attribution")
    a.evidence["citation_spans"].update(uid=span["uid"], channels=channels)
    return True


def _conference(a, m, entries):
    """Recover the candidate's own column, bounded by two separately verified headings."""
    if len(entries) < 2 or "authors" not in a.flags or "title" not in a.flags:
        return
    entry, following = entries[:2]
    us = m.get("authors") or []
    if fold(entry["title"]) != fold(_value(m, "title")) or [u["name"] for u in us] != entry["authors"]:
        return
    page = entry["title_evidence"]["page"]
    if following["title_evidence"]["page"] != page:
        return
    groups = defaultdict(list)
    for l in a.rows(page):
        groups[l.block].append(l)

    def find(text):
        return [rows for rows in groups.values() if fold(_join_column(rows)) == fold(text)]

    top, bottom, names = map(find, [entry["title"], following["title"], " ".join(entry["authors"])])
    if any(len(z) != 1 for z in (top, bottom, names)):
        return
    lead, stop, by = top[0], bottom[0], names[0]
    if not (
        lead[-1].y < by[0].y < stop[0].y and abs(lead[0].x - stop[0].x) < 4 and abs(lead[0].x - by[0].x) < 4
    ):
        return
    middle = sorted(
        [
            g
            for g in groups.values()
            if by[-1].y < g[0].y < stop[0].y
            and g[0].x < lead[0].x + 4
            and max(r.end for r in g) < a.pages[page - 1]["w"] * 0.55
        ],
        key=lambda g: g[0].y,
    )
    if len(middle) != 2:
        return
    unit, body = middle
    if not (
        abs(unit[0].x - lead[0].x) < 4
        and unit[0].size < body[0].size < lead[0].size
        and len(body) >= 8
        and body[-1].bottom < stop[0].y
        and all(0 < r.y - l.y < 16 for l, r in pairwise(body))
    ):
        return
    if (
        not _value(m, "abstract")
        and (a.absences.get("abstract") or {}).get("rule") == "pt_no_printed_abstract"
    ):
        a.set(m, "abstract", _join_column(body), body, "pt_conference_abstract_candidate")
        a.flags["abstract"] = (
            f"第 {page} 页为多篇会议摘要。已保留与候选题名、署名同栏的摘要，请核对目标篇目。"
        )
    direct = [l for l in body if re.search(r"\btrabalho de [A-ZÀ-Þ]\w+ et al\.", l.text)]
    if direct and _CITE in a.absences and not m.get("citation_spans") and not m.get("footnote_refs"):
        proof = _proof(a, direct, "pt_unresolved_attribution")
        a.evidence[_CITE] = proof
        a.absences.pop(_CITE)
        mention = re.search(r"trabalho de .+? et al\.", direct[0].text)[0]
        kept = _conference_mention(a, m, body, direct)
        a.flags[_CITE] = f"第 {page} 页会议摘要有「{mention}」的叙述，未见题名、年份和书目，待核对引文。"
        if kept:
            proof.update(uid=m["citation_spans"][0]["uid"], channels=a.evidence["citation_spans"]["channels"])
            a.flags[_CITE] += "已按原文保留引述候选，未推断年份或书目。"
    if len(m.get("affiliations") or []) != 1 or any(u.get("markers") for u in us):
        return
    old = m["affiliations"][0]
    if not all(u.get("affiliation") == old for u in us) or fold(old) != fold(_join_column(unit)):
        return
    if not unit[0].text.startswith("Instituto de "):
        return
    breaks = [j for j, l in enumerate(unit) if re.match("Serviço de ", l.text)]
    if len(breaks) != 1:
        return
    groups = [unit[: breaks[0]], unit[breaks[0] :]]
    units = [_join_column(g) for g in groups]
    if not all("Universidade" in v for v in units):
        return
    rule = "pt_conference_units"
    a.set(m, "affiliations", units, unit, rule)
    a.evidence["affiliations"]["notes"] = [
        _proof(a, g, rule, marker="", text=text) for g, text in zip(groups, units)
    ]
    for person in us:
        person["affiliation"] = None
        person.pop("affiliation_evidence", None)
    a.changes["authors"] = rule
    a.flags[_LINK] = "会议摘要列有多家机构，未见逐人归属标记。"
    a.evidence["link_review"] = _proof(
        a, unit, rule, reason=f"第 {page} 页机构分列在署名下，两行单位均无对应上标。"
    )


def _respaced(lines, readings, minimum=2):
    """Select OCR word boundaries only when the printed letters and punctuation agree."""
    raw = _join_column(lines)

    def chars(s):
        return "".join(s.split())

    key = chars(raw)
    if not key:
        return None
    votes = defaultdict(set)
    for channel, samples in readings.items():
        text = " ".join(samples)
        stream = chars(text)
        if stream.count(key) != 1:
            continue
        left = stream.index(key)
        positions = [i for i, c in enumerate(text) if not c.isspace()]
        value = text[positions[left] : positions[left + len(key) - 1] + 1].strip()
        if len(value) * 1.08 < len(raw):
            votes[value].add(channel)
    result = [v for v, channels in votes.items() if len(channels) >= minimum]
    return result[0] if len(result) == 1 else None


def _directory(a, m):
    """A programme's catalogue is not the byline for the first abstract."""
    if m.get("authors") or (a.absences.get("authors") or {}).get("rule") != "pt_unsigned_section":
        return
    title = _value(m, "title") or ""
    if not re.search("(?i)^teses e dissertações do programa de pós-graduação", title):
        return
    if not re.search(r"(?i)defendidas em \d{4}", title) or not _value(m, "abstract"):
        return
    directory = deepcopy(a.evidence.get("title") or {})
    entries = []
    chosen = None
    for p in range(1, a.count + 1):
        rows = a.rows(p)
        ocr = defaultdict(list)
        for channel, l, _, _ in members(a, p):
            ocr[channel].append(l.text)
        for _, chunk in groupby(rows, key=lambda l: l.block):
            group = list(chunk)
            if len(group) < 2:
                continue
            lead = []
            for l in group:
                if not l.italic or l.bold:
                    break
                lead.append(l)
            if not 1 <= len(lead) <= 5 or len(lead) >= len(group):
                continue
            who = group[len(lead)]
            if who.italic or who.size != lead[0].size or abs(who.x - lead[0].x) > 5:
                continue
            if len(group) > len(lead) + 1:
                defense = group[len(lead) + 1]
            elif p < a.count and who.y > a.pages[p - 1]["h"] * 0.72:
                later = sorted(
                    (r for r in a.rows(p + 1) if r.size == who.size and not r.bold), key=lambda l: l.y
                )
                if not later:
                    continue
                defense = later[0]
            else:
                continue
            if not re.match(r"(?i)^defesa:\d{2}/\d{2}/?\d{4}", defense.text.replace(" ", "")):
                continue
            # For the selected record require two OCR sources in addition to
            # the typeset PDF. The remaining directory is evidence only and
            # one exact, unambiguous OCR spacing of the native letters suffices.
            minimum = 2 if p == 1 else 1
            name = _respaced([who], ocr, minimum)
            entry_title = _respaced(lead, ocr, minimum)
            if not name or not entry_title or len(name.split()) < 2:
                continue
            entry = _entry(a, entry_title, lead, [name], [who])
            entry["defense_evidence"] = _proof(a, [defense], "pt_defense_record")
            entries.append(entry)
            if p == 1 and chosen is None:
                chosen = lead, who, entry, ocr
    if len(entries) < 2 or not chosen:
        return
    lead, who, entry, ocr = chosen
    candidates = sorted(a.rows(1), key=lambda l: l.y)
    prompts = [r for r in candidates if fold(r.text).startswith("resumo")]
    if len(prompts) != 1 or prompts[0].y <= who.y:
        return
    body = [l for l in candidates if l.y >= prompts[0].y and l.size == prompts[0].size]
    if not body or len(body) < 3:
        return
    quoted = _respaced(body, ocr)
    if not quoted:
        return
    summary = re.sub("(?i)^resumo:\\s*", "", quoted)
    if fold(summary) != fold(_value(m, "abstract")):
        return
    rule = "pt_directory_record"
    a.evidence["collection_entries"] = {
        "rule": rule,
        "entries": entries,
        "heading": title,
        "heading_evidence": directory,
    }
    a.set(m, "title", entry["title"], lead, rule)
    a.set(
        m,
        "authors",
        [
            dict(
                a.location(who),
                name=entry["authors"][0],
                markers=[],
                affiliation=None,
                roman=None,
                role="author",
                confidence=0.7,
                evidence={"parser": rule, "line": who.text},
            )
        ],
        [who],
        rule,
    )
    a.set(m, "abstract", summary, body, rule)
    explanation = f"该文件为多篇学位论文摘要合订，保留第 1 页相互对应的首篇候选，另存 {len(entries)} 组题名、署名及答辩记录。请核对目标篇目。"
    for field in ["title", "authors", "abstract"]:
        a.flags[field] = explanation
    if m.get("abstain_reason") == "no_author_evidence":
        m["abstain"] = False
        m["abstain_reason"] = None
    header = [l for l in candidates if l.y < lead[0].y and l.size > who.size]
    if header:
        _absence(
            a,
            m,
            "affiliations",
            header,
            "pt_directory_program",
            "第 1 页汇编题头列出学位项目，评委姓名后的机构属于评委。未另列候选论文作者的任职机构。",
        )


def apply(a, meta):
    m = meta
    if getattr(a, "language", None) != "pt":
        return
    _directory(a, m)
    collection = a.evidence.get("collection_entries") or {}
    if collection.get("rule") == "pt_conference":
        _conference(a, m, collection.get("entries", []))
    elif collection.get("rule") == "pt_reviews":
        _signed_reviews(a, m, collection["entries"])
        _citation_scope(a, m, collection["entries"], 2)
    elif collection.get("rule") == "pt_theses":
        _thesis_cards(a, m, collection["entries"])
    elif collection.get("rule") == "pt_commentaries":
        _commentary_bibliographies(a, m, collection["entries"])
        _citation_scope(a, m, collection["entries"], 3)
    if _LINK in a.flags:
        _unmarked_pair(a, m)
        _byline_units(a, m)
        _link_context(a, m)
    _study(a)
    if "affiliations" in a.absences:
        _thesis_credit(a, m)
    if "abstract" in a.absences or "keywords" in a.absences:
        _labels(a, m)
    _citations(a, m)


def _signed_reviews(a, m, entries):
    for entry in entries:
        page = entry["authors_evidence"]["page"]
        rows = a.rows(page)
        signers = [l for l in rows if [l.text] == entry["authors"]]
        if len(signers) != 1:
            continue
        person = signers[0]
        after = sorted(
            (l for l in rows if abs(l.x - person.x) < 5 and 0 < l.y - person.y < 31), key=lambda l: l.y
        )
        if not after or after[0].size >= person.size:
            continue
        role = re.fullmatch(
            r"(Prof[.ª] de [^,]+|Mestrand[oa]|Doutorand[oa]), ([A-Z]{2,}(?:-[A-Z]{2,})*)", after[0].text
        )
        if not role:
            continue
        band = after[:1]
        value = role[2]
        if len(after) > 1 and re.fullmatch(r"e [A-Z]{2,}-[A-Z][a-z]+", after[1].text):
            band.append(after[1])
            value += " " + after[1].text
        rule = "pt_reviewer_appointment"
        entry["byline_note"] = _proof(a, band, rule, role=role[1], institution=value)
        if not role[1].startswith("Prof"):
            continue
        if (
            entry["title"] != _value(m, "title")
            or len(m["authors"]) != 1
            or m["authors"][0]["name"] != person.text
        ):
            continue
        old = m["authors"][0].get("affiliation")
        if old and m.get("affiliations") == [old] and value.endswith("-" + old):
            _replace_units(a, m, [(value, band, old)], rule)


def _thesis_cards(a, m, entries):
    for entry in entries:
        page = entry["authors_evidence"]["page"]
        rows = a.rows(page)
        signing = [
            l for l in rows if re.fullmatch(r"(?i)autora?:\s*" + re.escape(entry["authors"][0]), l.text)
        ]
        if len(signing) != 1:
            continue
        line = signing[0]
        notes = [
            l
            for l in rows
            if 0 < l.y - line.y < 33
            and abs(l.x - line.x) < 6
            and re.match(r"(?i)(?:co-)?orientadora?:", l.text)
        ]
        if notes:
            entry["advisors"] = _proof(a, notes, "pt_thesis_advisors")
        thesis = [
            l
            for l in rows
            if abs(l.y - line.y) < 65
            and abs(l.x - line.x) < 5
            and re.match(r"Tese (?:de|apresentada) |Trabalho apresentado ao Programa", l.text)
        ]
        if len(thesis) != 1:
            continue
        band = [
            l for l in rows if l.block == thesis[0].block and l.y >= thesis[0].y and l.y < thesis[0].y + 45
        ]
        if not band or not re.search(r"Faculdade|Universidade", _join_column(band)):
            continue
        entry["degree_note"] = _proof(a, band, "pt_thesis_program")
        if entry["title"] != _value(m, "title") or len(m.get("affiliations") or []) != 1:
            continue
        if fold(m["affiliations"][0]) in fold(_join_column(band)):
            a.flags.setdefault(
                "affiliations",
                f"第 {page} 页机构位于候选论文的课程和答辩说明中。已保留该学位项目所属院系，未确认作者任职关系。",
            )
            a.evidence["degree_program"] = entry["degree_note"]


def _commentary_bibliographies(a, m, entries):
    refs = m.get("references") or []
    if len(refs) < 4:
        return
    matched = []
    for entry in entries:
        page = entry["authors_evidence"]["page"]
        rows = a.rows(page)
        names = [l for l in rows if l.text == entry["authors"][-1]]
        if len(names) != 1:
            continue
        signer = names[0]
        titles = [
            l
            for l in rows
            if l.text == "Referências"
            and 0 < l.y - signer.y < 22
            and l.x <= signer.x
            and signer.end - l.x < a.pages[page - 1]["w"] * 0.36
        ]
        if len(titles) != 1:
            continue
        head = titles[0]
        starts = sorted(
            (
                l
                for l in rows
                if abs(l.x - head.x) < 5 and l.y > head.y and re.match(r"^\d+\.\s+[A-ZÀ-Þ]", l.text)
            ),
            key=lambda l: l.y,
        )
        if len(starts) < 2 or [int(l.text.split(".")[0]) for l in starts] != list(range(1, len(starts) + 1)):
            continue
        locations = []
        for l in starts:
            hits = [
                r
                for r in refs
                if r.get("page") == page and fold(r.get("raw") or "").startswith(fold(l.text)[:17])
            ]
            if len(hits) != 1:
                break
            locations.append(_proof(a, [l], "pt_bibliography_row", num=hits[0].get("num")))
        if len(locations) == len(starts):
            entry["bibliography"] = _proof(a, [head, *starts], "pt_signed_bibliography", items=locations)
            matched.append((page, head.x, entry))
    if len(matched) != 2:
        return
    (p, x, l), (q, y, r) = sorted(matched, key=lambda z: z[:2])
    if (
        p != q
        or y - x < a.pages[p - 1]["w"] * 0.25
        or sum(len(e["bibliography"]["items"]) for e in (l, r)) != len(refs)
    ):
        return
    proof = [l["bibliography"], r["bibliography"]]
    a.evidence["collection_bibliographies"] = {"rule": "pt_parallel_bibliographies", "sections": proof}
    a.flags.setdefault(
        "references",
        f"第 {p} 页左右两栏属于不同短文，各自从 1 编号，分别有 {len(proof[0]['items'])} 条和 {len(proof[1]['items'])} 条书目。已分栏定位，待核目标篇目。",
    )


def _citation_scope(a, m, entries, count):
    """A printed citation belongs to a particular section, not to the whole collection."""
    citations = m.get("citation_spans") or []
    if not citations:
        return
    selected = [
        e
        for e in entries
        if e["title"] == _value(m, "title") and e["authors"] == [u["name"] for u in m["authors"]]
    ]
    if len(selected) != 1:
        return

    def position(p, box):
        width = a.ocr(p).get("w") or a.pages[p - 1]["w"]
        # Wide outer margins place the right column's left edge a little
        # before 2/3 of the page. A title can be inset within the column.
        return p, min(count - 1, max(0, round(count * box[0] / width - 0.20))), box[1]

    starts = [position(e["title_evidence"]["page"], e["title_evidence"]["box"]) for e in entries]
    if starts != sorted(starts):
        return
    foreign = []
    for n, r in enumerate(citations):
        p = r.get("page")
        if not r.get("uid") or not p:
            continue
        hit = [b for b in a.ocr(p).get("unified", []) if b.get("uid") == r["uid"]]
        if len(hit) != 1 or fold(r.get("citation_text") or "") not in fold(hit[0].get("main_text") or ""):
            continue
        loc = position(p, hit[0]["box"])
        owner = next((i for i, st in reversed(list(enumerate(starts))) if st <= loc), None)
        if owner is None or entries[owner] is selected[0]:
            continue
        foreign.append(
            {
                "page": p,
                "uid": r["uid"],
                "box": hit[0]["box"],
                "citation": n,
                "entry": owner,
                "quote": r["citation_text"],
            }
        )
    if not foreign:
        return
    a.evidence["collection_citations"] = {"rule": "pt_different_entry", "items": foreign}
    pages = "、".join(map(str, sorted({z["page"] for z in foreign})))
    a.flags.setdefault(
        _CITE,
        f"第 {pages} 页有 {len(foreign)} 处引文位于合订本的其他篇目。已保留其原始位置，待核目标篇目。",
    )
