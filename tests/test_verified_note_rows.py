"""Test printed boundaries, cross-role links and the absence of invented records."""

import tempfile
import unittest
from pathlib import Path

from copy import deepcopy


from layoutx.ru import note_rows, note_roles, note_math, work_dates, reconcile
from layoutx.ru.list_evidence import synchronize_lists
from layoutx.ru.source import Article


def article(lines, language="pt", raised=None):
    data = [[35, y, 480, y + size, size, 0, j, text] for j, (text, y, size) in enumerate(lines)]
    a = Article(dict(sha256="sample", pages=[dict(w=535, h=780, lines=data, superscripts=raised or {})]), ".")
    a.language = language
    a._ocr[1] = dict(
        w=535,
        h=780,
        unified=[
            dict(uid=f"u{j}", type="Footnote", box=row[:4], main_text=row[-1]) for j, row in enumerate(data)
        ],
    )
    return a


def sample():
    text = [
        "Voir les données de la première enquête.",
        "Le paragraphe suivant est une note indépendante.",
        "Ce passage est le dernier exemple.",
    ]
    a = article(
        [("Le texte principal renvoie au rapport 2.", 165, 11)]
        + [(f"{i} {s}", 615 + 12 * i, 9) for i, s in enumerate(text, 1)],
        "fr",
        {"0": ["2", "plain"]},
    )
    notes = [dict(page=1, num=str(i), uid=f"u{i}", raw=s) for i, s in enumerate(text, 1)]
    return a, notes


def ref(i, raw, year=None):
    return dict(style="authoryear", num=None, page=1, uid=f"u{i}", year=year, raw=raw)


_CASES_TEST_NO_GUESS_FROM_GAP_ALONE = ["missing_reading", "numbered_ref", "incomplete", "manual", "duplicate"]

_CASES_TEST_CORRECT_YEAR_ONLY_WITH_ONE_COMPLETE_PRINTED_ENTRY = [
        (
            "Автор А. Статья о речевой практике. Журнал исследований. 2018. Т. 20. № 6. С. 3–40. DOI: 10.1234/rev.2019.226",
            "2018",
            "ru",
        ),
        ("Belmonte, J. Le récit et la lecture. Revue du Nord, 2011. Consulté le 11 juin 2019.", "2011", "fr"),
        (
            "LIMA, Ana. Estudos de natureza e sociedade. São Paulo, 2005. Disponível em: https://example/2019.",
            "2005",
            "pt",
        ),
    ]

_CASES_TEST_JOIN_TO_NEXT_PAGE_PRESERVES_NATURAL_CONTINUATIONS = [".", " de", " (voir", " et", " p."]

_CASES_TEST_PORTUGUESE_SCALE_OR_ISOTOPE_NUMBERS_BELONG_TO_THE_SAME_NOTE = [
        ("* RMN 13C, 1H-1H-COSY", [("*", "RMN 13C"), ("1", "H"), ("1", "H-COSY")], "isotopes"),
        (
            "2 Notas atribuídas ao caso; 5 – aprovação máxima; 1 – desaprovação máxima.",
            [("2", "Notas atribuídas ao caso"), ("5", "aprovação máxima"), ("1", "desaprovação máxima.")],
            "rating_scale",
        ),
    ]

_CASES_TEST_UNDATED_PROCEEDINGS_ATTRIBUTION_REMAINS_A_CANDIDATE = ["verified", "single_reading", "different_article", "existing_note", "repeated"]


class VerifiedNoteRowsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_bracketed_gap_with_independent_printed_callout(self):
        a, notes = sample()
        m = dict(footnote_refs=[notes[0], notes[2]])
        note_rows.apply(a, m, "fr")
        assert [str(v["num"]) for v in m["footnote_refs"]] == ["1", "2", "3"]
        assert m["footnote_refs"][1]["raw"] == notes[1]["raw"]
        assert a.evidence["printed_notes"]["changes"][0]["call"]["page"] == 1
        old = deepcopy(m)
        note_rows.apply(a, m, "fr")
        assert m == old

    def test_merged_tail_has_to_be_accounted_for(self):
        a, notes = sample()
        first = notes[0]["raw"]
        notes[0]["raw"] += " <sup>2</sup> " + notes[1]["raw"]
        m = dict(footnote_refs=notes)
        note_rows.apply(a, m, "fr")
        assert m["footnote_refs"][0]["raw"] == first
        assert a.evidence["printed_notes"]["changes"][0]["before"].endswith(notes[1]["raw"])
        a, notes = sample()
        notes[0]["raw"] += " <sup>2</sup> seulement une hypothèse."
        prior = deepcopy(notes)
        m = dict(footnote_refs=notes)
        note_rows.apply(a, m, "fr")
        assert m["footnote_refs"] == prior

    def test_no_guess_from_gap_alone(self):
        for _case_index, reason in enumerate(_CASES_TEST_NO_GUESS_FROM_GAP_ALONE):
            with self.subTest(reason=reason):
                a, notes = sample()
                m = dict(footnote_refs=[notes[0], notes[2]])
                if reason == "missing_reading":
                    a._ocr[1]["unified"][2]["main_text"] = ""
                if reason == "numbered_ref":
                    m["references"] = [dict(notes[1], style="numbered")]
                if reason == "incomplete":
                    a.incomplete_source = True
                if reason == "manual":
                    m["footnote_refs"][0]["manual"] = True
                if reason == "duplicate":
                    m["footnote_refs"].append(notes[0].copy())
                old = deepcopy(m)
                reconcile.apply(a, m, "fr")
                assert m == old

    def test_all_related_lists_hold_when_one_is_curated(self):
        for key in ("citation_spans", "footnote_refs", "references"):
            a, notes = sample()
            m = dict(footnote_refs=[notes[0], notes[2]])
            old = deepcopy(m)
            reconcile.apply(a, m, "fr", protected=[key])
            assert m == old

    def test_biography_is_not_a_work_and_access_year_is_not_a_publication(self):
        bio = "José Ribeiro é professor do Departamento de Estudos Literários da Universidade de São Paulo e pesquisador do programa de pós-graduação."
        works = [
            "RIBEIRO, José. Uma história dos livros e dos leitores. Lisboa, 2009a.",
            "RIBEIRO, José. Entre fontes e citações. São Paulo: Editora, 2009b. Disponível em: http://exemplo.pt/. Acesso em: 2020.",
            bio,
            "SANTOS, Luísa. Outros livros. Porto: Editora Acadêmica, 2010.",
        ]
        a = article([(s, 80 + i * 45, 9) for i, s in enumerate(works)])
        entries = [ref(i, s, "2020" if i == 1 else None) for i, s in enumerate(works)]
        span = dict(
            page=1,
            authors=["Ribeiro"],
            year="2009b",
            citation_text="Ribeiro, 2009a, 2009b",
            linked_refs=[dict(uid="u2", index=2, num=None)],
        )
        m = dict(
            authors=[dict(name="José Ribeiro")],
            references=entries,
            citation_spans=[span, dict(span, year="2020", citation_text="Ribeiro, 2020")],
        )
        note_roles.apply(a, m, "pt")
        assert len(m["references"]) == 3
        assert [v["index"] for v in m["citation_spans"][0]["linked_refs"]] == [0, 1]
        assert not m["citation_spans"][1]["linked_refs"]
        assert m["citation_spans"][1]["confidence"] == "unlinked"
        assert "citations_or_footnotes" in a.flags
        assert a.evidence["note_roles"]["separation"]["old_rows"]["2"]["raw"] == bio
        work_dates.apply(a, m, "pt")
        assert m["references"][1]["year"] == "2009"
        assert m["references"][1]["year_evidence"]["printed"] == "2009b"
        assert m["references"][1]["raw"] == works[1]

    def test_correct_year_only_with_one_complete_printed_entry(self):
        for _case_index, (text, year, lang) in enumerate(_CASES_TEST_CORRECT_YEAR_ONLY_WITH_ONE_COMPLETE_PRINTED_ENTRY):
            with self.subTest(text=text, year=year, lang=lang):
                a = article([(text, 63, 9)], lang)
                r = ref(0, text, "2019")
                m = {"references": [r]}
                work_dates.apply(a, m, lang)
                assert r["year"] == year
                assert a.evidence["reference_years"]["changes"][0]["before"] == "2019"
                dup = article([(text, 63, 9), (text, 75, 9)], lang)
                r = ref(0, text, "2019")
                work_dates.apply(dup, {"references": [r]}, lang)
                assert r["year"] == "2019"

    def test_year_ambiguity_secondary_work_and_curated_rows_are_untouched(self):
        for fragment in (
            "Conferência de 2003. Edição, 2010.",
            "Lei 1234/2003.",
            "Arquivo histórico de 2002–2003.",
            "Vol. 1988.",
        ):
            r = ref(
                0,
                f"SILVA, Laura. Estudos da história brasileira. {fragment} Disponível em: https://example/. Acesso em: 2020.",
                "2020",
            )
            assert not work_dates.proposal(r)
        clean = "SILVA, Laura. Estudos da história brasileira. Porto, 2011. Disponível em: https://example/. Acesso em: 2020."
        assert not work_dates.proposal(dict(ref(0, clean, "2020"), manual=True))
        assert not work_dates.proposal(ref(0, clean + " Outro. Nova publicação. 2017. https://example/", "2020"))
        a = article([(clean, 82, 9)])
        r = ref(0, clean, "2020")
        work_dates.apply(
            a, {"references": [r], "citation_spans": [dict(year="2020", linked_refs=[dict(index=0)])]}, "pt"
        )
        assert r["year"] == "2020"

    def test_proven_expression_requires_two_readings_and_matching_prose(self):
        s = "В опыте измерялась величина %s, все остальные параметры оказались совершенно одинаковыми."
        raw = s % "(�2, �5)"
        t = s % r"$(\delta_2-\delta_5,\sigma^n)$"
        a = article([("1 " + raw, 650, 10)], "ru")
        b = a._ocr[1]["unified"][0]
        b["readings"] = [
            {"ch": "first", "text": "1 " + t},
            {"ch": "second", "text": "<sup>1</sup> " + t.replace("delta_5", "delta_6")},
        ]
        m = dict(footnote_refs=[dict(page=1, num="1", raw=raw, uid=b["uid"])])
        note_math.apply(a, m, "ru")
        assert not a.changes
        b["readings"][1]["text"] = "<sup>1</sup> " + t
        note_math.apply(a, m, "ru")
        assert m["footnote_refs"][0]["raw"] == t
        assert a.evidence["formula_notes"]["changes"][0]["before"]["raw"] == raw

    def test_broken_character_never_silently_passes(self):
        a, notes = sample()
        notes[0]["raw"] += "□"
        m = {"footnote_refs": notes}
        reconcile.apply(a, m, "fr")
        assert "citations_or_footnotes" in a.flags
        assert a.evidence["unresolved_glyphs"]["items"][0]["page"] == 1

    def test_count_updates_keep_previous_diagnostic_and_alarms(self):
        a, notes = sample()
        m = {
            "footnote_refs": notes,
            "footnote_ref_validation": {
                "entry_count": 1,
                "region_excluded_ref_pages": [1, 2],
                "dup_alarm": ["old"],
            },
            "citation_spans": [{"kind": "numeric", "linked_notes": [{"index": 0}]}],
        }
        audit = {"cspan": {"entry_count": 2}}
        history = {}
        synchronize_lists(
            m,
            audit,
            {"footnote_refs": "fr_verified_note_band", "citation_spans": "fr_verified_note_roles"},
            history,
        )
        assert m["footnote_ref_validation"] == dict(
            entry_count=3, per_page={"1": 3}, candidate_blocks=3, region_excluded_ref_pages=[2], dup_alarm=["old"]
        )
        assert history["footnote_ref_validation"]["entry_count"] == 1
        assert audit["cspan"]["entry_count"] == 1 and audit["cspan"]["linked_note_count"] == 1
        assert history["cspan"]["entry_count"] == 2

    def test_discard_duplicate_only_when_located_and_supported_by_print(self):
        from layoutx.ru.note_edges import _same_number

        a, notes = sample()
        n = notes[0]
        twin = deepcopy(n)
        pair = [(0, n), (1, twin)]
        assert not _same_number(a, pair, [n, twin], {})
        n["box"] = twin["box"] = [35, 627, 480, 636]
        assert _same_number(a, pair, [n, twin], {}) == (0, "same_location")
        twin["uid"] = "other"
        assert not _same_number(a, pair, [n, twin], {})

    def test_join_to_next_page_preserves_natural_continuations(self):
        for _case_index, stop in enumerate(_CASES_TEST_JOIN_TO_NEXT_PAGE_PRESERVES_NATURAL_CONTINUATIONS):
            with self.subTest(stop=stop):
                from layoutx.ru.note_edges import _boundary

                text = "Ce texte appartient aux notes" + stop
                body = "Un passage distinct commence en haut de la page qui suit."
                a = article([("1 " + text, 620, 9)], "fr")
                head = [dict(main_text=body, uid="u3")]
                support = {"ch1": [dict(text=text, box=[30, 620, 450, 631])]}
                n = dict(page=1, num="1", raw=text + " " + body)
                res = _boundary(a, 1, n, head, support)
                if stop == ".":
                    assert res[0] == text and res[2]["next_uid"] == "u3"
                    n["page_end"] = 2
                    assert not _boundary(a, 1, n, head, support)
                else:
                    assert res is None

    def test_bis_requires_distinct_source_block_as_well_as_printed_call(self):
        from layoutx.ru.note_edges import _bis

        one = "Première précision sur le recueil."
        bis = "Une seconde précision est ajoutée."

        def run(call, own_block=True):
            a = article([(call, 180, 11), ("12 " + one, 640, 9), ("12bis " + bis, 655, 9)], "fr")
            if not own_block:
                a._ocr[1]["unified"].pop()
            x = dict(page=1, num="12", uid="u1", box=[35, 640, 480, 649], raw=one)
            rows = [dict(x, raw=one + " 12bis " + bis), x]
            return _bis(a, 1, 12, list(enumerate(rows)), rows, "fr")

        assert not run("Le recueil.")
        assert not run("Le recueil12bis.", False)
        result = run("Le recueil12bis.")
        assert result[3]["uid"] == "u2" and result[3]["num"] == "12bis"

    def test_portuguese_scale_or_isotope_numbers_belong_to_the_same_note(self):
        for _case_index, (text, inputs, kind) in enumerate(_CASES_TEST_PORTUGUESE_SCALE_OR_ISOTOPE_NUMBERS_BELONG_TO_THE_SAME_NOTE):
            with self.subTest(text=text, inputs=inputs, kind=kind):
                from layoutx.ru.note_edges import _scales

                a = article([(text, 641, 9)])
                b = a.ocr(1)["unified"][0]
                values = list(enumerate([dict(num=x, raw=y) for x, y in inputs]))
                assert _scales(a, 1, b, values, "pt")[0] == kind
                assert not _scales(a, 1, b, values, "fr")
                values[-1][1]["num"] = "7"
                assert not _scales(a, 1, b, values, "pt")

    def test_century_suffix_requires_two_channels_and_no_real_link(self):
        from layoutx.latin.note_call_context import classify

        a = article([("Au XVe siècle dans la région.", 160, 11)], "fr")
        span = dict(page=1, uid="u0", citation_text="6", kind="numeric", sentence="Au XV 6 siècle", offset=[6, 7])
        issue = [dict(page=1, index=0, quote="6")]
        readings = [dict(ch="one", text="Au XV<sup>e</sup> siècle")]
        a._ocr[1]["unified"][0]["readings"] = readings
        assert not classify(a, [span, {}], issue)
        readings.append(dict(ch="two", text="Au XVe siècle"))
        assert classify(a, [span, {}], issue)[0]["role"] == "century"
        assert not classify(a, [span], issue)
        for k in ("linked_refs", "linked_notes", "manual", "source_review"):
            assert not classify(a, [{**span, k: [1]}, {}], issue)

    def test_attribution_is_more_than_a_calendar_year_or_surname(self):
        from layoutx.latin.french_attributions import _parts

        assert not list(_parts("Le 10 juin 1997, Dupont a traversé la rue.", []))
        q = "Le rapport Dupont, édité en octobre 1997, indique que ce projet reste ouvert."
        x, y, names, year, refs = next(_parts(q, []))
        assert q[x:y] == "rapport Dupont, édité en octobre 1997"
        assert (names, year, refs) == (["Dupont"], "1997", [])
        assert next(_parts("loi du 7 mai 1 9 9 9", []))[3] == "1999"

    def test_russian_printed_citations_refresh_zero_count_keep_the_history(self):
        from layoutx.ru.list_evidence import synchronize_supplements

        au = {"cspan": {"entry_count": 0}}
        m = {"citation_spans": [dict(kind="numeric", linked_refs=[{"index": 0}])]}
        synchronize_supplements(m, au, {"citation_spans": "ru_printed_citation"})
        assert au["cspan"]["entry_count"] == au["cspan"]["linked_count"] == 1
        assert au["pre_ru"]["cspan"] == {"entry_count": 0}

    def test_bibliographic_year_at_same_location_is_not_a_second_citation(self):
        from layoutx.ru import bibliography_mentions

        text = "Martin (2018) Étude du langage contemporain et de son origine. Paris, Librairie du centre."
        a = article([(text, 221, 9)], "fr")
        b = a._ocr[1]["unified"][0]
        b["readings"] = [{"ch": "first", "text": text}]
        work = dict(uid="u0", raw=text, page=1, style="authoryear")
        s = dict(
            uid="u0",
            kind="narrative",
            sentence=text[: text.index(".") + 1],
            citation_text="Martin (2018)",
            year="2018",
            page=1,
        )
        real = dict(s, uid="u9", sentence="Selon Martin (2018), de nombreux exemples sont attestés.")
        m = dict(references=[work, dict(work, uid="another")], citation_spans=[real, s])
        original = deepcopy(m)
        bibliography_mentions.apply(a, m, "fr")
        assert m == original
        b["readings"].append({"ch": "second", "text": text})
        for marker in [
            {"manual": True},
            {"linked_notes": [{"index": 0}]},
            {"source_review": True},
            {"uid": "other"},
        ]:
            data = deepcopy(original)
            data["citation_spans"][1].update(marker)
            bibliography_mentions.apply(a, data, "fr")
            assert len(data["citation_spans"]) == 2
        bibliography_mentions.apply(a, m, "fr")
        assert m["citation_spans"] == [real] and m["references"] == original["references"]
        assert a.evidence["bibliographic_mentions"]["changes"][0]["original"] == s
        bibliography_mentions.apply(a, m, "fr")
        assert m["citation_spans"] == [real]

    def test_former_post_requires_the_complete_box_and_two_readings(self):
        from layoutx.latin import signature_scope as sg

        body = "Le colonel André MARTIN est ancien directeur adjoint du Centre"
        school = "de recherche de l’École des officiers de la gendarmerie nationale,"
        last = "auditeur de la 14e session du CHEMI."
        a = article([("Colonel André MARTIN", 120, 11)], "fr")
        b = article([(body, 631, 9), (school, 643, 9), (last, 655, 9)], "fr")
        a.pages.extend(b.pages)
        a._ocr[2] = b._ocr[1]
        a.flags["affiliations"] = "需核"
        readings = [dict(ch="one", text=" ".join([body, school, last]))]
        a._ocr[2]["unified"][0]["readings"] = readings
        person = dict(name="André Martin", page=1)
        m = dict(authors=[person], affiliations=[])
        proof = dict(rule="fr_unresolved_appointment", page=2)
        sg._former_role(a, m, person, 1, 2, proof)
        assert "affiliations" not in a.absences
        readings.append(dict(ch="two", text=" ".join([body, school, last])))
        sg._former_role(a, m, person, 1, 2, proof)
        assert a.absences["affiliations"]["pages"] == [1, 2]
        assert a.evidence["affiliations"]["scope_review"]["previous_warning"] == "需核"

    def test_undated_proceedings_attribution_remains_a_candidate(self):
        for _case_index, mode in enumerate(_CASES_TEST_UNDATED_PROCEEDINGS_ATTRIBUTION_REMAINS_A_CANDIDATE):
            with self.subTest(mode=mode):
                from layoutx.latin.pt_review import _conference_mention

                text = "As forças aplicadas basearam-se no trabalho de Almeida et al. em outra análise."
                a = article([(text, 200, 9)])
                b = a.ocr(1)["unified"][0]
                b.update(type="Text", readings=[dict(ch=ch, text=text) for ch in ("first", "second")])
                if mode == "single_reading":
                    b["readings"].pop()
                m = {"abstract": dict(uid="u0", page=1, value=text)}
                if mode == "existing_note":
                    m["footnote_refs"] = [dict(uid="n0", page=1)]
                if mode == "different_article":
                    m["abstract"]["uid"] = "elsewhere"
                if mode == "repeated":
                    m["abstract"]["value"] += text
                _conference_mention(a, m, a.rows(1), a.rows(1))
                if mode != "verified":
                    assert "citation_spans" not in m
                    return
                span = m["citation_spans"][0]
                i, j = span["offset"]
                assert span["sentence"][i:j] == "Almeida et al."
                assert span["year"] is None and not span["linked_refs"] and span["source_review"]
                assert span["uid"] == "u0" and span["confidence"] == "unlinked"
