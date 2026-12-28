"""Synthetic tests for the supplementary keyword boundary checks."""

from copy import deepcopy

from layoutx.latin import keyword_lines as ek
from layoutx.ru.source import Article


def _article(meta, entries, language="pt"):
    native = []
    blocks = []
    for index, (y, text) in enumerate(entries):
        location = [52, y, 511, y + 9]
        native.append([*location, 9, 0, index, text])
        blocks.append(
            {
                "uid": f"u0_{index}",
                "box": location,
                "main_text": text,
                "members": {source: [{"text": text, "box": location}] for source in ("dots", "paddle")},
            }
        )
    a = Article({"sha256": "a" * 64, "pages": [{"w": 600, "h": 800, "lines": native}]}, ".")
    a.profile = a.language = language
    a._ocr = {1: {"w": 600, "h": 800, "unified": blocks}}
    for k in ("abstract", "abstract_en", "keywords", "keywords_en"):
        if meta.get(k):
            a.evidence[k] = {"page": 1, "page_end": 1, "quote": str(meta[k])[:300], "rule": "pdf_marked"}
    return a


def _bilingual():
    return {
        "authors": [],
        "abstract": {"value": "O texto trata de vibração e de madeira."},
        "abstract_en": {
            "value": "We tested the timber structures and compared the results of the vibration analysis in the laboratory."
        },
        "keywords": ["madeira", "vibração", "ensaios"],
        "keywords_en": [],
    }


def test_ocr_consensus_must_keep_language():
    meta = _bilingual()
    a = _article(meta, [(400, "Keywords: timber structures, vibration, analysis"), (422, "1 Introdução")])
    ek.apply(a, meta)
    assert meta["keywords_en"] == ["timber structures", "vibration", "analysis"]
    assert a.evidence["keywords_en"]["readings"] == ["dots", "paddle"]
    assert "Introdução" not in meta["keywords_lines"][-1]


def test_an_english_heading_does_not_translate_a_local_list():
    for raw in (
        "Keywords: madeira, vibração, ensaios",
        "Keywords: história, ecologia, educação",
        "the following keywords: timber, vibration, analysis",
    ):
        meta = _bilingual()
        a = _article(meta, [(400, raw)])
        before = deepcopy(meta)
        ek.apply(a, meta)
        assert meta == before


def test_one_ocr_reading_cannot_fill_a_missing_list():
    meta = _bilingual()
    a = _article(meta, [(400, "Keywords: timber structures, vibration, analysis")])
    del a._ocr[1]["unified"][0]["members"]["paddle"]
    ek.apply(a, meta)
    assert not meta["keywords_en"]


def test_verified_keyword_suffix_removed_only_from_english_abstract():
    meta = _bilingual()
    old = deepcopy(meta)
    raw = "Keyworks: timber structures, vibration, analysis."
    meta["abstract_en"]["value"] += " " + raw
    a = _article(meta, [(420, raw)])
    ek.apply(a, meta)
    assert meta["abstract_en"]["value"] == old["abstract_en"]["value"]
    assert meta["abstract"] == old["abstract"]


def test_combined_headings_separate_both_languages_or_neither():
    primary = (
        "La mesure des contractions pendant la grossesse a permis de distinguer les effets de la fréquence."
    )
    english = "Measuring contractions during pregnancy allowed us to distinguish the effects of frequency."
    for header in ("abstract and key words", "abstract"):
        fr = "fréquence, signal, grossesse."
        en = "frequency, signal, pregnancy."
        meta = {
            "keywords": [],
            "keywords_en": [],
            "abstract": {"value": primary + " " + fr},
            "abstract_en": {"value": english + " " + en},
        }
        a = _article(
            meta,
            [
                (100, "résumé et mots clés"),
                (115, primary),
                (140, fr),
                (175, header),
                (190, english),
                (215, en),
            ],
            "fr",
        )
        a.absences["keywords"] = {"reason": "not seen"}
        ek.apply(a, meta)
        if header == "abstract":
            assert not meta["keywords"] and not meta["keywords_en"]
            assert "keywords" in a.absences
        else:
            assert meta["keywords"] == ["fréquence", "signal", "grossesse"]
            assert meta["keywords_en"] == ["frequency", "signal", "pregnancy"]
            assert meta["abstract"]["value"] == primary and meta["abstract_en"]["value"] == english
            assert "keywords" not in a.absences


def test_complete_line_stops_before_doi_and_preserves_uncertainty():
    meta = _bilingual()
    meta["keywords_en"] = ["timber structures", "vibration"]
    a = _article(
        meta, [(400, "Keywords: timber structures, vibration, analysis. DOI - https://doi.example/a")]
    )
    a.flags["keywords_en"] = "unresolved"
    ek.apply(a, meta)
    assert a.flags["keywords_en"] == "unresolved"
    assert len(meta["keywords_en"]) == 2
    del a.flags["keywords_en"]
    ek.apply(a, meta)
    assert meta["keywords_en"] == ["timber structures", "vibration", "analysis"]
    before = deepcopy(meta)
    ek.apply(a, meta)
    assert before == meta


def test_existing_english_footer_is_removed_but_its_location_survives():
    meta = _bilingual()
    meta["keywords_en"] = ["analysis", "structure", "policy Géographique: France"]
    a = _article(meta, [(400, "Keywords: analysis, structure, policy"), (415, "Géographique: France")], "fr")
    a.evidence["keywords_en"]["quote"] = "analysis, structure, policy Géographique: France"
    ek.apply(a, meta)
    assert meta["keywords_en"] == ["analysis", "structure", "policy"]
    assert a.evidence["keywords_en"]["page"] == 1
    assert meta["keywords"] == ["madeira", "vibração", "ensaios"]


def test_conflicting_secondary_readings_are_not_treated_as_votes_by_line_count():
    meta = _bilingual()
    a = _article(meta, [(400, "Keywords: timber structures, vibration, analysis")])
    block = a._ocr[1]["unified"][0]["members"]
    block["dots"].extend(deepcopy(block["dots"]))
    block["paddle"][0]["text"] = "Keywords: timber structures, vibration, measurements"
    ek.apply(a, meta)
    assert not meta["keywords_en"]
