from odps import build_report as report
from odps.typography import render_work_titles
from viewer import texlite


def test_abstract_renders_book_title_without_counting_commands_as_a_difference():
    left = r"This article discusses \langle Seongsanbyeolgok\rangle and \langle Sikyeongjeong\ 20yeong\rangle."
    right = "This article discusses <Seong sanbyeolgok> and <Sikyeongjeong 20yeong>."
    result = report.compare("abstract_en", left, right, {})

    assert result[:2] == ["format", ""]
    assert result[3] == "This article discusses 〈Seongsanbyeolgok〉 and 〈Sikyeongjeong 20yeong〉."
    assert texlite(left) == result[3]


def test_wrapped_book_title_and_keyword_list_preserve_other_content():
    left = [r"$ \langle $The House That Jack Built $ \rangle $", "literature"]
    right = ["<The House That Jack Built>", "literature"]
    result = report.compare("keywords_en", left, right, {})

    assert result[:2] == ["format", ""]
    assert result[3].splitlines() == ["〈The House That Jack Built〉", "literature"]
    assert report.compare("keywords_en", left, right[:1], {})[0] == "diff"


def test_formulae_and_unpaired_commands_are_preserved():
    for value in (r"$\langle alpha, beta\rangle$", r"\(\langle alpha, beta\rangle\)",
                  r"p \langle . 0 0 1 \rangle", r"\langle x, y\rangle",
                  r"\left \langle alpha, beta \rangle", r"\langle Winter Sonata",
                  r"\langle \alpha + \beta\rangle"):
        assert render_work_titles(value) == value

    assert report.compare("abstract_en", r"The estimate was $\langle alpha\rangle$.",
                          "The estimate was alpha.", {})[0] == "diff"
