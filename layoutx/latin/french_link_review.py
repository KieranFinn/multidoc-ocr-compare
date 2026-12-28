"""Guard against non-author addresses and keep evidence for unresolved bylines."""

import re

from .french_author_links import _alias, _text, letters


def _withdraw(r, rows, reason, *, survivor=None, scope="书评"):
    a = r.a
    proof = r.proof(rows, "excluded_institution")
    proof.update(
        reason=reason,
        previous_units=list(r.units),
        previous_links=[[u["name"], u.get("affiliation")] for u in r.people],
    )
    a.evidence["link_review"] = proof
    a.evidence["affiliations"] = {"excluded": proof, "prior_evidence": a.evidence.get("affiliations", {})}
    a.evidence.pop("author_affiliation", None)
    if survivor:
        authors = a.evidence.setdefault("authors", {})
        authors["excluded_subject"] = proof
        authors["prior_location"] = {k: authors[k] for k in ("page", "box", "quote", "uid") if k in authors}
        authors.update(r.proof([rows[0]], "verified_signature"))
        authors["page_end"] = rows[0].page
        survivor.update(a.location(rows[0]))
        survivor["evidence"].update(previous_line=survivor["evidence"].get("line"), line=rows[0].text)
        r.meta["authors"] = r.people = [survivor]
        a.flags["byline_order"] = f"存档列两人，原刊只列{scope}作者，按原刊著录并保留核对。"
    for u in r.people:
        u["affiliation"] = None
    r.meta["affiliations"] = []
    a.flags.pop("author_affiliation", None)
    a.flags["affiliations"] = reason
    a.absences.pop("affiliations", None)
    a.changes.update(affiliations=proof["rule"], authors=proof["rule"])
    return True


def screen(r):
    """Reject an affiliation only when both its owner's role and context are visible."""
    a, page = r.a, r.pages[r.start]
    if not r.units or "author_affiliation" not in a.flags:
        if "affiliations" in a.flags:
            _empty(r)
            return True
        return False
    if len(r.units) == 1 and len(r.people) == 2:
        for p, lines in r.pages.items():
            if len(lines) < 8:
                continue
            # A museum's specimen register can reuse the authors' footnote numbers.
            addresses = [l for l in lines[:14] if re.match(r"^\([12]\) \d", l.text) and "@" in l.text]
            if len(addresses) == 2 and addresses[0].text[1] != addresses[1].text[1]:
                for j in range(1, len(lines) - 1):
                    if (
                        lines[j].text == "2 " + r.units[0]
                        and lines[j - 1].text.startswith("1 Collection ")
                        and lines[j + 1].text.startswith("3 Collection ")
                        and "ZooBank" in _text(lines[:12])
                    ):
                        reason = (
                            f"第 {p} 页两条作者注只给邮址和邮箱。页下博物馆属于标本收藏清单，"
                            "编号与作者注重复，所属机构待核。"
                        )
                        return _withdraw(r, [*addresses, *lines[j - 1 : j + 2]], reason)
        # In a signed newspaper portrait a researcher in the photo legend is the subject.
        if r.end == r.start and "PHOTO " in _text(page):
            for j, line in enumerate(page[:7]):
                if j + 1 >= len(page) or "@" not in page[j + 1].text:
                    continue
                signed = line.text.split()
                if len(signed) != 2 or letters(line.text) != letters(page[j + 1].text.split("@")[0]):
                    continue
                byline = [
                    u for u in r.people if u["name"].split()[::2] == signed and not u.get("affiliation")
                ]
                if len(byline) != 1:
                    continue
                owner = next(u for u in r.people if u is not byline[0])
                subject = " ".join(owner["name"].split()[::2])
                for k, t in enumerate(page):
                    if (
                        len(owner["name"].split()) == 3
                        and t.text.startswith(subject.upper() + ".")
                        and r.units[0] in t.text
                        and "PHOTO " in _text(page[k : k + 4])
                    ):
                        reason = (
                            f"第 {r.start} 页报道只给记者姓名和邮箱，照片说明中的单位属于报道对象，"
                            "记者所属机构待核。"
                        )
                        r.rename(byline[0], line.text, [line])
                        return _withdraw(
                            r, [line, *page[k : k + 3]], reason, survivor=byline[0], scope="报道"
                        )
    for j, line in enumerate(page):
        if "dans le cadre d’un contrat de l’" in line.text and len(r.units) == 2:
            funder = next((s for s in r.units if line.text.rstrip(".").endswith(s)), None)
            if not funder:
                continue
            other = next(s for s in r.units if s != funder)
            foot = [l for l in a.ocr_lines(r.start) if l.y > a.h * 0.91 and letters(l.text) == letters(other)]
            connected = [u for u in r.people if u.get("affiliation")]
            if (
                foot
                and connected
                and all(u["affiliation"] == funder and u["name"] in line.text for u in connected)
            ):
                reason = (
                    f"第 {r.start} 页的“{funder}”为项目合同方，另一单位见于刊物页脚。"
                    "以上信息无法证明作者所属机构，须核对。"
                )
                return _withdraw(r, [line, foot[0]], reason)
        if (
            line.text == "Référence électronique"
            and len(r.people) == 2
            and j + 1 < len(page)
            and len(r.units) == 1
        ):
            survivor = r.person(page[j + 1].text.split(", «")[0])
            if not survivor:
                continue
            other = next(u for u in r.people if u is not survivor)
            book = r.pages.get(r.start + 1, [])
            end = r.pages[r.end]
            if not (
                len(end) > 1
                and end[0].text == "AUTEURS"
                and r.person(end[1].text) is survivor
                and any(t.text.startswith(other["name"] + ",") for t in book[:3])
                and any(t.text == "RÉFÉRENCE" for t in book[:10])
                and any(r.person(t.text) is survivor for t in book[:10])
            ):
                continue
            for p, lines in r.pages.items():
                for k, row in enumerate(lines):
                    if (
                        k
                        and "sous la direction de" in lines[k - 1].text
                        and row.text.endswith(", " + r.units[0] + ".")
                    ):
                        reason = (
                            f"第 {p} 页的“{r.units[0]}”属于被评著作相关学位论文的导师，"
                            f"第 {r.end} 页书评作者简介只列职业和学位经历，所属机构待核。"
                        )
                        return _withdraw(
                            r, [page[j + 1], end[1], lines[k - 1], row], reason, survivor=survivor
                        )
    return False


