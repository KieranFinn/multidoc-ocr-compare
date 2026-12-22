import unittest

from metapy.issue import _latin_biblio_overrides


class RussianVolumeTests(unittest.TestCase):
    def read(self, header):
        res = {k: {"value": None} for k in ("volume", "issue", "year", "pages")}
        _latin_biblio_overrides(res, [(1, "header", header)], "ru")
        return res["volume"]["value"], res["issue"]["value"]

    def test_abbreviated_volume_with_issue(self):
        self.assertEqual(self.read("Журнал Т. 12. № 3"), (12, 3))

    def test_volume_is_not_an_issue(self):
        for text in ["Т. 7", "ТОМ 7"]:
            with self.subTest(text=text):
                self.assertEqual(self.read("Вестник " + text), (7, None))

    def test_combined_volume_issue(self):
        self.assertEqual(self.read("Журнал, 12(3-4)"), (12, "3-4"))
