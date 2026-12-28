"""Only dated books and complete links in the annotated resource column."""

from layoutx.ru.bibliography import _teaching_resources
from layoutx.ru.source import Article


def resources(year="2017", distance=12):
    lines = [
        [64, 90, 270, 100, 10, 16, 1, "Образовательные ресурсы:"],
        [64, 102, 270, 112, 10, 4, 2, "Сайт музея — https://example.org"],
        [64, 102 + distance, 270, 112 + distance, 10, 4, 3, "Петров И. А. Учебник."],
        [53, 114 + distance, 270, 124 + distance, 10, 4, 4, f"Москва, {year}. 112 с."],
        [334, 116, 540, 126, 10, 4, 5, "Посторонний текст другой колонки."],
        [64, 126 + distance, 270, 136 + distance, 10, 16, 6, "Задачи:"],
    ]
    a = Article({"sha256": "a" * 64, "pages": [{"w": 600, "h": 800, "lines": lines}]}, ".")
    return [s for _, _, s in _teaching_resources(a, a.rows(1))]


def test_resource_column_stops_at_next_heading():
    assert resources() == [
        "Сайт музея — https://example.org",
        "Петров И. А. Учебник. Москва, 2017. 112 с.",
    ]


def test_no_distant_or_incomplete_book():
    assert resources(year="") == []
    assert resources(distance=50) == []
