"""Reconciliation must be reproducible from local inputs, even without ODPS."""

from types import SimpleNamespace
from unittest import TestCase

from localblocks import reference_coverage as cov
from localblocks import reference_inventory as inv
from localblocks import reference_sections as sec


class Sheet:
    rotation = 0
    rect = SimpleNamespace(width=1000, height=1000)

    def __init__(self):
        self.lines = []

    def get_text(self, mode, flags):
        return {"blocks": [{"lines": self.lines}]}


def example(*pages):
    """Page coordinates and OCR readings are independent input channels."""
    pdf = []
    ocr = {}
    refs = {}
    for p, parts in enumerate(pages, 1):
        pg = Sheet()
        pdf.append(pg)
        units = []
        ocr[p] = {"w": 1000, "h": 1000, "unified": units}
        for i, (uid, text, *opts) in enumerate(parts):
            x = opts[0] if opts else 120
            box = [x, 160 + i * 58, 814, 185 + i * 58]
            pg.lines.append({"bbox": box, "spans": [{"text": text}]})
            reads = [{"ch": c, "text": text} for c in ("mineru", "dots", "paddle")]
            u = {
                "uid": uid,
                "box": box,
                "main_text": text,
                "readings": reads,
                "type": "Section-header" if uid.startswith("h") else "Text",
                "members": {v["ch"]: [{"box": box, "text": text}] for v in reads},
            }
            units.append(u)
            refs[uid] = {"raw": text, "uid": uid, "box": box, "num": None, "page": p, "style": "authoryear"}
    return pdf, ocr.__getitem__, refs


HEAD = ("h", "참고문헌")
A = ("a", "김서희(2019). 문화재의 역사와 활용, 자료연구, 11(2), 34-51.")
B = ("b", "최기성(2022). 문헌 분석과 문학 연구. 한국어교육, 19(3), 10-25.")
C = ("c", "이용진(2023). 중세 문헌에 관한 연구. 서울대학교 대학원.")
D = ("d", "Jones, D. (2020). Histories of the library. Archives, 12(3), 40-54.")


def process(pdf, page, refs, names):
    rows = [refs[uid] for uid in names]
    audit = {
        "references": [{"page": r["page"], "uid": r["uid"], "basis": "existing"} for r in rows],
        "layout_reference_region": {"entry_count": len(rows), "region_pages": [1]},
        "reference_print": {"events": [{"index": 1, "proof": {"column": 1}}]},
        "reference_members": {"groups": [{"begin": 0, "count": 2, "joins": [{"at": 0, "adjacent": True}]}]},
    }
    meta = {"references": rows}
    cov.reconcile(meta, audit, page, pdf, sec._parsed)
    return meta["references"], audit