def _empty(r):
    a = r.a
    text = a.flags["affiliations"]
    patterns = [
        (r"Ingénieur général honoraire", "仅署荣誉工程师头衔及邮址，未确认现任机构。"),
        (r"Ingénieur Principal des Eaux", "工程师职称及街道地址无法证明实际雇主。"),
        (r"Ministre fédéral chargé", "写明联邦部长职务，委员会主席为前职，未另列现任机构名称。"),
        (r"ancien directeur adjoint", "作者简介中的中心是曾任单位，另列培训经历，不足以确认现职。"),
        (r"Abéla,\s*\d{5}", "作者注在邮编前列出名称，无法区分地名与机构名。"),
        (r"moire de troisième année", "星号注为毕业论文书目信息，文后地址不足以证明作者任职。"),
    ]
    for pattern, detail in patterns:
        for p, rows in r.pages.items():
            row = next((l for l in rows if re.search(pattern, l.text, re.I)), None)
            if row:
                a.evidence["link_review"] = dict(
                    r.proof([row], "unresolved_appointment"), reason=f"第 {p} 页{detail}"
                )
                reason = a.evidence["link_review"]["reason"]
                if "Ministre fédéral" in row.text:
                    a.flags["affiliations"] = f"{reason}所属机构待核。"
                elif reason not in text:
                    a.flags["affiliations"] = text + reason
                return
    if getattr(a, "incomplete_source", None) or "原件不完整" in text:
        lines = [l for l in r.pages[r.start] if len(l.text) > 20]
        if lines:
            a.evidence["link_review"] = dict(r.proof(lines[:1], "incomplete_source"), reason=text)


