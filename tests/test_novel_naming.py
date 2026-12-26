import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.novel_naming import export_title, parse_book_title, parse_volume_name, volume_number
from src.novel_source import NovelBook, NovelChapter
from src.sources.lightnovel_parts.models import LightNovelVolume, volume_labels


class NovelNamingTests(unittest.TestCase):
    def test_remove_status_only_at_edges(self):
        for raw, expected in [
            ("【完结】 暗杀学科的天才教授", "暗杀学科的天才教授"),
            ("【本篇完结】 学院受害者", "学院受害者"),
            ("[已完結]　【連載中】作品（正文完結）", "作品"),
            ("完本：作品名", "作品名"),
            ("作品名 完结", "作品名"),
            ("山谷 | 完结", "山谷"),
            ("【已完結】｜山谷　｜ 【连载中】", "山谷"),
            ("山谷： 完本", "山谷"),
            ("【完】美的世界", "【完】美的世界"),
            ("【已完】山谷（完）", "山谷"),
            ("【完结】山谷 | 第二部", "山谷 | 第二部"),
            ("山谷 | 完结篇", "山谷 | 完结篇"),
            ("山谷 - 已完结", "山谷"),
            ("《完结》物语", "《完结》物语"),
            ("【完结）山谷", "【完结）山谷"),
            ("【悲報】标题", "【悲報】标题"),
            ("13年来侍奉的恶女倒下了", "13年来侍奉的恶女倒下了"),
            ("完结篇与【完结】之间", "完结篇与【完结】之间"),
            ("【完结】", "【完结】"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(export_title(raw), expected)
        self.assertEqual(export_title("【完结】书", "  【完结】自选名  "), "【完结】自选名")
        title = parse_book_title("【连载中】山谷 | 完结")
        self.assertEqual((title.original, title.display_name, title.status_tags),
                         ("【连载中】山谷 | 完结", "山谷", ("【连载中】", "完结")))

    def test_volume_numbers(self):
        for raw, expected in [
            ("１巻（2024-03-25 完本）", "01"), ("【悲報】另一种书名 2[台/繁]", "02"),
            ("３巻（2025-02-03 完本）", "03"), ("第4卷【2025-10-06 长假内一定更完】", "04"),
            ("5卷", "05"), ("卷 6", "06"), ("第七卷 后记", "07"), ("卷之八", "08"),
            ("Vol.９", "09"), ("Volume 10", "10"), ("第十一冊", "11"), ("第两百零二卷", "202"),
            ("第 ０４．５ 卷", "04.5"), ("第零卷", "00"), ("12", "12"), ("03. 初夏", "03"),
            ("2024-03-25 完本", ""), ("13年来侍奉的恶女倒下了", ""), ("2024", ""),
            ("第1卷和第2卷", ""), ("番外", ""), ("第2章", ""), ("第1-3卷", ""),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(volume_number(raw), expected)

    def test_assessment_volume_labels(self):
        # All 27 examples from the 2026-12-25 assessment. Ranges have no single number.
        cases = [
            ("第2卷 上", "02", "02 上"), ("第2卷 下", "02", "02 下"),
            ("第２巻（中）", "02", "02 中"), ("第10卷（台版）", "10", "10 台版"),
            ("第10卷（日版）", "10", "10 日版"), ("第3卷【重译】", "03", "03 重译"),
            ("外传 第2卷", "02", "外传 02"), ("番外 1", "01", "番外 01"),
            ("短篇集 第1卷", "01", "短篇集 01"), ("第2季 第1卷", "01", "第2季 01"),
            ("第2部 第4卷", "04", "第2部 04"),
            ("第4～第6卷 合集", "", "04–06 合集"), ("Vol. 1-3", "", "01–03"),
            ("全12卷", "", "全12卷"), ("共10卷", "", "共10卷"),
            ("第1至第3卷", "", "01–03"),
            ("12 岁的魔法师", "", "12 岁的魔法师"), ("30 天成为勇者", "", "30 天成为勇者"),
            ("12 月特典", "", "12 月特典"), ("EP. 01", "", "EP. 01"),
            ("第2章 1", "", "第2章 1"), ("Vol. IV", "04", "04"), ("第Ⅳ卷", "04", "04"),
            ("第壹卷", "01", "01"), ("第1卷（共12卷）", "01", "01"),
            ("第1巻 前編", "01", "01 前編"), ("第1巻 後編", "01", "01 後編"),
        ]
        for raw, expected_number, expected_label in cases:
            with self.subTest(raw=raw):
                self.assertEqual(volume_number(raw), expected_number)
                self.assertEqual(LightNovelVolume("7", raw, 1, "").export_label(single=False), expected_label)

    def test_volume_qualifiers_compose_before_disambiguation(self):
        names = ["外传 第３巻（下）【台版】", "外传 第三卷 下 日版", "第3卷", "第三卷", "第3卷 上"]
        volumes = [LightNovelVolume(str(i), name, 1, "") for i, name in enumerate(names)]
        self.assertEqual(list(volume_labels(volumes, volumes, {}).values()),
                         ["外传 03 下 台版", "外传 03 下 日版", "03", "03 (2)", "03 上"])
        self.assertEqual(list(volume_labels(volumes, volumes[1::2], {"1": "【完】自定义"}).values()),
                         ["【完】自定义", "03"])
        self.assertEqual([v.title for v in volumes], names)

    def test_independent_fields_and_catalog_evidence(self):
        name = parse_volume_name("外传 第３巻（下）【台版】")
        self.assertEqual((name.original, name.series, name.number, name.span, name.part, name.edition),
                         ("外传 第３巻（下）【台版】", "外传", "03", None, "下", "台版"))
        self.assertEqual(parse_volume_name("Vol. II–IV").span, ("02", "04"))
        for original, label in [
            ("第壹佰零贰卷 下册", "102 下册"), ("第３卷【台版】【重译】", "03 台版 重译"),
            ("原作 2[简体版]", "02 简体版"), ("外传说 第2卷", "02"),
            ("第10卷 上学的日子", "10"), ("第二季第三卷", "第二季 03"),
            ("第2卷(上)重译版", "02 上 重译版"), ("第４～６巻（上）【台版】", "04–06 上 台版"),
        ]:
            with self.subTest(original=original):
                self.assertEqual(parse_volume_name(original).display_name, label)
        volumes = [LightNovelVolume(str(i), title, 1, "") for i, title in enumerate(
            ("第1卷", "异名 2", "未来 99", "03. 夏天"))]
        self.assertEqual(volume_labels(volumes, volumes[1:], {}),
                         {"1": "02", "2": "未来 99", "3": "03"})
        self.assertEqual(volume_labels(volumes, [volumes[1]], {}), {"1": "02"})

    def test_deduplication_reserves_explicit_suffixes(self):
        volumes = [LightNovelVolume(str(i), "第2卷", 1, "") for i in range(3)]
        self.assertEqual(volume_labels(volumes, volumes, {"2": "02 (2)"}),
                         {"0": "02", "1": "02 (3)", "2": "02 (2)"})

    def test_ambiguous_volume_references_are_not_collapsed(self):
        for raw in ("全 １２ 冊", "共十巻", "第3至1卷", "第3卷～第1卷", "Vol. IIII", "第零百卷",
                    "第4卷和第6卷", "第1234卷", "Chapter 02", "2024-03-25", "Vol. 1-3 + 第5卷",
                    "12   天后", "第3话 02", "第1卷至第3卷和第4卷", "01 – 03", "2025 年 2 月 3",
                    "1-2-3卷", "第3卷 1-2", "第3卷（上・下）", "第1卷-第2卷-第3卷"):
            with self.subTest(raw=raw):
                self.assertEqual(volume_number(raw), "")
                self.assertEqual(LightNovelVolume("7", raw, 1, "").export_label(single=False), raw)

    def test_single_volume_without_a_number(self):
        volume = LightNovelVolume("112", "正文", 1, "")
        self.assertEqual(volume_labels([volume], [volume], {}), {"112": ""})
        self.assertEqual(volume_labels([volume], [volume], {"112": "序"}), {"112": "序"})

    def test_long_filenames_keep_volume_and_metadata(self):
        title = "月夜来信🌙" * 42 + " 03"
        book = NovelBook(title, "作者", "", chapters=[NovelChapter("序", "<p>正文</p>")], volume_label="03")
        converter = KindleNovelEpubConverter(lambda _: None)
        with tempfile.TemporaryDirectory() as folder:
            options = EpubConversionOptions(output_dir=str(Path(folder) / ("a" * 72)))
            for ending in (" 03.epub", " 03 (2).epub"):
                path = converter.convert(book, options)
                self.assertTrue(path.endswith(ending), path)
                with ZipFile(path) as epub:
                    opf = etree.fromstring(epub.read("OEBPS/content.opf"))
                    self.assertEqual(opf.findtext(".//{*}title"), title)