class PrintedInventory(TestCase):
    def test_catalogue_and_true_cross_page_website(self):
        line = "“Art history”, Art dictionary, 2023년 4월 20일 검색"
        next_url = "(https://dictionary.example.org/query?q=art+history&lang=en)"
        extra = "김교수, 문화유산원, 「불교미술」, 2023. 3, 2024년 1월 2일 검색(http://museum.example.org/b)"
        link = "“문화유산”, 2023년 4월 20일 검색(http://museum.example.org/a)"
        pdf, page, refs = example(
            [HEAD, ("classic", "『菩薩善戒經』(T30)"), A, ("more", "『景德傳燈錄』(T51)"), B, ("site", line)],
            [("tail", next_url, 183), ("kept", link), ("end", extra), ("stop", "Abstract"), C],
        )
        refs["site"]["raw"] += extra
        # Simulate the oversized cross-page bounding rectangle in the unified layer.
        page(1)["unified"][-1]["box"] = [120, 88, 814, 900]
        rows, audit = process(pdf, page, refs, ["a", "site", "b", "kept"])
        self.assertEqual([r["uid"] for r in rows], ["classic", "a", "more", "b", "site", "kept", "end"])
        self.assertTrue(rows[4]["raw"].endswith(next_url))
        self.assertNotIn(extra, rows[4]["raw"])
        self.assertEqual(rows[0]["title"], "菩薩善戒經")
        self.assertEqual(rows[2]["title"], "景德傳燈錄")
        self.assertIsNone(rows[4]["year"])
        self.assertIs(rows[1], refs["a"])
        self.assertEqual(rows[5]["raw"], link)
        self.assertEqual(audit["layout_reference_region"]["region_pages"], [1, 2])
        self.assertEqual(audit["layout_reference_region"]["entry_count"], len(rows))
        self.assertEqual(audit["reference_print"]["events"], [])
        self.assertEqual(audit["reference_members"]["groups"], [])
        self.assertEqual(audit["reference_coverage"]["retained"], [None, 0, None, 2, None, 3, None])
        self.assertEqual([r["uid"] for r in rows], [e["uid"] for e in audit["references"]])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_stop_before_profiles_and_translated_copies(self):
        for stop in (
            "저 자 소 개",
            "▪2015년 3월 ~ 현재 : 대학교 조교수",
            "국한문 참고문헌의 영문 표기",
            "English Translation / Romanization of References",
            "Abstract",
            "<관심분야>",
            "접수일: 2023년 7월 3일",
        ):
            with self.subTest(stop=stop):
                pdf, page, refs = example([HEAD, A, B, ("stop", stop), D, C])
                rows, audit = process(pdf, page, refs, "ab")
                self.assertEqual(len(rows), 2)
                self.assertNotIn("reference_coverage", audit)

    def test_year_at_bottom_is_not_the_page_number(self):
        pdf, page, _refs = example(
            [
                HEAD,
                A,
                ("a1", "Park v. State, Application no. 123/93 (3 May"),
                ("a2", "1997).", 185),
                ("b1", "Reed v. Court, Application no. 522/96 (4 June 2001)."),
                B,
            ]
        )
        pdf[0].lines[3]["bbox"] = [185, 855, 262, 883]
        sheet = inv.sheet(pdf[0], 1, page(1))
        self.assertIn("1997).", [l.text for l in sheet])

    def test_complete_works_and_citation_offsets(self):
        pdf, page, refs = example([HEAD, A, B, C, D])
        rows, audit = process(pdf, page, refs, "ad")
        self.assertEqual([r["uid"] for r in rows], list("abcd"))
        self.assertEqual(audit["reference_print"]["events"][0]["index"], 3)
        self.assertEqual(audit["reference_members"]["groups"], [])
        self.assertEqual(len(audit["reference_coverage"]["previous"]["reference_members"]["groups"]), 1)
        self.assertEqual(audit["references"][-1]["basis"], "existing")

    def test_no_anchors_no_header_no_evidence(self):
        for units in ([A, B, C], [HEAD, A, B, C]):
            pdf, page, refs = example(units)
            if HEAD in units:
                page(1)["unified"][2]["readings"] = []
            self.assertIsNone(cov.proposal([refs["a"], refs["c"]], page, pdf, sec._parsed))
        pdf, page, refs = example([HEAD, A, B, C])
        self.assertIsNone(cov.proposal([refs["a"]], page, pdf, sec._parsed))
        refs["a"]["style"] = "footnote"
        self.assertIsNone(cov.proposal([refs["a"], refs["c"]], page, pdf, sec._parsed))

    def test_split_two_real_publications(self):
        pdf, page, refs = example([HEAD, A, B, C, D])
        refs["b"]["raw"] += refs["c"]["raw"]
        rows, audit = process(pdf, page, refs, "abd")
        self.assertEqual([r["uid"] for r in rows], list("abcd"))
        self.assertEqual([event["old"] for event in audit["reference_coverage"]["events"]], [1, 1])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_only_restore_contiguous_missing_numbers(self):
        for number in (2, 7):
            units = [HEAD, ("x", "[1] " + A[1]), ("y", f"[{number}] " + B[1]), ("z", "[3] " + D[1])]
            pdf, page, refs = example(units)
            for i, uid in [(1, "x"), (3, "z")]:
                refs[uid].update(style="bracketed", num=i)
            rows, _ = process(pdf, page, refs, "xz")
            self.assertEqual([r["num"] for r in rows], [1, 2, 3] if number == 2 else [1, 3])

    def test_keep_ocr_variants_and_link_continuations_together(self):
        pdf, page, refs = example([HEAD, A, B, C, D])
        refs["b"]["raw"] = B[1].replace("문헌", "문현").replace("문학", "문핫")
        self.assertIsNone(cov.proposal([refs[x] for x in "abcd"], page, pdf, sec._parsed))
        lines = [
            ("j", "Alpha, J. (2019). The history of Europe and"),
            ("k", "Germany? Laws 11(6). https://doi.org/10.3390/laws11060088."),
        ]
        pdf, page, refs = example([HEAD, A, *lines, B])
        refs["j"]["raw"] += " " + lines[1][1]
        self.assertIsNone(cov.proposal([refs[x] for x in "ajb"], page, pdf, sec._parsed))

    def test_scanned_list_requires_independent_evidence(self):
        for channels in (1, 2):
            pdf, page, refs = example([HEAD, A, B, C])
            pdf[0].lines = []
            del page(1)["unified"][2]["readings"][channels:]
            rows, audit = process(pdf, page, refs, "ac")
            if channels == 1:
                self.assertNotIn("reference_coverage", audit)
            else:
                self.assertEqual([r["uid"] for r in rows], list("abc"))
                event = audit["reference_coverage"]["events"][0]
                self.assertFalse(event["printed"])
                self.assertEqual(len(event["channels"]), 2)

    def test_numbered_web_tail_must_continue_from_first(self):
        for suffix in (5, 7):
            pdf, page, refs = example(
                [
                    HEAD,
                    ("a", "1) " + A[1]),
                    ("b", "2) " + B[1]),
                    ("c", "3) " + C[1]),
                    ("d", "4) City Library, https://library.example.org."),
                    ("e", f"{suffix}) National History, https://archives.example.org."),
                ]
            )
            rows, _ = process(pdf, page, refs, "abc")
            self.assertEqual([r["uid"] for r in rows], list("abcde" if suffix == 5 else "abc"))
            if suffix == 5:
                self.assertEqual([r["num"] for r in rows[-2:]], [4, 5])
                self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_primary_books_must_not_split_a_review(self):
        for tail in (" 등", "을 소개한 논문, 서울, 2021."):
            text = "● 『成宗實錄』, 『世宗實錄』, 『太祖實錄』" + tail
            pdf, page, refs = example([HEAD, ("h1", "사료"), ("q", text), A, C])
            rows, audit = process(pdf, page, refs, "qac")
            if tail == " 등":
                self.assertEqual([r["title"] for r in rows[:3]], ["成宗實錄", "世宗實錄", "太祖實錄"])
                self.assertEqual([e["old"] for e in audit["reference_coverage"]["events"]], [0, 0, 0])
                self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))
            else:
                self.assertIs(rows[0], refs["q"])

    def test_printed_horizontal_ditto_uses_prior_author(self):
        line = "2020. History and Myth. New York: Universal Press."
        pdf, page, refs = example([HEAD, A, D, ("e", line), C])
        unit = page(1)["unified"][3]
        for r in unit["readings"][:2]:
            r["text"] = "____. " + line
        refs["d"]["authors"] = ["Jones, D."]
        rows, _ = process(pdf, page, refs, "adc")
        self.assertEqual(rows[2]["authors"], ["Jones, D."])
        self.assertIsNone(rows[2]["authors_raw"])
        self.assertTrue(rows[2]["raw"].startswith("____"))
        self.assertEqual(rows[2]["title"], "History and Myth")

    def test_links_in_same_block_require_complete_span(self):
        from localblocks.reference_fragments import directory_partition

        links = [f"https://archive.example.org/{i}/history" for i in range(4)]
        pdf, page, refs = example([HEAD, A, *[(f"x{i}", t) for i, t in enumerate(links)], B])
        entries = inv.inventory([refs["a"], refs["b"]], page, pdf)[1:-1]
        for e in entries:
            e.kind = cov.classify(e)
            e.uid = "merged"
        row = {"uid": "merged", "raw": "\n".join(links)}
        self.assertEqual(directory_partition(row, entries, list(range(4))), list(range(4)))
        row["raw"] += " Unplaced text"
        self.assertFalse(directory_partition(row, entries, list(range(4))))

    def test_structured_court_table_is_checked_against_print(self):
        from localblocks.reference_fragments import structured_partition

        cases = ["헌법재판소 2021. 3. 24. 2016헌바219 결정", "대법원 1998. 2. 5. 선고 97두321 판결"]
        pdf, page, refs = example([HEAD, A, ("p", cases[0]), ("q", cases[1]), B])
        entries = inv.inventory([refs["a"], refs["b"]], page, pdf)[1:-1]
        for e in entries:
            e.kind = cov.classify(e)
            e.uid = "table"
        raw = "<table>" + "".join("<tr><td>" + s + "</td></tr>" for s in cases) + "</table>"
        self.assertEqual(structured_partition({"uid": "table", "raw": raw}, entries, [0, 1]), [0, 1])
        self.assertFalse(
            structured_partition({"uid": "table", "raw": raw.replace("97두321", "97두456")}, entries, [0, 1])
        )

    def test_refresh_same_rendered_lines_with_new_boundaries(self):
        from odps import build_report as br
        from odps.workbench_sync import _refresh_cell

        remote = {"references": ["1. [기타] / 서울 / 2019"], "year": "", "authors_en": []}
        before = br.local_fields({"references": [{"raw": A[1] + "\n" + B[1]}]})["references"]
        after = br.local_fields({"references": [{"raw": v} for v in (A[1], B[1])]})["references"]
        remote["references"] = br.ReferenceList(
            remote["references"], [br.odps_reference(remote["references"][0])]
        )
        old = br.compare("references", before, remote["references"], {})
        cell = _refresh_cell("references", old, {"references": after}, remote, {}, ["diff"])
        self.assertEqual(cell[3:5], old[3:5])
        self.assertEqual([old[5][0], cell[5][0]], [1, 2])
        self.assertEqual([v["raw"] for v in cell[6]["entries"] if v["side"] == "本地"], list(after))

    def test_abstract_disguised_as_running_head_still_stops_reference_scan(self):
        pdf, page, refs = example(
            [HEAD, A, B, C],
            [
                ("h2", "[국문초록]"),
                ("title", "과세 및 불복절차 연구"),
                ("f", "대법원 2021. 1. 1. 선고 2020두000 판결은 납세자에 대한 판결이다."),
                D,
                ("keywords", "주제어: 과세, 세법"),
            ],
        )
        pdf[1].lines[0]["bbox"] = [120, 71, 320, 91]
        page(2)["unified"][0].update(type="Page-header", box=[120, 71, 320, 91])
        rows, _ = process(pdf, page, refs, "ac")
        self.assertEqual([r["uid"] for r in rows], list("abc"))

    def test_reversed_indentation_requires_agreement_on_starts(self):
        leads = [(k, s, 147) for k, s in (A, B, C, D)]
        tails = [("line1", "연구논문집 자료연구 17-75.", 120), ("line2", "자료연구 12(1), 88-120.", 120)]
        pdf, page, refs = example([HEAD, leads[0], tails[0], leads[1], leads[2], tails[1], leads[3]])
        for k, t in zip(["a", "c"], tails, strict=True):
            refs[k]["raw"] += " " + t[1]
        # Continuations share their predecessor's OCR block. They must not
        # cast separate votes for a start at the opposite margin.
        for i in (2, 5):
            page(1)["unified"][i]["readings"] = []
        rows, _ = process(pdf, page, refs, "acd")
        self.assertEqual([r["uid"] for r in rows], list("abcd"))
        self.assertTrue(rows[0]["raw"].endswith("17-75."))
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_inline_dated_newspapers_keep_dates_and_existing_occurrences(self):
        row = "『경향신문』 2021/11/03; 『일간신문』 2019/03/22; 서울경제 2020/04/08; 『경향신문』 2021/11/03."
        pdf, page, refs = example([HEAD, A, ("x", row), B])
        rows, audit = process(pdf, page, refs, "axb")
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1]["title"], "경향신문")
        self.assertEqual(rows[2]["year"], "2019")
        self.assertEqual(audit["reference_coverage"]["events"][0]["readings"]["repeat_offsets"], [3])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_realignment_accounts_for_every_old_fragment(self):
        pdf, page, refs = example([HEAD, A, B, C, D])
        entries = inv.inventory([refs[x] for x in "abcd"], page, pdf)
        for e in entries:
            e.kind = cov.classify(e)
        refs["u"] = dict(refs["b"], raw=B[1] + C[1])
        refs["v"] = dict(refs["c"], raw=C[1] + D[1])
        for extra in ("", " 未定位文字"):
            from collections import Counter

            from localblocks.reference_fragments import realign

            rows = [refs[x] for x in "auvd"]
            tokens = [inv.key(x["raw"]) for x in rows]
            tokens[2] += inv.key(extra)
            plan = realign(
                rows,
                tokens,
                {1, 2},
                entries,
                {0: 0, 3: 3},
                {0, 3},
                cov.clusters(entries),
                Counter(e.token for e in entries),
            )
            if extra:
                self.assertFalse(plan)
            else:
                self.assertEqual(plan, {1: [1], 2: [1, 2]})

    def test_compound_site_group_does_not_invent_or_change_url(self):
        from localblocks.reference_fragments import structured_partition

        sites = [
            "지역정보원, https://local.example.org/area.",
            "한국자료원, https://docs.example.org/file.",
            "도서정보원, https://books.example.org/index.",
            "기록전시관, https://history.example.org/home.",
        ]
        pdf, page, refs = example([HEAD, A, *[(f"z{i}", x) for i, x in enumerate(sites)], B])
        entries = inv.inventory([refs["a"], refs["b"]], page, pdf)[1:-1]
        for e in entries:
            e.kind = cov.classify(e)
            e.uid = "public"
        group = {"uid": "public", "raw": "\n".join(sites)}
        self.assertEqual(structured_partition(group, entries, list(range(4))), [0, 1, 2, 3])
        group["raw"] = group["raw"].replace("/file", "/other")
        self.assertEqual(structured_partition(group, entries, list(range(4))), [])

    def test_only_missing_middle_is_restored_without_losing_verified_fields(self):
        raw = "Park, A. (2020). Memory and place in the city. Urban Studies, 40(3), 100-110."
        pdf, page, refs = example([HEAD, A, ("work", raw), B])
        refs["work"].update(
            raw=raw.replace("and place in the ", ""),
            title="Memory and place in the city",
            source="Urban Studies",
            printed_structure={"full_text": raw, "fields": ["title", "source"]},
        )
        rows, audit = process(pdf, page, refs, ["a", "work", "b"])
        self.assertEqual(rows[1], dict(refs["work"], raw=raw))
        self.assertEqual([x["action"] for x in audit["reference_coverage"]["events"]], ["complete"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))
        for flag in ("manual", "source_review"):
            protected = dict(refs, work=dict(refs["work"], **{flag: True}))
            self.assertEqual(process(pdf, page, protected, ["a", "work", "b"])[0][1], protected["work"])
        refs["work"]["printed_structure"]["full_text"] += " Additional verified text."
        self.assertEqual(process(pdf, page, refs, ["a", "work", "b"])[0][1], refs["work"])

    def test_same_title_and_different_catalogue_ids_are_distinct_sources(self):
        titles = [
            "論文集 T28, No.1410 [張, 金역]",
            "論文集 T28, No.1411 [張, 李역]",
            "原論集 T29, No.1441 [文, 林역]",
        ]
        pdf, page, refs = example([HEAD, A, *[(f"u{i}", s) for i, s in enumerate(titles)], B])
        items = page(1)["unified"]
        block = items[2]
        block["type"] = "Table"
        block["box"] = [120, 276, 814, 417]
        block["main_text"] = "\n".join(titles)
        for reading in block["readings"]:
            reading["text"] = "<table>" + "".join("<tr><td>" + r + "</td></tr>" for r in titles) + "</table>"
            block["members"][reading["ch"]] = [{"box": block["box"], "text": reading["text"]}]
        del items[3:5]
        rows, _ = process(pdf, page, refs, ["a", "b"])
        self.assertEqual([r["raw"] for r in rows[1:4]], titles)
        self.assertEqual([r["title"] for r in rows[1:4]], ["論文集", "論文集", "原論集"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))
        block["main_text"] = "Study results"
        self.assertEqual(len(process(pdf, page, refs, ["a", "b"])[0]), 2)

    def test_access_label_makes_url_a_continuation(self):
        label = "Service Group (2020). Regional report. Available:"
        target = "https://policy.example.org/library/report"
        pdf, page, refs = example([HEAD, A, ("work", label), ("address", target), B])
        entries = inv.inventory([refs[k] for k in ("a", "work", "b")], page, pdf)
        for e in entries:
            e.kind = cov.classify(e)
        address = next(e for e in entries if e.uid == "address")
        edits = [(0, None, "keep"), (None, address, "insert")]
        linked = cov._attach_addresses([refs["work"]], edits, entries)
        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0][1].raw, label + " " + target)
        self.assertEqual(linked[0][2], "extend")
        address.channels = address.channels[:1]
        self.assertEqual(cov._attach_addresses([refs["work"]], edits, entries), edits)

    def test_han_variant_in_compound_is_split_without_adding_a_duplicate(self):
        link = "東部出版社, (검색일: 2024.05.01.) https://books.example.org/catalogue/oldtext?collection=001000&volume=408"
        work = "王弼(魏), ≪道德眞經注≫ 道藏12, 上海書店出版社, 1996."
        pdf, page, refs = example([HEAD, A, ("addr", link), ("book", work), B])
        combined = dict(refs["addr"], raw=link + "\n" + work.replace("眞", "真"))
        entries = inv.inventory([refs["a"], combined, refs["b"]], page, pdf)
        for e in entries:
            e.kind = cov.classify(e)
        entries[2].uid = "addr"
        result = cov.proposal([refs["a"], combined, refs["b"]], page, pdf, sec._parsed, entries=entries)
        rows, proof = result
        self.assertEqual([r["raw"] for r in rows], [A[1], link, work, B[1]])
        self.assertEqual([e["action"] for e in proof["events"]], ["split", "split"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed, entries=entries))

    def test_early_publication_between_anchors_does_not_admit_editorial_dates(self):
        historic = "Hobbes, T. 1651. Leviathan. London: Andrew Crooke."
        pdf, page, refs = example(
            [
                HEAD,
                A,
                ("early", historic),
                B,
                ("post", "Revised August 21, 2024."),
                ("post2", "Accepted September 01, 2024."),
            ]
        )
        rows, _ = process(pdf, page, refs, ["a", "b"])
        self.assertEqual([row["raw"] for row in rows], [A[1], historic, B[1]])

    def test_newspaper_date_is_not_in_the_headline(self):
        title = "“도시의 미래”를 묻다"
        raw = "3. 김영주. (2020.12.04.). " + title + ". 지역일보. https://news.example.org/articles/7024"
        pdf, page, refs = example([HEAD, A, ("article", raw), B])
        refs["article"].update(num=3, raw=raw.replace("도시의 미래", ""), style="numbered")
        rows, _ = process(pdf, page, refs, ["a", "article", "b"])
        self.assertEqual(rows[1]["raw"], raw)
        self.assertEqual(rows[1]["title"], title)
        self.assertEqual(rows[1]["source"], "지역일보")
        self.assertEqual(rows[1]["num"], 3)

    def test_citation_with_same_author_and_year_is_not_enough_to_patch_a_url(self):
        raw = "5. 최수영. (2020.12.04.). 문헌에서 찾은 지방 교육의 역사. 오늘신문. https://news.example.org/11"
        pdf, page, refs = example([HEAD, A, ("news", raw), B])
        refs["news"].update(num=5, raw=raw.replace("지방 교육의 ", "").replace("/11", "/12"), style="numbered")
        rows, _ = process(pdf, page, refs, ["a", "news", "b"])
        self.assertEqual(rows[1], refs["news"])

    def test_printed_dashes_retain_prior_author_only_on_adjacent_works(self):
        first = "최민선, 2022, “중세 역사에 관한 연구”, 역사교육 124."
        next_work = "------, 2023, “중세의 변천과 역사의 의미”, 역사교육 125."
        pdf, page, refs = example([HEAD, ("prior", first), ("next", next_work), A, B])
        refs["prior"]["authors"] = ["최민선"]
        rows, _ = process(pdf, page, refs, ["prior", "a", "b"])
        self.assertEqual(rows[1]["raw"], next_work)
        self.assertEqual(rows[1]["authors"], ["최민선"])

    def test_revised_book_title_is_not_editorial_history(self):
        for label in ("Revised (PCL-R): 2nd edition, technical manual.", "Revised code 2020."):
            self.assertFalse(inv.NOTICE.match(inv.key(label)))
        for label in ("Accepted September 01, 2024.", "Revised Aug. 2, 2020", "Received 2021.5.1"):
            self.assertTrue(inv.NOTICE.match(inv.key(label)))

    def test_confirmed_indented_thesis_tail_joins_only_its_heading(self):
        name = "박원희 (2020). 근대 산업사 및 산업유산에 관한 연구"
        tail = "석사학위논문, 서울대학교 대학원."
        pdf, page, refs = example([HEAD, A, ("work", name), ("tail", tail, 185), B])
        # A separate OCR channel sees the entire thesis as a single item.
        page(1)["unified"][2]["members"]["dots"][0]["text"] = name + " " + tail
        rows, _audit = process(pdf, page, refs, ["a", "work", "tail", "b"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(inv.key(rows[1]["raw"]), inv.key(name + tail))
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_hanging_second_publication_is_never_a_thesis_continuation(self):
        name = "김동원 (2022). 참고문헌의 정리와 분류"
        tail = "이주헌 (2023). 고대의 성곽에 관한 연구, 박사학위논문, 서울대학교."
        pdf, page, refs = example([HEAD, A, ("work", name), ("tail", tail, 185), B])
        page(1)["unified"][2]["members"]["dots"][0]["text"] = name + " " + tail
        rows, _audit = process(pdf, page, refs, ["a", "work", "tail", "b"])
        self.assertEqual([r["raw"] for r in rows], [A[1], name, tail, B[1]])

    def test_partial_overlap_retains_exact_existing_work(self):
        pdf, page, refs = example([HEAD, A, B, C, D])
        refs["b"]["raw"] += "\n" + C[1]
        refs["c"]["title"] = "기존 서지정보"
        rows, _audit = process(pdf, page, refs, ["a", "b", "c", "d"])
        self.assertEqual([r["raw"] for r in rows], [A[1], B[1], C[1], D[1]])
        self.assertIs(rows[2], refs["c"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_two_mixed_rows_share_a_printed_entry(self):
        end = ("end", "박미영 (2018). 현대 문헌학의 새로운 평가, 문학, 4(1), 27-34.")
        pdf, page, refs = example([HEAD, A, B, C, D, end])
        refs["b"]["raw"] += " " + C[1]
        refs["c"]["raw"] += " " + D[1]
        rows, _audit = process(pdf, page, refs, ["a", "b", "c", "d", "end"])
        self.assertEqual([r["raw"] for r in rows], [A[1], B[1], C[1], D[1], end[1]])
        self.assertIs(rows[3], refs["d"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_no_unanchored_author_inheritance_even_for_an_authorless_date(self):
        previous = ("p", "Cook, Annie. 1998. A History of Science. London: Example.")
        work = "2007. A History of Measuring Instruments. New York: University Press."
        for prefix in ("_________. ", ""):
            with self.subTest(prefix=prefix):
                pdf, page, refs = example([HEAD, A, previous, ("q", prefix + work), B])
                refs["p"]["authors"] = ["Cook, Annie"]
                for member in page(1)["unified"][3]["members"].values():
                    member[0]["text"] = work
                rows, _audit = process(pdf, page, refs, ["a", "p", "b"])
                if prefix:
                    self.assertEqual(len(rows), 4)
                    self.assertEqual(rows[2]["authors"], refs["p"]["authors"])
                    self.assertEqual(rows[2]["year"], "2007")
                    self.assertEqual(rows[2]["title"], "A History of Measuring Instruments")
                    self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))
                else:
                    self.assertEqual(len(rows), 3)

    def test_repeated_print_has_one_citation_and_two_source_locations(self):
        pdf, page, refs = example([HEAD, A, B, ("dup", B[1]), C, D])
        rows, audit = process(pdf, page, refs, ["a", "c", "d"])
        self.assertEqual([r["raw"] for r in rows], [A[1], B[1], C[1], D[1]])
        evt = audit["reference_coverage"]["events"][0]
        self.assertEqual(evt["readings"]["repeated_lines"][0][0]["text"], B[1])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_missing_classics_recovered_as_distinct_titles(self):
        works = "『詩經』, 『論語』, 『孟子』"
        pdf, page, refs = example([HEAD, A, B, C, ("h2", "고전"), ("classics", works)])
        rows, _audit = process(pdf, page, refs, ["a", "b", "c"])
        self.assertEqual([r["title"] for r in rows[3:]], ["詩經", "論語", "孟子"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_truncated_author_line_at_turn_preserves_journal_fields(self):
        first = "Kim, H. K., Park, S. Y., & Jones, A. (2019a)."
        tail = "Technology in public libraries. Journal of Libraries, 29(4), 184-198."
        pdf, page, refs = example([HEAD, A, B, ("first", first)], [("tail", tail, 183), C, D])
        refs["first"].update(authors=["Kim H. K", "Park S. Y", "Jones A"], title=None, source=")")
        rows, _audit = process(pdf, page, refs, ["a", "b", "first", "c", "d"])
        article = rows[2]
        self.assertEqual(article["authors"], refs["first"]["authors"])
        self.assertEqual(article["title"], "Technology in public libraries")
        self.assertEqual(article["source"], "Journal of Libraries")
        self.assertEqual(
            (article["year"], article["volume"], article["issue"], article["pages"]),
            ("2019", "29", "4", "184-198"),
        )
        self.assertIn("2019a", article["raw"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_add_missing_cross_page_reference_and_trim_its_author_copy(self):
        authors = "Kim, H. K., Park, S. Y., & Jones, A."
        work = "(2017). A study of local public records. Journal of History, 25(2), 25-30."
        pdf, page, refs = example([HEAD, A, B, ("author", authors)], [("next", work, 180), C, D])
        refs["b"]["raw"] += "\n" + authors
        page(1)["unified"][-1]["uid"] = "b"
        refs["b"]["title"] = "문헌 분석과 문학 연구"
        refs["b"]["printed_structure"] = {"fields": ["title"]}
        rows, _audit = process(pdf, page, refs, ["a", "b", "c", "d"])
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1]["raw"], B[1])
        self.assertEqual(rows[1]["printed_structure"], refs["b"]["printed_structure"])
        self.assertEqual(inv.key(rows[2]["raw"]), inv.key(authors + work))
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_address_wrap_preserves_url_punctuation_and_real_hyphens(self):
        start = "https://journal.example.org/research/discov"
        end = "ery/public-records?id=416"
        pdf, page, refs = example(
            [HEAD, A, B, ("link", start), ("tail", end), ("more", "https://example.org/authors/"), D]
        )
        head, tail = page(1)["unified"][3:5]
        page(1)["unified"].remove(tail)
        head["box"][3] = tail["box"][3]
        for item in head["readings"]:
            item["text"] = start + end
        for member in head["members"].values():
            member[0]["text"] = start + end
        head["members"]["paddle"][0]["text"] = start + "-" + end
        rows, _audit = process(pdf, page, refs, ["a", "b", "more", "d"])
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[2]["raw"], start + end)
        self.assertIs(rows[3], refs["more"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_single_last_work_before_author_profiles(self):
        start = "Lee, K., & Walker, K. (2020). The impact of regular access to journals on"
        second = "classroom practice in community schools. Journal of Educational"
        end = "Research, 16, 301-324."
        bio = "Kim, A. School, Co-Author ORCID: https://orcid.org/0000-0001-2345-6789"
        pdf, page, refs = example(
            [HEAD, A, B, C, D],
            [
                ("work", start),
                ("line", second, 157),
                ("end", end, 157),
                ("h2", "Authors Information"),
                ("bio", bio),
            ],
        )
        rows, _audit = process(pdf, page, refs, ["a", "b", "c", "bio", "d"])
        self.assertEqual(len(rows), 5)
        self.assertNotIn("ORCID", str(rows))
        self.assertEqual(inv.key(rows[-1]["raw"]), inv.key(start + second + end))
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_publication_date_in_locator_not_access_date(self):
        for date, code in [("2021. 12. 27.", "20211227"), ("2013/8/5", "08052013")]:
            name = f"기자 이름, “옛 도시의 역사에 관한 기록”, 일간지, {date}"
            link = f"https://news.example.org/article/{code}181100. (검색: 2024.1.14.)"
            pdf, page, refs = example([HEAD, A, ("story", name), ("address", link), B])
            entries = inv.inventory([refs[k] for k in ("a", "story", "b")], page, pdf)
            head = next(e for e in entries if e.uid == "story")
            address = next(e for e in entries if e.uid == "address")
            for e in entries:
                e.kind = cov.classify(e)
            address.start.p = 2
            address.start.x = 0.18
            address.start.y = 0.16
            head.lines[-1].b = 0.87
            edits = [(0, None, "keep"), (None, address, "insert")]
            result = cov._attach_addresses([refs["story"]], edits, entries)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0][1].raw, name + " " + link)
            address.raw = "https://news.example.org/article/20220901 (검색일 " + code + ")"
            self.assertEqual(cov._attach_addresses([refs["story"]], edits, entries), edits)
            address.raw = link
            head.lines[-1].b = 0.45
            self.assertEqual(cov._attach_addresses([refs["story"]], edits, entries), edits)

    def test_degree_fragment_must_belong_to_verified_other_work(self):
        suffix = "대학교 대학원 석사학위논문."
        first = "강신명(2016), 한국 과학 박물관의 변천 과정 연구, 동북"
        other = "박진영(2021), 우리 지역의 이주 기록의 변화와 발전 연구, 동북"
        pdf, page, refs = example([HEAD, A, ("x", first + suffix), B, ("y", other + suffix), C])
        rows = [
            refs["a"],
            dict(refs["x"], raw=first + "대학교"),
            refs["b"],
            dict(refs["y"], raw=other),
            dict(refs["y"], raw=suffix),
            refs["c"],
        ]
        entries = inv.inventory(rows, page, pdf)
        for e in entries:
            e.kind = cov.classify(e)
        self.assertEqual(cov.clipped_entries(rows, entries)[1].raw, first + suffix)
        rows[4]["uid"] = "unknown"
        self.assertNotIn(1, cov.clipped_entries(rows, entries))

    def test_bracketed_prefix_requires_the_entire_printed_run(self):
        for left, right in (("[", "]"), ("〔", "〕")):
            with self.subTest(bracket=left):
                names = ["가나다 문학 용어의 표준과 정의", "국가 문화 정책 기본 계획서", A[1], B[1], C[1]]
                data = [(f"x{i}", f"{left}{i}{right} {s}") for i, s in enumerate(names, 1)]
                pdf, page, refs = example([HEAD, *data])
                old = ["x3", "x4", "x5"]
                for i, k in enumerate(old, 3):
                    refs[k].update(style="bracketed", num=i)
                rows, _ = process(pdf, page, refs, old)
                self.assertEqual([r["num"] for r in rows], list(range(1, 6)))
                self.assertEqual([r["raw"] for r in rows], [t for _, t in data])
                self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))
                entries = inv.inventory(rows, page, pdf)
                entries[1].raw = entries[0].raw
                self.assertFalse(cov._numbered_run(entries, {0: 2, 1: 3, 2: 4}, [refs[k] for k in old]))

    def test_flat_numbered_web_references_require_complete_titles_and_addresses(self):
        data = [(f"w{i}", f"[{i}] {s}") for i, s in enumerate([A[1], B[1], C[1]], 1)]
        pdf, page, refs = example(
            [
                HEAD,
                *data,
                ("more", "[4] Online library catalogue resources."),
                ("web", "Available: https://archive.example.org/digital"),
                ("path", ".html?item=10"),
            ]
        )
        rows = [dict(refs[n], num=i, style="bracketed") for i, (n, _) in enumerate(data, 1)]
        entries = inv.inventory(rows, page, pdf)
        result = cov._numbered_web_tail(rows, entries)
        self.assertEqual(
            result[-1][1].raw,
            "[4] Online library catalogue resources. Available: https://archive.example.org/digital.html?item=10",
        )
        self.assertFalse(
            cov._numbered_web_tail([dict(rows[0], raw="[1] A different title"), *rows[1:]], entries)
        )
        entries[-1].channels = entries[-1].channels[:1]
        self.assertFalse(cov._numbered_web_tail(rows, entries))

    def test_undated_press_list_and_dated_articles_are_separate(self):
        pdf, page, refs = example(
            [
                HEAD,
                ("h2", "기본자료"),
                ("papers", "시민일보, 지역신문, 문화일보"),
                A,
                B,
                ("news", "이주형, 「문학과 사회」, 『문화일보』, 2018.7.5."),
            ]
        )
        rows, _ = process(pdf, page, refs, ["a", "b", "news"])
        self.assertEqual([r["raw"] for r in rows[:3]], ["시민일보", "지역신문", "문화일보"])
        self.assertEqual(rows[-1]["raw"], refs["news"]["raw"])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_undated_statutes_in_printed_order(self):
        law = "‘기록 관리에 관한 법률’. 제43조~제45조."
        rule = "‘기록 관리에 관한 법률 시행령’. 제81조~제83조."
        pdf, page, refs = example([HEAD, A, ("law", law), ("rule", rule), B], [C, D])
        rows, _ = process(pdf, page, refs, ["a", "c", "d", "b"])
        self.assertEqual([r["raw"] for r in rows], [A[1], law, rule, B[1], C[1], D[1]])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_publication_turn_needs_two_independent_readings(self):
        from dataclasses import replace

        text = "이광수(2017). 한국의 현대소설과 근대사회의 영향. 교육문화연"
        tail = "구, 15(3), 116-134."
        _, page, _ = example([("work", text)], [("last", tail, 180)])
        page(1)["unified"][0]["box"][:] = [120, 830, 860, 850]
        start = inv.Line(1, 0.12, 0.83, 0.86, 0.85, text)
        line = inv.Line(2, 0.18, 0.11, 0.41, 0.135, tail)
        head = inv.Entry([start])
        self.assertTrue(inv._continued_at_margin(head, line, 0.12, page))
        self.assertFalse(inv._continued_at_margin(head, replace(line, y=0.51), 0.12, page))
        self.assertFalse(inv._continued_at_margin(head, replace(line, text="Abstract"), 0.12, page))
        self.assertEqual(inv._stitch([start, line], []), text + tail)
        block = page(2)["unified"][0]
        block["readings"] = block["readings"][:1]
        block["members"] = {"mineru": block["members"]["mineru"]}
        self.assertFalse(inv._continued_at_margin(head, line, 0.12, page))

    def test_repeated_tail_requires_physical_position_or_complete_unique_text(self):
        first = "김문학, 『작품 분석과 문학 연구의 이해』, 수정대학교 교육대학"
        end = "원 석사학위 논문, 2020."
        _, _, refs = example([A], [("end", end)])
        parts = [inv.Line(1, 0.12, 0.87, 0.86, 0.89, first), inv.Line(2, 0.18, 0.14, 0.47, 0.17, end)]
        full = inv.Entry(
            parts, uid="k", raw=first + end, token=inv.key(first + end), channels=["dots", "paddle"]
        )
        edits = [(None, full, "insert"), (0, None, "keep")]
        rows = [refs["end"]]
        self.assertEqual(cov.remove_overhangs(rows, edits, [full]), edits[:1])
        tail = inv.Entry([parts[-1]], raw=end, token=inv.key(end))
        self.assertEqual(cov.remove_overhangs(rows, edits, [full, tail]), edits)
        self.assertEqual(cov.remove_overhangs([dict(rows[0], manual=True)], edits, [full]), edits)

    def test_numbered_web_tail_does_not_take_the_author_profile_column(self):
        listing = [(f"r{i}", f"[{i}] {v}") for i, v in enumerate([A[1], B[1], C[1], D[1]], 1)]
        bio = "2021년 지역문화인류학회 편집위원"
        pdf, page, refs = example(
            [
                HEAD,
                *listing,
                ("site", "[5] Resources for university archives."),
                ("url", "Available: https://archives.example.org/start"),
                ("header", "저자 소개"),
                ("bio", bio),
                ("contact", "지역문화대학 교수"),
            ]
        )
        for n, name in enumerate(["r1", "r2", "r3", "r4"], 1):
            refs[name].update(style="bracketed", num=n)
        refs["bio"]["style"] = "bracketed"
        for j, line in enumerate(pdf[0].lines):
            _, y, _, b = line["bbox"]
            if j < 7:
                line["bbox"][:] = [100, y, 420, b]
            else:
                line["bbox"][:] = [580, 105 + (j - 7) * 42, 930, 130 + (j - 7) * 42]
        rows, audit = process(pdf, page, refs, ["r1", "r2", "r3", "r4", "bio"])
        self.assertEqual([r["num"] for r in rows], [1, 2, 3, 4, 5])
        self.assertEqual(rows[-1]["title"], "Resources for university archives")
        self.assertEqual(audit["reference_coverage"]["outside_profiles"], [4])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def _overflow_example(self, heading="Abstract"):
        body = " ".join(
            f"This study compares information services and library access in sample district {i}."
            for i in range(12)
        )
        pdf, page, refs = example([HEAD, A, B, C, D], [("h2", heading), ("body", body)])
        refs["bad"] = dict(refs["d"], raw=D[1] + " " + body)
        return pdf, page, refs

    def test_next_abstract_removed_without_losing_a_publication(self):
        pdf, page, refs = self._overflow_example()
        out, audit = process(pdf, page, refs, ["a", "b", "c", "bad"])
        self.assertEqual([r["raw"] for r in out], [t[1] for t in (A, B, C, D)])
        self.assertEqual(audit["reference_coverage"]["events"][-1]["readings"]["abstract_page"], 2)
        self.assertIsNone(cov.proposal(out, page, pdf, sec._parsed))

    def test_duplicate_with_trailing_abstract_leaves_one_copy(self):
        pdf, page, refs = self._overflow_example()
        out, audit = process(pdf, page, refs, ["a", "b", "c", "bad", "d"])
        self.assertEqual([r["raw"] for r in out], [t[1] for t in (A, B, C, D)])
        removed = audit["reference_coverage"]["removed"]
        self.assertEqual([(r["reason"], r["index"]) for r in removed], [("duplicate_fragment", 3)])
        self.assertIsNone(cov.proposal(out, page, pdf, sec._parsed))

    def test_only_change_is_a_trailing_abstract(self):
        pdf, page, refs = self._overflow_example()
        out, audit = process(pdf, page, refs, ["a", "b", "c", "d", "body"])
        self.assertEqual(out, [refs[k] for k in ("a", "b", "c", "d")])
        self.assertEqual(audit["reference_coverage"]["removed"][0]["reason"], "outside_section")

    def test_unmarked_continuation_and_protected_rows_survive(self):
        for heading, extra in (("Appendices to the bibliography", {}), ("Abstract", {"manual": True})):
            with self.subTest(heading=heading):
                pdf, page, refs = self._overflow_example(heading)
                refs["bad"].update(extra)
                out, _ = process(pdf, page, refs, ["a", "b", "c", "bad"])
                self.assertEqual(out[-1]["raw"], refs["bad"]["raw"])

    def test_different_next_text_does_not_authorize_truncation(self):
        pdf, page, refs = self._overflow_example()
        refs["bad"]["raw"] = D[1] + " " + "An unrelated bibliography with long annotations. " * 22
        out, _ = process(pdf, page, refs, ["a", "b", "c", "bad"])
        self.assertEqual(out[-1]["raw"], refs["bad"]["raw"])

    def test_public_agency_and_titled_website_are_distinct(self):
        x = ("x", "한국교육개발원(2021), 교육기관 지역별 통계 현황 발표")
        y = ("y", "국가통계포털. https://statistics.example.org/public/report")
        pdf, page, refs = example([HEAD, A, B, C, x, y, D])
        refs["both"] = dict(refs["x"], raw=x[1] + " " + y[1])
        out, _ = process(pdf, page, refs, ["a", "b", "c", "both", "d"])
        self.assertEqual([r["raw"] for r in out], [t[1] for t in (A, B, C, x, y, D)])

    def test_retrieved_from_is_not_an_independent_website(self):
        x = ("x", "한국교육개발원(2021), 교육기관 지역별 통계 현황 발표")
        y = ("y", "from https://statistics.example.org/public/report")
        pdf, page, refs = example([HEAD, A, B, C, x, y, D])
        refs["both"] = dict(refs["x"], raw=x[1] + " " + y[1])
        out, _ = process(pdf, page, refs, ["a", "b", "c", "both", "d"])
        self.assertEqual([r["raw"] for r in out], [A[1], B[1], C[1], refs["both"]["raw"], D[1]])

    def test_two_printed_entries_already_present_then_abstract(self):
        pdf, page, refs = self._overflow_example()
        refs["bad"] = dict(refs["c"], raw=C[1] + " " + D[1] + " " + refs["body"]["raw"])
        out, _ = process(pdf, page, refs, ["a", "b", "bad", "c", "d"])
        self.assertEqual([r["raw"] for r in out], [t[1] for t in (A, B, C, D)])
        self.assertIsNone(cov.proposal(out, page, pdf, sec._parsed))

    def test_complete_reference_survives_if_nearby_abstract_is_different(self):
        pdf, page, refs = self._overflow_example()
        refs["bad"] = dict(refs["body"], raw=("Wong, R. (2020). International reports. " * 18))
        out, _ = process(pdf, page, refs, ["a", "b", "c", "d", "bad"])
        self.assertEqual(out[-1]["raw"], refs["bad"]["raw"])

    def test_quoted_title_and_its_publisher_must_share_an_anchor(self):
        from localblocks.reference_fragments import _quoted_lead

        lead = "Alex Drew, “Reports of cities in the nineteenth century”,"
        tail = "Central Publishing, 2017, LONDON UNIVERSITY"
        following = "Alex Drew, “The second report”, Central Publishing, 2018."
        entries = [
            inv.Entry(
                [inv.Line(1, 0.1, 0.2, 0.7, 0.3, v, 0)],
                uid="q",
                channels=["dots", "mineru"],
                raw=v,
                token=inv.key(v),
            )
            for v in (lead, tail, following)
        ]
        rows = [{"page": 1, "uid": "q", "raw": v} for v in (tail, following)]
        current = [(0, None, "keep"), (1, None, "keep")]
        joined = _quoted_lead(rows, 1, entries, 2, current)
        self.assertEqual(joined.token, inv.key(lead + tail))
        entries[0].uid = "other"
        self.assertIsNone(_quoted_lead(rows, 1, entries, 2, current))

    def test_foreign_undated_record_between_two_publications(self):
        x = ("x", "Martin, L., ed. by Jane Doe, “Behaviour”, in Collected Works, Oxford University Press.")
        pdf, page, refs = example([HEAD, A, B, x, C, D])
        out, _ = process(pdf, page, refs, "abcd")
        self.assertEqual([r["raw"] for r in out], [t[1] for t in (A, B, x, C, D)])
        self.assertIsNone(cov.proposal(out, page, pdf, sec._parsed))

    def test_weak_record_cannot_be_used_as_a_caption_or_figure(self):
        for caption in (
            "[그림1] 증거자료. 김서희, 2021년 연구소",
            "그림 3. 제목 및 저자, 자료 5호.",
            "(도8) 홍보행사, 한국교육원",
        ):
            with self.subTest(caption=caption):
                pdf, page, refs = example([HEAD, A, B, ("figure", caption), C, D])
                out, _ = process(pdf, page, refs, "abcd")
                self.assertEqual([r["raw"] for r in out], [t[1] for t in (A, B, C, D)])

    def test_two_independent_sources_survive_ocr_markup_and_line_wrap(self):
        from localblocks.reference_fragments import separate_unions

        x = "Harper, K., Public archives and their history. Management, 12, 2009."
        y = "Jones, T. 외, Boundaries of organisation research in public libraries. Journal of Organisation, 8, 2012."
        head, suffix = y.split(" Journal")
        rows = [
            {"page": 1, "uid": "a", "raw": A[1]},
            {"page": 1, "uid": "z", "raw": x + "\n" + head.replace("외", r"$\underline{\text{와}}$")},
            {"page": 1, "uid": "z", "raw": "Journal" + suffix},
        ]
        entries = [
            inv.Entry(
                [inv.Line(1, 0.1, 0.2, 0.7, 0.3, v, 0)],
                uid=uid,
                channels=["dots", "paddle"],
                standalone=["dots", "paddle"],
                raw=v,
                kind="publication",
                token=inv.key(v),
            )
            for v, uid in ((A[1], "a"), (x, "z"), (y, "z"))
        ]
        edits = [(i, None, "keep") for i in range(len(rows))]
        fixed, _ = separate_unions(rows, edits, entries, None, None)
        self.assertEqual([obj.raw for _, obj, _ in fixed if obj], [x, y])
        rows[2]["manual"] = True
        self.assertEqual(separate_unions(rows, edits, entries, None, None)[0], edits)
        del rows[2]["manual"]
        rows[2]["raw"] = rows[2]["raw"].replace("2012", "2013")
        self.assertEqual(separate_unions(rows, edits, entries, None, None)[0], edits)

    def test_author_address_page_needs_a_printed_heading(self):
        from localblocks.reference_fragments import _contact_tail

        body = "성명 김갑 소속 대학연구소 주소 서울 특별시 우편번호 12345 전자우편 author@example.org "
        for heading, expected in (("필자소개", True), ("인터넷 자료", False)):
            with self.subTest(heading=heading):
                pdf, page, refs = example([HEAD, A, B, C, D], [("h2", heading), ("x", body)])
                rows = [refs["d"], dict(refs["x"], raw="소속 대학연구소")]
                self.assertEqual(_contact_tail(rows, 0, inv.key(body * 2), page, pdf), expected)

    def test_late_run_rejoined_only_at_grounded_starts(self):
        pdf, page, refs = example([HEAD, A, B, C, D])
        seq = [refs[k] for k in ("d", "a", "b")]
        entries = inv.inventory(seq, page, pdf, numbers=inv.region(seq, page, len(pdf)))
        edits = [(None, entries[2], "insert"), (0, None, "keep"), (1, None, "keep"), (2, None, "keep")]
        out = cov._order_gap_pages(edits, seq, entries, {0: 3, 1: 0, 2: 1}, {1})
        self.assertEqual([obj.raw if obj else seq[h]["raw"] for h, obj, _ in out], [t[1] for t in (A, B, C, D)])

    def test_adjacent_page_misattribution_needs_the_full_raw_text(self):
        _, _, refs = example([HEAD, A, B, C], [D])
        rows = [refs["a"], refs["b"], refs["c"], dict(refs["d"], page=1, uid="c")]
        entries = [
            inv.Entry(
                [inv.Line(r["page"], 0.1, 0.2, 0.7, 0.3, r["raw"], 0)],
                uid=r["uid"],
                channels=["dots", "mineru"],
                raw=r["raw"],
                token=inv.key(r["raw"]),
            )
            for r in (refs[k] for k in "abcd")
        ]
        orig = [(i, None, "keep") for i in range(4)]
        for manual in [True, False]:
            rows[3]["manual"] = manual
            out = cov._order_gap_pages(orig.copy(), rows, entries, dict(enumerate(range(4))), {1})
            self.assertEqual(out[-1][2], "keep" if manual else "restore_text")
        rows[3]["raw"] += " A different version."
        out = cov._order_gap_pages(orig.copy(), rows, entries, dict(enumerate(range(4))), {1})
        self.assertEqual(out[-1][2], "keep")

    def test_year_in_a_web_access_stamp_does_not_replace_author_date(self):
        row = {
            "raw": "한국문화진흥원(2020). [안내] 자료 공개 안내(2024.08.31.), https://news.example.org/",
            "year": "2024",
        }
        cov.journal_parts(row)
        self.assertEqual(row["year"], "2020")
        self.assertEqual(row["authors"], ["한국문화진흥원"])
        self.assertEqual(row["title"], "[안내] 자료 공개 안내")

    def test_survey_title_year_and_last_page_are_not_publication_years(self):
        survey = {
            "raw": "Education Agency. (2023a). The 17th(2022) Study Report. Education Agency.",
            "year": "2022",
        }
        cov.journal_parts(survey)
        self.assertEqual((survey["year"], survey["title"]), ("2023", "The 17th(2022) Study Report"))
        article = {
            "raw": "_. (2013). City boundaries and travel. Journal of Transport, 126(7), 1880-1903.",
            "year": "1903",
        }
        cov.journal_parts(article)
        self.assertEqual((article["year"], article["pages"]), ("2013", "1880-1903"))

    def test_translation_can_retain_its_own_publication_year(self):
        row = {
            "raw": "Ko, T. (2017). Art and life. Lee, H. trans. (2021). Translated edition. https://example.org/",
            "year": "2021",
        }
        cov.journal_parts(row)
        self.assertEqual(row["year"], "2021")

    def test_undated_english_book_between_dated_neighbours(self):
        raw = "Hampton, Shelley: Green, Uma. Social Work in Community Services, Academic Publishers."
        pdf, page, refs = example([HEAD, A, ("gap", raw), B, D])
        out, audit = process(pdf, page, refs, "abd")
        self.assertEqual([r["uid"] for r in out], ["a", "gap", "b", "d"])
        self.assertEqual(out[1]["title"], "Social Work in Community Services")
        self.assertEqual(out[1]["authors"], ["Hampton, Shelley", "Green, Uma"])
        self.assertIsNone(out[1].get("year"))
        self.assertEqual(audit["reference_coverage"]["events"][0]["action"], "insert")
        self.assertIsNone(cov.proposal(out, page, pdf, sec._parsed))

    def test_source_with_damaged_year_keeps_its_journal_locator(self):
        work = "정나래 (221). 근대 문헌 분류와 문화사 연구.<교육연구>, 58권 4호, 129-172."
        pdf, page, refs = example([HEAD, A, ("m", work), B, D])
        out, _ = process(pdf, page, refs, "abd")
        entry = out[1]
        self.assertEqual(entry["raw"], work)
        self.assertIsNone(entry.get("year"))
        self.assertEqual(entry["title"], "근대 문헌 분류와 문화사 연구")
        self.assertEqual(entry["authors"], ["정나래"])
        self.assertEqual(
            (entry["source"], entry["volume"], entry["issue"], entry["pages"]),
            ("교육연구", "58", "4", "129-172"),
        )

    def test_heading_with_issue_fragment_is_not_a_source(self):
        for raw in (
            "디지털 리터러시 연구에서 고찰한 특성효과. 문헌연구, 32(1), 12-26.",
            "AHP 기법을 이용한 평가와 방법의 이해연구, 13(2), 11-22.",
            "그림 1  문화 자료, 교육연구 23(3), 57-92.",
            "서울 명소 안내",
        ):
            with self.subTest(raw=raw):
                pdf, page, refs = example([HEAD, A, ("x", raw), B, D])
                rows, _ = process(pdf, page, refs, "abd")
                self.assertEqual([r["uid"] for r in rows], list("abd"))

    def test_historical_volume_notation_without_year(self):
        pdf, page, refs = example([HEAD, A, ("x", "고문헌. 권18 제3권 역사지 제1편."), B, D])
        rows, _ = process(pdf, page, refs, "abd")
        self.assertEqual(rows[1]["uid"], "x")
        self.assertIsNone(rows[1].get("year"))

    def test_one_corroborating_ocr_line_in_an_aligned_directory(self):
        directory = [("wp" + str(i), f"기관{i} DB https://archive{i}.example.org/") for i in range(6)]
        pdf, page, refs = example([HEAD, A, B, *directory])
        for unit in page(1)["unified"][-4:]:
            unit["readings"] = unit["readings"][:1]
            unit["members"] = {"mineru": unit["members"]["mineru"]}
        rows, _ = process(pdf, page, refs, ["a", "b", "wp0", "wp1"])
        self.assertEqual([r["uid"] for r in rows], ["a", "b", *(d[0] for d in directory)])
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_missing_site_directory_does_not_create_a_naked_doi(self):
        pdf, page, refs = example([HEAD, A, ("x", "https://doi.org/10.1000/123456"), B, D])
        rows, _ = process(pdf, page, refs, "abd")
        self.assertEqual([r["uid"] for r in rows], list("abd"))

    def test_locator_with_latin_byline_and_unspaced_year(self):
        raw = "Martins RL, Yu P. The history of electronic texts. Journal of Education 2016;43:1525-1533."
        pdf, page, refs = example([HEAD, A, ("x", raw), B, D])
        rows, _ = process(pdf, page, refs, "abd")
        self.assertEqual(rows[1]["title"], "The history of electronic texts")
        self.assertEqual(rows[1]["authors"], ["Martins RL", "Yu P"])
        self.assertEqual(rows[1]["year"], "2016")
        self.assertEqual(rows[1]["pages"], "1525-1533")

    def test_an_unconfirmed_missing_entry_is_not_invented(self):
        raw = "Marshall, Anne: Green, Taylor. Community Design for Transit, Academic Publishers."
        pdf, page, refs = example([HEAD, A, ("x", raw), B, D])
        u = page(1)["unified"][2]
        u["members"] = {}
        u["readings"] = []
        out, _ = process(pdf, page, refs, "abd")
        self.assertEqual([r["uid"] for r in out], list("abd"))

    def test_doi_continuation_is_not_a_new_entry_in_a_merged_block(self):
        pieces = [
            "Lee, Hannah. Urban Studies, City Reports (2023) 15:113-123",
            "(https://doi.org/10.1007/s00000-023-00358-x.",
            "Hayes AW, Yu P. Public services and civic participation. Civic Science. 2014;43:1525-1533.",
            "Feng RJ, Hall J. The impact of informal education. Journal of Education. 2015;2:65-77. 10.1234/example",
        ]
        pdf, page, refs = example([HEAD, A, *[("z" + str(i), s) for i, s in enumerate(pieces)], B])
        units = page(1)["unified"]
        for unit in units[2:6]:
            unit["uid"] = "combined"
        refs["combined"] = dict(refs["z0"], uid="combined", raw="\n".join(pieces))
        rows, _ = process(pdf, page, refs, ["a", "combined", "b"])
        self.assertEqual(len(rows), 5)
        self.assertIn("doi.org/", rows[1]["raw"])
        self.assertEqual(rows[2]["raw"], pieces[2])
        self.assertEqual(inv.key("".join(r["raw"] for r in rows[1:4])), inv.key("".join(pieces)))
        self.assertIsNone(cov.proposal(rows, page, pdf, sec._parsed))

    def test_roles_of_independent_website_publisher_and_title(self):
        raw = "CMA. (2021). Records of the annual meeting. City Museum Association."
        pdf, page, refs = example([HEAD, A, ("x", raw), B, D])
        item = inv.inventory([refs["a"], refs["b"], refs["d"]], page, pdf)[1]
        item.kind = "publication"
        row = cov.convert(item, sec._parsed, "authoryear")
        self.assertEqual(
            (row["title"], row["source"]), ("Records of the annual meeting", "City Museum Association")
        )
        self.assertEqual(row["authors"], ["CMA"])

    def test_latin_continuation_requires_independent_full_readings(self):
        first = "Yu JS, Sim D. A history of com\ua813"
        last = "munication. Library Review 2017;3:41-50."
        joined = first[:-1] + last
        _pdf, page, _refs = example([HEAD, A, ("x", first), ("y", last, 174), B, D])
        u = page(1)["unified"][2]
        u["readings"] = [{"ch": name, "text": joined} for name in ("dots", "paddle")]
        e = inv.Entry(
            [inv.Line(1, 0.12, 0.276, 0.81, 0.301, first), inv.Line(1, 0.174, 0.334, 0.81, 0.359, last)]
        )
        self.assertTrue(inv._printed_entry(e, lambda p: inv.Witnesses(page(p))))
        self.assertEqual(e.raw, joined)
        self.assertEqual(e.channels, ["dots", "paddle"])
        u["readings"] = u["readings"][:1]
        e2 = inv.Entry(e.lines)
        self.assertTrue(inv._printed_entry(e2, lambda p: inv.Witnesses(page(p))))
        self.assertIn("\ua813", e2.raw)

    def test_last_column_carries_a_locator_before_one_new_indented_entry(self):
        prev_text = "Walker P, Lee D. Cross-border art and its"
        tail = "history. Archival Review 2008;3:88-98."
        start = "Chan R, Green D. On access to public records."
        end = "Journal of the Library 2021;45:61-76."
        _pdf, page, _ = example([("a", prev_text)], [("b", tail), ("c", start), ("d", end)])
        for v in page(1)["unified"][0]["readings"]:
            v["text"] = prev_text + " " + tail
        for v in page(2)["unified"][1]["readings"]:
            v["text"] = start + " " + end
        initial = inv.Entry([inv.Line(1, 0.16, 0.83, 0.85, 0.86, prev_text)])
        lines = [
            inv.Line(2, 0.14, 0.16, 0.8, 0.185, tail),
            inv.Line(2, 0.16, 0.218, 0.8, 0.243, start),
            inv.Line(2, 0.14, 0.276, 0.8, 0.301, end),
        ]
        # The original blocks may be much taller than their text rows.
        for p in (1, 2):
            for u in page(p)["unified"]:
                u["box"] = [120, 100, 820, 918]
                for members in u["members"].values():
                    members[0]["box"] = u["box"]
        self.assertEqual(inv._last_indented_start(initial, lines, 0.14, page), 0.16)
        lines[0].text = "Unrelated front matter."
        self.assertIsNone(inv._last_indented_start(initial, lines, 0.14, page))

    def test_column_rotation_is_atomic_and_keeps_manual_rows(self):
        entries = []
        rows = []
        for i in range(3):
            head = f"Chang, X. ({2015 + i}). Independent study number {i} on archives"
            tail = f"and preservation in region {i}. History, {i + 1}(2), 149-162."
            p = 1 if not i else 2
            col = 0 if i == 1 else 1
            first = inv.Line(p, 0.15 + 0.4 * col, 0.80, 0.47 + 0.4 * col, 0.82, head, col)
            next_line = inv.Line(
                p + col, 0.15 + 0.4 * (1 - col), 0.15, 0.47 + 0.4 * (1 - col), 0.18, tail, 1 - col
            )
            raw = head + " " + tail
            entries.append(
                inv.Entry(
                    [first, next_line],
                    uid=f"u{i}",
                    raw=raw,
                    token=inv.key(raw),
                    kind="publication",
                    channels=["mineru", "dots"],
                )
            )
        for i, e in enumerate(entries):
            rows.append(
                {
                    "page": e.page,
                    "uid": e.uid,
                    "raw": e.lines[0].text + " " + entries[(i + 1) % 3].lines[-1].text,
                }
            )

        def plan():
            return cov.crossed_columns(rows, [inv.key(r["raw"]) for r in rows], entries, lambda p: {})

        self.assertFalse(plan())
        rows[0]["printed_structure"] = {"full_text": entries[0].raw, "source": "printed_boundary_and_ocr"}
        self.assertEqual(plan(), {0: [0, 2], 1: [0, 1], 2: [1, 2]})
        rows[2]["manual"] = True
        self.assertFalse(plan())
        del rows[2]["manual"]
        rows[1]["raw"] += " another independent source"
        self.assertFalse(plan())

    def test_short_duplicate_and_truncated_sibling_need_two_complete_witnesses(self):
        left = "Sim, Paul. 2007. The origins of educational reform in East Asia. London: Academic Research Foundation."
        right = "AAA 2005. Annual Report on Property Development and Cultural History. London: Research Advisory Agency."
        pdf, page, refs = example([HEAD, A, ("z0", left), ("z1", right), D])
        for u in page(1)["unified"][2:4]:
            u["uid"] = "bundle"
        rr = [refs["a"], dict(refs["z0"], uid="bundle"), refs["d"]]
        entries = inv.inventory(rr, page, pdf)
        for e in entries:
            e.kind = cov.classify(e)
        rr.append(dict(rr[1], raw=left.replace("reform ", "") + "\n" + right.replace("Cultural ", "")))

        def recover():
            return cov.clipped_after_repeat(rr, [inv.key(r["raw"]) for r in rr], entries, {1: 1})

        self.assertEqual(recover(), {2: [3]})
        entries[2].standalone = ["dots"]
        self.assertFalse(recover())


class SupplementalSources(TestCase):
    def test_retrieval_dates_stay_out_of_publication_year(self):
        a = "https://archive.example.org/data(최종검색일: 2021/10/5)."
        b = "https://www.library.example.net/path/(검색일: 2019. 6. 18)."
        pdf, page, refs = example([HEAD, A, D, ("u", a), ("v", b)])
        rr, _ = process(pdf, page, refs, "ad")
        self.assertEqual([r["raw"] for r in rr], [A[1], D[1], a, b])
        self.assertTrue(all(r.get("year") is None and not r.get("authors") for r in rr[-2:]))
        self.assertIsNone(cov.proposal(rr, page, pdf, sec._parsed))

    def test_url_list_retains_labels_and_version(self):
        a = "https://news.example.kr./ 방송자료"
        b = "https://tools.example.org.analytics/ 통계 연구 소프트웨어(Ver 4.1)"
        pdf, page, refs = example([HEAD, A, B, ("u", a), ("v", b)])
        rr, _ = process(pdf, page, refs, "ab")
        self.assertEqual([r.get("title") for r in rr[2:]], ["방송자료", "통계 연구 소프트웨어(Ver 4.1)"])
        self.assertEqual(rr[-1]["raw"], b)
        self.assertIsNone(cov.proposal(rr, page, pdf, sec._parsed))

    def test_one_locator_or_two_copies_are_not_a_directory(self):
        from localblocks.reference_forms import _parallel_addresses

        link = "https://www.example.net/data(검색일: 2024/10/15)."
        other = "https://library.example.org/news(검색일: 2021/12/5)."
        pdf, page, refs = example([HEAD, A, D, ("u", link), ("v", other)])
        es = inv.inventory([refs["a"], refs["d"]], page, pdf)
        self.assertEqual(_parallel_addresses(es, 2), "link")
        self.assertFalse(_parallel_addresses(es[:3], 2))
        es[3].standalone = ["dots"]
        self.assertFalse(_parallel_addresses(es, 2))
        es[3].standalone = ["dots", "mineru"]
        es[3].raw = link
        self.assertFalse(_parallel_addresses(es, 2))
        es[3].raw = "https://doi.org/10.12345/data(검색일: 2024/1/1)."
        self.assertFalse(_parallel_addresses(es, 2))

    def test_named_public_dataset_between_works(self):
        text = "환경부, EIS(환경정보시스템)"
        pdf, page, refs = example([HEAD, A, ("s", text), B])
        rr, _ = process(pdf, page, refs, "ab")
        self.assertEqual([r["uid"] for r in rr], list("asb"))
        self.assertEqual(rr[1]["authors"], ["환경부"])
        self.assertEqual(rr[1]["title"], "EIS(환경정보시스템)")
        self.assertIsNone(rr[1].get("year"))
        self.assertIsNone(cov.proposal(rr, page, pdf, sec._parsed))

    def test_independent_unicode_paths_and_repeated_address(self):
        root = "https://archive.example.org/wiki/"
        listing = [
            root + v + " (검색일: 2020/12/13)." for v in ["서지", "서지/목록", "서지_(역사)", "서지"]
        ]
        pdf, page, refs = example([HEAD, A, B, *zip("uvwx", listing)])
        rr, audit = process(pdf, page, refs, "abv")
        self.assertEqual([r["raw"] for r in rr[2:]], listing[:3])
        self.assertIsNone(cov.proposal(rr, page, pdf, sec._parsed))
        self.assertIn("repeated_lines", audit["reference_coverage"]["events"][0]["readings"])

    def test_complete_only_truncated_scheme_with_independent_source(self):
        url = "https://archive.example.org/wiki/서지 (검색일: 2019/10/10)."
        pdf, page, refs = example([HEAD, A, ("target", url), B])
        rr = [refs["a"], dict(refs["target"], raw=url[5:]), refs["b"]]
        es = inv.inventory(rr, page, pdf)
        changes = cov.clipped_entries(rr, es)
        self.assertEqual(list(changes), [1])
        self.assertEqual(changes[1].raw, url)
        es[1].standalone = ["dots"]
        self.assertFalse(cov.clipped_entries(rr, es))

    def test_report_series_with_long_common_imprint(self):
        def work(letter, subject):
            return f"Central Office for Public Schools. (2022{letter}). {subject} Curriculum. Circular of the National Board of Education. Science Teaching Series. Education Press."

        science = work("a", "Biology")
        maths = work("b", "Mathematics")
        pdf, page, refs = example([HEAD, A, ("r1", science), ("r2", maths), B])
        rr, _ = process(pdf, page, refs, ["a", "r1", "b"])
        self.assertEqual([r["raw"] for r in rr], [A[1], science, maths, B[1]])
        self.assertIsNone(cov.proposal(rr, page, pdf, sec._parsed))

    def test_matching_page_range_and_title_block_a_second_copy(self):
        base = "대학생의 학업과 연구 활동에 대한 인식 변화와 진로계획 전공 선택 및 학업 효능감에 관한 종단 연구. 교육학연구, 22(1), 118-142."
        old = "이연수·김기영(2021). " + base
        conflicting = "이연수(2023). " + base
        pdf, page, refs = example([HEAD, A, ("x", old), ("y", conflicting), B])
        rr, _ = process(pdf, page, refs, "axb")
        self.assertEqual([v["uid"] for v in rr], list("axb"))

    def test_organization_and_city_are_not_fragments_of_a_title(self):
        text = "Ministry of Culture[MOC]. (2021a). National Strategy for Libraries. Daejeon, Republic of Korea."
        link = "Department of Education. (2020a, April 2). Teaching and Learning. Retrieved from https://example.org/reports"
        pdf, page, refs = example([HEAD, A, ("x", text), ("y", link), B])
        rr, _ = process(pdf, page, refs, "ab")
        self.assertEqual(rr[1]["authors"], ["Ministry of Culture"])
        self.assertEqual(rr[1]["title"], "National Strategy for Libraries")
        self.assertEqual(rr[1]["source"], "Daejeon, Republic of Korea")
        self.assertEqual(rr[2]["authors"], ["Department of Education"])
        self.assertEqual(rr[2]["title"], "Teaching and Learning")
        self.assertEqual(rr[2]["year"], "2020")

    def test_bullet_and_repeat_marker_are_not_people(self):
        first = "• 이영수 외 번역, 『문화와 사회 1』(문학사, 2019)."
        second = "● ________, 『문화와 사회 2』(문학사, 2019)."
        pdf, page, refs = example([HEAD, A, ("r1", first), ("r2", second), B])
        refs["r1"]["authors"] = ["•", "이영수", "번역"]
        rr, _ = process(pdf, page, refs, ["a", "r1", "b"])
        self.assertEqual([r.get("uid") for r in rr], ["a", "r1", "r2", "b"])
        self.assertEqual(rr[2]["authors"], ["이영수"])
        self.assertEqual(rr[2]["raw"], second)


class RecoveredStarts(TestCase):
    @staticmethod
    def work(uid, head, rest="", p=1):
        lines = [inv.Line(p, 0.1, 0.15, 0.87, 0.18, head)]
        if rest:
            lines.append(inv.Line(p, 0.16, 0.20, 0.87, 0.23, rest))
        text = (head + " " + rest).strip()
        return inv.Entry(
            lines, uid=uid, raw=text, token=inv.key(text), kind="dated", channels=["dots", "paddle"]
        )

    def setUp(self):
        self.a = self.work(
            "a", "Park, K. (2020). Learning in a multilingual", "classroom. Journal of Education, 7, 21-32."
        )
        self.b = self.work(
            "b", "Lee, Y. (2016). A critical study of", "motivation. Educational Studies, 14, 100-112.", p=2
        )
        self.c = self.work(
            "c",
            "Ryu, H. (2019). Academic achievement in",
            "the classroom. School Psychology, 4, 87-102.",
            p=2,
        )

    def row(self, text, ref=None, **flags):
        ref = ref or self.a
        return dict(raw=text, uid=ref.uid, page=ref.page, **flags)

    def recover(self, rows, others, page=lambda p: {"unified": []}):
        edits = [(j, None, "keep") for j in range(len(rows))] + [(None, self.a, "insert")]
        return cov.displaced_starts(rows, edits, [self.a, *others], page)[0]

    def test_whole_suffix_restored_separately(self):
        rows = [self.row(self.a.start.text + " " + self.b.raw)]
        found = self.recover(rows, [self.b])
        self.assertCountEqual([e.token for _, e, _ in found], [self.a.token, self.b.token])
        self.assertTrue(
            all(i == 0 and action == "realign" and e.fragments == [0] for i, e, action in found)
        )

    def test_closed_chain_recovers_each_paper_once(self):
        rows = [
            self.row(self.a.start.text + " " + self.b.lines[1].text),
            self.row(self.b.start.text + " " + self.c.lines[1].text, self.b),
            self.row(self.c.start.text, self.c),
        ]
        found = self.recover(rows, [self.b, self.c])
        self.assertCountEqual([e.token for _, e, _ in found], [self.a.token, self.b.token, self.c.token])
        self.assertEqual(sum(action == "insert" for _, _, action in found), 0)
        broken = self.recover(rows[:2], [self.b, self.c])
        self.assertEqual([a for _, _, a in broken], ["keep", "keep", "insert"])

    def test_ambiguous_or_protected_suffix_is_never_dropped(self):
        mixed = self.a.start.text + " " + self.b.raw
        for flags in (
            {"manual": True},
            {"source_review": {"verified": True}},
            {"num": "12"},
            {"printed_structure": {"full_text": "a different verified title"}},
        ):
            with self.subTest(flags=flags):
                self.assertEqual(self.recover([self.row(mixed, **flags)], [self.b])[0][2], "keep")
        self.assertEqual(self.recover([self.row(mixed)], [self.b, self.b])[0][2], "keep")
        self.assertEqual(
            self.recover([self.row(self.a.start.text + " Other work (2020). Berlin.")], [self.b])[0][2],
            "keep",
        )
        self.b.channels = ["dots"]
        self.assertEqual(self.recover([self.row(mixed)], [self.b])[0][2], "keep")

    def test_url_of_clipped_work_stays_with_its_title(self):
        link = self.work("a", "https://example.org/publications/2000/0091")
        prior = self.row(self.a.start.text + " Journal of Education, 7, 21-32. " + link.raw)
        found = self.recover([prior], [link])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1].raw, self.a.raw + " " + link.raw)
        link.uid = "other"
        self.assertEqual(len(self.recover([prior], [link])), 2)

    def test_minority_ocr_year_loop_is_not_an_independent_citation(self):
        old = "Park, K. (2020). " + " ".join(str(y) + "." for y in range(1920, 2210))
        refs = [self.row(old)]
        votes = [
            {"ch": ch, "text": s}
            for ch, s in [("dots", self.a.raw), ("paddle", self.a.raw), ("mineru", old)]
        ]

        def page(p):
            return {"unified": [{"uid": "a", "readings": votes}]}

        self.assertEqual(len(self.recover(refs, [], page)), 2)
        self.a = self.work(
            "a",
            "Park, K., Hudson, A., & Davis, T. (2020). Learning in",
            "modern schools. Education, 8, 19-50.",
        )
        refs[0]["raw"] = old.replace("Park, K.", "Park, K., Hudson, A., & Davis, T.")
        for r in votes:
            r["text"] = refs[0]["raw"] if r["ch"] == "mineru" else self.a.raw
        self.assertEqual(len(self.recover(refs, [], page)), 1)
        votes.pop(0)
        self.assertEqual(len(self.recover(refs, [], page)), 2)

    def test_footer_must_repeat_with_matching_page_increment(self):
        PDF, _, _ = example([("s", "Education Research Yearbook ∙ 211")], [], [])
        PDF[0].lines[0]["bbox"] = [130, 916, 800, 934]
        line = inv.Line(3, 0.13, 0.916, 0.80, 0.934, "Education Research Yearbook ∙ 213")
        self.assertTrue(inv._running_folio(line, PDF))
        line.text = "Education Research Yearbook ∙ 215"
        self.assertFalse(inv._running_folio(line, PDF))
        line.text = "A survey of public schools ∙ 213"
        self.assertFalse(inv._running_folio(line, PDF))

    def test_distinct_books_have_two_titles_even_for_the_same_year(self):
        head = "Green, Alice, Observations on the history of science. Academic Press, 2009."
        tail = "------. An introduction to historical methods. Academic Press, 2009."
        previous = self.work("a", head)
        next_book = self.work("b", tail)
        next_book.kind = "ditto"
        old = [self.row(head, authors=["Green"], title="Alice")]
        edits = [(0, None, "keep"), (None, next_book, "insert")]
        self.assertEqual(cov._paired_books(old, edits, [previous, self.c, next_book]), {})
        fields = cov._paired_books(old, edits, [previous, next_book])
        self.assertEqual(fields[0]["authors"], ["Green, Alice"])
        self.assertEqual(fields[1]["authors"], fields[0]["authors"])
        self.assertEqual(fields[0]["title"], "Observations on the history of science")
        self.assertEqual(fields[1]["title"], "An introduction to historical methods")
        self.assertEqual(fields[1]["publisher"], "Academic Press")
        self.assertEqual(edits[0][2], "complete")


class AdditionalSources(TestCase):
    work = staticmethod(RecoveredStarts.work)

    def setUp(self):
        self.left = self.work("a", "Kim, J. (2010). Music. Journal of Arts, 12, 60-69.")
        self.right = self.work("c", "Son, P. (2012). Books. Journal of Arts, 13, 20-25.")

    def test_cross_page_doi_needs_continuation_and_two_readings(self):
        item = self.work(
            "b", "Lee, A., Kim, H., Park, D.,", "Jin, S. (2013). A study of bilingual reading."
        )
        item.lines.append(
            inv.Line(2, 0.16, 0.1, 0.87, 0.13, "Reading, 3, 22-41. https://doi.org/10.1234/example")
        )
        item.raw += " " + item.lines[-1].text
        item.token = inv.key(item.raw)
        self.right.start.p = 2
        group = [self.left, item, self.right]
        self.assertEqual(cov._omitted_in_run(group, 1, {0, 2}), "doi_publication")
        self.assertFalse(cov._omitted_in_run(group, 1, {0}))
        item.channels.pop()
        self.assertFalse(cov._omitted_in_run(group, 1, {0, 2}))

    def test_bullet_web_entry_only_in_a_confirmed_list(self):
        group = [self.work("a", f"• https://example.org/report/{i}, 2020.11.25.") for i in range(3)]
        group[1].standalone = ["dots", "paddle"]
        self.assertEqual(cov._omitted_in_run(group, 1, {0, 2}), "link")
        self.assertFalse(cov._omitted_in_run(group, 1, {0}))
        group[1].tag = "그림 출처"
        self.assertFalse(cov._omitted_in_run(group, 1, {0, 2}))

    def test_profile_swallowed_by_numbered_item(self):
        prefix = "[8] Kim, S. and R. Song, The role of vocabulary"
        item = self.work("b", prefix + " in bilingual speech. Journal of Linguistics, 9(1), 40-58, 2017.")
        refs = [self.work("a", "[7] " + self.left.raw), item, self.work("c", "[9] " + self.right.raw)]
        rows = [{"uid": r.uid, "page": r.page, "raw": r.raw} for r in refs]
        rows[1]["raw"] = prefix + " [준회원] 2018년 서울대학교 박사"
        [(index, entry)] = list(cov._interrupted_number(rows, refs))
        self.assertEqual((index, entry.raw), (1, item.raw))
        rows[1]["manual"] = True
        self.assertFalse(list(cov._interrupted_number(rows, refs)))
        del rows[1]["manual"]
        self.assertFalse(list(cov._interrupted_number(rows, refs + [item])))
        item.channels.pop()
        self.assertFalse(list(cov._interrupted_number(rows, refs)))

    def test_standalone_volume_must_share_title_block(self):
        title = self.work("a", "김하나, “한국 문학의 형성과 변화”, 문학연구,")
        volume = self.work("a", "12(3), 2019, pp. 125-148.")
        volume.start.y = 0.2
        result = cov._join_citation_lines([title, volume])
        self.assertEqual([r.raw for r in result], [title.raw + " " + volume.raw])
        self.assertTrue(result[0].alternatives["isolated_imprint"])
        volume.uid = "b"
        self.assertEqual(len(cov._join_citation_lines([title, volume])), 2)

    def test_append_url_once_only_with_title_agreement(self):
        title = self.work("a", "West, A. (2019). Improving assessment for young readers.")
        url = self.work("b", "https://example.org/improving-assessment-for-young-readers")
        url.standalone = url.channels.copy()
        url.start.y = 0.2
        rows = [{"raw": title.raw, "uid": title.uid, "page": 1}]
        [(i, e)] = list(cov._matched_address(rows, [title, url]))
        self.assertEqual((i, e.raw), (0, title.raw + " " + url.raw))
        self.assertFalse(list(cov._matched_address([*rows, {"raw": url.raw}], [title, url])))
        url.token = inv.key("https://example.org/other-article-in-the-same-issue")
        self.assertFalse(list(cov._matched_address(rows, [title, url])))

    def test_grouped_addresses_require_repeated_pattern(self):
        entries = []
        for label, code in [("문화재단", "ABC"), ("미술협회", "XYZ")]:
            name = self.work(code, f"{label}({code}).")
            url = self.work(code + "2", f"https://example.org/{code} (검색일: 2021년 9월 3일).")
            url.start.y = 0.2
            name.standalone = url.standalone = name.channels.copy()
            entries.extend([name, url])
        self.assertEqual(len(cov._source_and_address(entries[:2])), 2)
        self.assertEqual(
            [a.raw for a in cov._source_and_address(entries)],
            [entries[k].raw + " " + entries[k + 1].raw for k in [0, 2]],
        )

    def test_access_date_is_not_a_publication_year(self):
        row = {
            "raw": "어학원(n.d.). 책임, 사랑, 배려, 존중. 국어사전. https://example.org에서2019년11월11일인출.",
            "year": "2019",
        }
        cov._source_details(row)
        self.assertIsNone(row["year"])
        self.assertEqual(row["source"], "국어사전")
        self.assertEqual(row["title"], "책임, 사랑, 배려, 존중")
        dated = {"raw": "홍길동(2018). 문학. https://example.org/ 방문일: 2023.04.16", "year": "2018"}
        cov._source_details(dated)
        self.assertEqual(dated["year"], "2018")

    def test_legal_title_and_press_date(self):
        law = {"raw": "≪법률정보센터≫, <교육법시행령>, <https://example.org/law?id=51#>."}
        cov._source_details(law)
        self.assertEqual((law["source"], law["title"]), ("법률정보센터", "교육법시행령"))
        release = {"raw": "지역통신. 2016/1/2. “새로운 과학기술전당 준공식.”"}
        cov._source_details(release)
        self.assertEqual((release["year"], release["title"]), ("2016", "새로운 과학기술전당 준공식"))

    def test_unnumbered_serial_issue_fields(self):
        row = {"raw": "홍길동, 교육정책에 관한 연구, 교육연구, 통권 제11호, 교육연구소."}
        cov._source_details(row)
        self.assertEqual(
            (row["authors"], row["source"], row["issue"], row["publisher"]),
            (["홍길동"], "교육연구", "11", "교육연구소"),
        )