_REASONS = [
    (r"Correspondance et tirés à part", "星号为通信说明，另一署名带十字符号，不能按星号确定该作者的单位。"),
    (r"^Édition électronique :", "第二位作者姓名下即进入出版说明，仅上一位署名列有机构。"),
    (r"collaboration technique de|technical assistance of", "另列技术协作者，未见其个人机构上标。"),
    (r"avec la collaboration de [A-Z]\.?\s+[A-Z]", "协作名单与作者署名分列，符号说明不能代作单位。"),
    (r"Ingénieur général du GREF \(e\.r\.\)", "该署名标明已退休，仅列个人地址。"),
    (r"Anthropologue,\s*consultante", "署名小注为人类学顾问及通信地址，另一个字母才对应机构。"),
    (r"IA-IPR honoraire", "该作者注明荣誉督学职衔，其他人的实验室不能沿用。"),
    (r"Artiste plasticienne", "署名符号注明艺术家身份和城市，未列任职机构。"),
    (r"exerce en activité libérale", "简介说明为独立执业，合作项目不能视为任职。"),
    (r"Enseignante spécialisée", "该署名注明特教教师身份，未另列学校或单位。"),
    (r"\bThésarde\b", "署名只写博士生身份，未见学校名称。"),
    (r"Senior Expert of Forest", "署名只列专业职务、国家及邮箱，不能按同列的其他单位推定。"),
    (r"Illustrations\s*:|Scénario\s*:.*Dessin", "插图或分镜另列创作署名，研究人员的单位不能直接套用。"),
    (
        r"^(?:1|\(1\))\s+(?:Le [^,.]+\. F-\d{5}|\d{1,4}, rue de )",
        "编号只对应通信地址及邮箱，未注明单位性质。",
    ),
    (r"Auteur correspondant : Dr", "通讯作者有明确联系单位，另一位署名未标机构序号。"),
    (r"^Université .{4,26}, JRP Editions", "署名下并列两个单位，没有逐人标号，不能只按顺序对应。"),
    (r"^Service historique|University of Strasbourg", "作者简介或个人资料只给出部分署名的机构。"),
    (r"^GDS du Cher|^2 GDS du Cher", "部分署名后没有上标，单位编号有跳号，不能借相邻编号补全。"),
]


def explain(r):
    """Identify the remaining uncertainty, never convert it to an absence."""
    pending = [u for u in r.people if not u.get("affiliation")]
    if not pending:
        return
    a = r.a
    blocks = []
    for p, rows in r.pages.items():
        for j, line in enumerate(rows):
            blocks.append((line, _text(rows[j : j + 2])[:380]))
        for line in a.ocr_lines(p):
            blocks.append((line, line.text[:600]))
    for pattern, detail in _REASONS:
        for line, text in blocks:
            hit = re.search(pattern, text, re.I)
            if hit:
                reason = f"第 {line.page} 页{detail}"
                proof = r.proof([line], "unresolved_appointment")
                proof.update(quote=text[max(0, hit.start() - 70) : hit.end() + 100], reason=reason)
                a.evidence["link_review"] = proof
                return
    # Prefer the signed contact line over a generic title-page explanation.
    candidates = []
    for u in pending:
        for line, text in blocks:
            if not (4 < len(line.text) < 200) or not any(s in letters(line.text) for s in _alias(u["name"])):
                continue
            rank = 0 if "@" in text or re.search(r"\b(?:rue|avenue|adresse)\b", text, re.I) else 1
            candidates.append((rank, line, text))
    if candidates:
        rank, line, text = min(candidates, key=lambda t: t[0])
        if not rank:
            desc = "署名附近另列地址或邮箱，不能仅凭联系方式确定机构。"
        elif len(r.units) > 1:
            desc = "署名与多个单位未形成可唯一核实的对应关系。"
        elif any(u.get("markers") for u in r.people):
            desc = "正文机构编号仅能核对部分作者，不能扩展给其余署名。"
        else:
            desc = "署名旁未见可归属的独立机构行，保留已核实的其他作者单位。"
        proof = r.proof([line], "unresolved_appointment")
        proof.update(reason=f"第 {line.page} 页{desc}", quote=text[:220])
        a.evidence["link_review"] = proof
    else:
        u = pending[0]
        reason = f"第 {u['page']} 页列有该署名，正文中未找到可明确对应的单位。"
        a.evidence["link_review"] = dict(
            reason=reason, page=u["page"], box=u.get("box"), quote=u["evidence"].get("line", "")[:200]
        )
