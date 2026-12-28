from copy import deepcopy

from layoutx.ru.source import Article, Line

try:
    from layoutx.latin import field_evidence as fields
except ImportError:
    import field_evidence as fields


def page(*rows):
    return {
        "w": 520,
        "h": 800,
        "lines": [[23, y, 301, y + 11, 8, 0, i, text] for i, (y, text) in enumerate(rows)],
    }


def member(p, y, text):
    return Line(p, 21, y, 331, y + 10, 9, 0, 0, text)


def article(tmp_path, *pages):
    return Article({"sha256": "sample", "pages": list(pages)}, tmp_path)


def proofs(monkeypatch, by_page):
    def members(a, p):
        for channel in ("one", "two"):
            for y, line in by_page.get(p, []):
                yield channel, member(p, y, line)

    monkeypatch.setattr(fields, "members", members)


def test_series_number_is_not_changed_by_a_single_suggestive_cover(tmp_path, monkeypatch):
    old = "Historia. Revue de l’école doctorale Sciences et histoire ED 912"
    a = article(tmp_path, page((201, old)), page(), page(), page())
    head = [(29, "Historia"), (60, "Revue de l’École doctorale ED 406")]
    proofs(monkeypatch, {2: head})
    m = {"journal": {"value": old}}
    fields.apply(a, m, "fr")
    assert m["journal"]["value"] == old and not a.changes
    proofs(monkeypatch, {2: head, 4: head})
    fields.apply(a, m, "fr", protected={"journal"})
    assert m["journal"]["value"] == old and not a.changes
    fields.apply(a, m, "fr")
    assert m["journal"]["value"].endswith("ED 406")
    assert "ED 912" in a.flags["journal"]
    assert [t["page"] for t in a.evidence["printed_field_review"]["journal"]["printed"]] == [2, 4]


def test_issue_wide_abstract_directory_does_not_fill_this_article(tmp_path, monkeypatch):
    old = "Historia. Revue de l’école doctorale Sciences et histoire ED 912"
    a = article(tmp_path, page((201, old)), page(), page(), page())
    head = [(31, "Historia"), (61, "Revue de l’École doctorale ED 406")]
    title = "L’invention de la montagne et des paysages ruraux"
    proofs(monkeypatch, {2: head, 4: head})
    a.ocr_lines = lambda p: [
        member(p, 310, title),
        member(p, 655, "RÉSUMÉS, MOTS CLÉS ET BIOGRAPHIES DES AUTEURS"),
    ]
    a.absences = {"keywords": {"reason": "未列"}, "abstract": {"reason": "未列"}}
    m = {"journal": {"value": old}, "title": {"value": title}, "abstract": {"value": None}, "keywords": []}
    fields.apply(a, m, "fr")
    assert "整刊目录" in a.absences["abstract"]["reason"]
    assert not m["keywords"] and not m["abstract"]["value"]
    assert "keywords" not in a.flags


def test_shared_page_different_authors_do_not_share_addresses(tmp_path, monkeypatch):
    unit = "Office national des forêts de montagne"
    text = unit + " - 5 rue du Bois 12020 Gap cedex"
    pages = [
        page((118, "par Jacques MARTIN *"), (626, "* " + unit), (638, "- 5 rue du Bois 12020 Gap cedex")),
        page((135, "par Claire ROUX *"), (658, "* Agence des Forêts urbaines")),
    ]
    a = article(tmp_path, *pages)
    a.evidence["note_credits"] = {"notes": []}
    proofs(monkeypatch, {1: [(623, text)]})
    other = {"page": 2, "num": "*", "raw": "Agence des Forêts urbaines 87002 Paris cedex"}
    m = {"authors": [{"name": "Jacques Martin", "affiliation": unit}], "footnote_refs": [other]}
    fields.apply(a, m, "fr")
    assert [q["page"] for q in m["footnote_refs"]] == [1, 2]
    assert m["footnote_refs"][1] == other
    assert m["authors"][0]["affiliation"] == unit
    assert fields._CITE in a.flags
    before = deepcopy((m, a.flags, a.evidence))
    fields.apply(a, m, "fr")
    assert before == (m, a.flags, a.evidence)


def test_street_not_a_note_number_and_ambiguous_initials_get_review(tmp_path, monkeypatch):
    sign = "par Jeanne-Marie PETIT (*) et Paul Didier (**)"
    x = "Centre des Sciences régionales"
    y = "Institut des Sciences naturelles"
    first = x + ", Université de l’Est, 3 rue des Pins, 01022 Metz cedex"
    second = y + ", 26 boulevard du Général, 45114 Orléans cedex"
    a = article(
        tmp_path,
        page((105, "D.M. Petit, P. Didier")),
        page(
            (172, sign),
            (631, "* " + x + ", Université de l’Est,"),
            (642, "3 rue des Pins, 01022 Metz cedex"),
            (661, "** " + y + ","),
            (673, "26 boulevard du Général, 45114 Orléans cedex"),
        ),
    )
    proofs(monkeypatch, {2: [(172, sign), (631, first), (661, second)]})
    ybad = y + ", 2"
    m = {
        "authors": [
            {"name": "D.M. Petit", "markers": ["*"], "affiliation": x},
            {"name": "Paul Didier", "markers": ["**"], "affiliation": ybad},
        ],
        "affiliations": [x, ybad],
        "footnote_refs": [{"num": "26", "page": 2, "raw": "boulevard du Général, 45114 Orléans cedex"}],
    }
    old = deepcopy(m)
    fields.apply(a, m, "fr", protected={"authors"})
    assert m == old
    m["citation_spans"] = [{"linked_notes": [{"index": 0}]}]
    fields.apply(a, m, "fr")
    assert m["footnote_refs"] == old["footnote_refs"]
    m["citation_spans"] = []
    fields.apply(a, m, "fr")
    assert [r["num"] for r in m["footnote_refs"]] == ["*", "**"]
    assert m["authors"][0]["name"] == "Jeanne-Marie Petit" and "authors" in a.flags
    assert m["affiliations"] == [x + ", Université de l’Est", y]
    assert m["authors"][1]["affiliation"] == y
    assert a.evidence["printed_field_review"]["signed"]["before"]["authors"] == old["authors"]
