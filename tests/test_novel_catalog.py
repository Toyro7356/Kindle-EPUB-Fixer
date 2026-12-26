"""Directory preservation and selection across parsing, quoting and EPUB creation."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from lxml import etree, html

from src import source_service
from src.epub_validator import validate_epub
from src.novel_build import NovelBuildOptions, build_novel_epubs
from src.novel_catalog import NovelCatalog, NovelVolume
from src.novel_source import NovelReadOptions
from src.sources.esjzone.source import EsjzoneSource
from src.sources.masiro.source import MasiroSource


ESJ = "https://www.esjzone.cc/detail/1.html"
MASIRO = "https://masiro.me/admin/novelView?novel_id=1"


def esj_detail(body):
    return ('<h2>全站推荐</h2><div class="book-detail"><h2>【完结】山谷</h2></div>'
            '<div id="chapterList">' + body + '</div>')


def masiro_detail(folders, chapters, extra=""):
    return ('<div class="n-h"><div class="novel-title">山谷 | 完结</div></div>'
            f'<script id="f-chapters-json">{json.dumps(folders)}</script>'
            f'<script id="chapters-json">{json.dumps(chapters)}</script>' + extra)


def adapter(url, detail, **kwargs):
    client = Mock()
    client.absolute_url.side_effect = lambda value: value
    body = '<div class="forum-content nvl-content"><p>这一章的正文。</p></div>'
    client.get_document.side_effect = lambda link, **_: html.document_fromstring(detail if link == url else body)
    cls = EsjzoneSource if url == ESJ else MasiroSource
    return cls(client, lambda _: None, **kwargs)


def nav_entries(path):
    with ZipFile(path) as epub:
        nav = etree.fromstring(epub.read("OEBPS/nav.xhtml"))
        ncx = etree.fromstring(epub.read("OEBPS/toc.ncx"))
        nodes = [(len(list(a.iterancestors("{*}li"))), a.text) for a in nav.iter("{*}a")]
        legacy = [(len(list(a.iterancestors("{*}navPoint"))), a.findtext("{*}text"))
                  for a in ncx.iter("{*}navLabel")]
        assert nodes == legacy, (nodes, legacy)
        return nodes[1:]


class NovelCatalogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = directory.name

    def export(self, source, url, **options):
        paths = build_novel_epubs(source, NovelBuildOptions(url, output_dir=self.out, **options), lambda _: None)
        for path in paths:
            self.assertFalse(validate_epub(path))
            with ZipFile(path) as epub:
                opf = etree.fromstring(epub.read("OEBPS/content.opf"))
                self.assertEqual(opf.findtext(".//{*}title"), Path(path).stem)
        return paths

    def test_esj_summary_is_scoped_and_mixed_flat_chapters_remain_at_root(self):
        source = adapter(ESJ, esj_detail("""
            <a href="/0">引子</a>
            <details><summary>第2卷 上</summary><p><a href="/1">序章</a></p>
              <a href="/1">重复</a><a href="/2">第一章</a></details>
            <details><summary><span>第2卷 下</span></summary><div><a href="/3">序章</a></div></details>
            <a href="/4">后记</a><details><summary>空卷</summary></details>"""))
        data = source_service.catalog(source, ESJ)
        self.assertEqual(data["chapter_count"], 5)
        self.assertEqual(data["title"], "山谷")
        self.assertIn("详情区", data["recognition"]["basis"])
        self.assertEqual([v["chapter_count"] for v in data["volumes"]], [2, 2, 1])
        self.assertEqual([v["export_label"] for v in data["volumes"]], ["未分卷章节", "02 上", "02 下"])
        self.assertEqual(data["volumes"][0]["recognition"]["confidence"], "low")
        self.assertEqual(data["chapters"][1]["volume_id"], data["volumes"][1]["id"])
        path, = self.export(source, ESJ)
        self.assertEqual(nav_entries(path), [(1, "引子"), (1, "02 上"), (2, "序章"), (2, "第一章"),
                                             (1, "02 下"), (2, "序章"), (1, "后记")])

    def test_esj_paragraph_non_heading_duplicate_and_overrides(self):
        source = adapter(ESJ, esj_detail("""
            <p>第一卷</p><a href="/1">开头</a><a href="/2">第二章</a>
            <a class="non" href="#">第一卷</a><a href="/3">再版</a><a href="/4">第二章</a>"""))
        volumes = source_service.catalog(source, ESJ)["volumes"]
        first, second = [v["id"] for v in volumes]
        self.assertNotEqual(first, second)
        self.assertTrue(all(v["recognition"]["conflicts"] for v in volumes))
        self.assertEqual([v["resolved_label"] for v in volumes], ["01", "01 (2)"])
        paths = self.export(source, ESJ, volume_ids=(second, first), title_override="【完结】自定",
                            volume_title_overrides={second: "01 台版"}, max_chapters=1, split_volumes=True)
        self.assertEqual([Path(path).stem for path in paths], ["【完结】自定 01", "【完结】自定 01 台版"])
        self.assertEqual([nav_entries(path) for path in paths], [[(1, "开头")], [(1, "再版")]])
        path, = self.export(source, ESJ, chapter_start=2, chapter_end=3)
        self.assertEqual(nav_entries(path), [(1, "01"), (2, "第二章"), (1, "01 (2)"), (2, "再版")])

    def test_esj_wrapped_headings_in_different_series_are_not_duplicates_or_peers(self):
        source = adapter(ESJ, esj_detail("""
            <details><summary>本篇</summary><p><a href="#" class="non">第1卷</a></p>
            <a href="/1">正篇</a><p>第2卷</p><a href="/2">续篇</a></details>
            <details><summary>外传</summary><p>第1卷</p><a href="/3">番外篇</a>
            <p>短篇 3</p><a href="/4">未确认</a></details>"""))
        rows = source_service.catalog(source, ESJ)["volumes"]
        self.assertEqual([row["resolved_label"] for row in rows], ["01", "02", "01", "短篇 3"])
        self.assertFalse(rows[2]["recognition"]["conflicts"])
        self.assertIn("孤立数字", rows[3]["recognition"]["summary"])
        paths = self.export(source, ESJ, split_volumes=True)
        self.assertEqual([Path(p).stem for p in paths], ["山谷 本篇 01", "山谷 本篇 02", "山谷 外传 01", "山谷 外传 短篇 3"])
        path, = self.export(source, ESJ)
        self.assertEqual(nav_entries(path), [(1, "本篇"), (2, "01"), (3, "正篇"), (2, "02"), (3, "续篇"),
                                             (1, "外传"), (2, "01"), (3, "番外篇"), (2, "短篇 3"), (3, "未确认")])

    def test_different_statuses_and_conflicting_markers_explain_fallback(self):
        names = ("第一卷和第二卷", "第3至1卷", "第4卷（上・下）")
        data = NovelCatalog("【连载中】山谷 | 完结", [
            NovelVolume(str(i), name, 1) for i, name in enumerate(names)
        ]).preview()
        self.assertEqual(data["title"], "山谷")
        self.assertIn("并存", data["recognition"]["summary"])
        for row, expected in zip(data["volumes"], ("多个卷号", "范围", "分册"), strict=True):
            self.assertEqual(row["export_label"], row["title"])
            self.assertIn(expected, row["recognition"]["conflicts"][0])

    def test_masiro_folders_preserve_parentage_and_readable_order(self):
        detail = masiro_detail(
            [{"id": 1, "title": "本篇"}, {"id": 10, "parent_id": 1, "title": "第1卷"},
             {"id": "20", "parent_id": "1", "title": "第2卷"}],
            [{"id": 2, "parent_id": 20, "title": "序章"}, {"id": 1, "parent_id": "10", "title": "序章"},
             {"id": "1", "parent_id": 20, "title": "重复"}, {"id": 3, "parent_id": 10, "title": "正篇"}])
        source = adapter(MASIRO, detail)
        data = source_service.catalog(source, MASIRO)
        self.assertEqual([c["id"] for c in data["chapters"]], ["1", "3", "2"])
        self.assertEqual([c["parent_id"] for c in data["chapters"]], ["10", "10", "20"])
        self.assertEqual([v["id"] for v in data["volumes"]], ["10", "20"])
        self.assertEqual(data["volumes"][0]["ancestors"][0]["title"], "本篇")
        path, = self.export(source, MASIRO)
        self.assertEqual(nav_entries(path), [(1, "本篇"), (2, "01"), (3, "序章"), (3, "正篇"),
                                             (2, "02"), (3, "序章")])
        paths = self.export(source, MASIRO, split_volumes=True)
        self.assertEqual([Path(path).stem for path in paths], ["山谷 本篇 01", "山谷 本篇 02"])

    def test_masiro_broken_or_missing_parent_stays_flat(self):
        for folders in ([], [{"id": 8}], [{"id": 8, "title": "A", "parent_id": "8"}],
                        [{"id": 8, "title": "A"}, {"id": 8, "title": "B"}]):
            with self.subTest(folders=folders):
                source = adapter(MASIRO, masiro_detail(folders, [{"id": 1, "parent_id": 8, "title": "序"}]))
                data = source_service.catalog(source, MASIRO)
                self.assertFalse(data["volumes"])
                self.assertTrue(data["conflicts"])
                self.assertEqual(data["chapters"][0]["parent_id"], "8")
                self.assertEqual(source.read(MASIRO, NovelReadOptions()).title, "山谷")
                with self.assertRaisesRegex(ValueError, "按章节"):
                    self.export(source, MASIRO, split_volumes=True)

    def test_masiro_visible_prices_and_embedded_folders(self):
        detail = masiro_detail([{"id": 18, "title": "第一卷"}],
                               [{"id": 5, "parent_id": 18, "title": "序", "cost": 9}],
                               '<ul class="episode-ul" data-title="外传">'
                               '<a href="/admin/novelReading?cid=5"><li class="episode-box"><span>序章</span>'
                               '<small>2G</small></li></a></ul>')
        source = adapter(MASIRO, detail)
        data = source_service.catalog(source, MASIRO)
        self.assertEqual(data["chapters"][0]["volume_id"], "18")
        self.assertEqual(data["chapters"][0]["cost"], 2)
        self.assertIn("卷名不同", data["conflicts"][0])

    def test_quote_uses_exact_export_range_and_refuses_stale_or_unselected_volume(self):
        detail = masiro_detail([{"id": 10, "title": "第一卷"}, {"id": 20, "title": "第二卷"}],
                               [{"id": i, "parent_id": 10 if i < 3 else 20, "title": f"章{i}", "cost": i}
                                for i in range(1, 5)])
        source = adapter(MASIRO, detail, auto_purchase=True, approved_count=2, max_purchase_cost=6)
        options = NovelReadOptions(chapter_start=2, chapter_end=2)
        self.assertEqual(source_service.quote(source, MASIRO, options, split=True)["total_cost"], 6)
        self.assertEqual(source_service.quote(source, MASIRO, options)["total_cost"], 2)
        self.assertEqual(source_service.quote(source, MASIRO, NovelReadOptions(volume_ids=("20",)))["total_cost"], 7)
        with self.assertRaisesRegex(ValueError, "重新读取"):
            source_service.quote(source, MASIRO, NovelReadOptions(volume_ids=("9",)))
        with self.assertRaisesRegex(ValueError, "未选择"):
            self.export(source, MASIRO, volume_ids=("10",), volume_title_overrides={"20": "手动"})
        with self.assertRaisesRegex(RuntimeError, "报价已变化"):
            self.export(source, MASIRO, volume_ids=("10",))
        source.reader.client.post_form_json.assert_not_called()
        paths = self.export(source, MASIRO, split_volumes=True, chapter_start=2, chapter_end=2)
        self.assertEqual([nav_entries(p) for p in paths], [[(1, "章2")], [(1, "章4")]])
        source.reader.client.post_form_json.assert_not_called()
        self.assertEqual([call.args[0] for call in source.reader.client.get_document.call_args_list
                          if "cid=" in call.args[0]], ["/admin/novelReading?cid=2", "/admin/novelReading?cid=4"])

    def test_unavailable_volume_does_not_leave_empty_section_or_repeat_skips(self):
        detail = masiro_detail([{"id": i, "title": f"第{i}卷"} for i in range(1, 4)],
                               [{"id": i, "parent_id": i, "title": f"章{i}", "cost": int(i == 2)}
                                for i in range(1, 4)])
        source = adapter(MASIRO, detail)
        books = list(source.iter_books(MASIRO, NovelReadOptions(), split=True))
        self.assertEqual([b.title for b in books], ["山谷 01", "山谷 03"])
        self.assertEqual([title for b in books for title in b.skipped_chapters], ["章2"])
        path, = self.export(source, MASIRO)
        self.assertEqual(nav_entries(path), [(1, "01"), (2, "章1"), (1, "03"), (2, "章3")])

    def test_naming_evidence_is_based_on_rules_not_percentages(self):
        data = NovelCatalog("【完结】山谷", [NovelVolume(str(i), name, 1) for i, name in enumerate(
            ("第2卷 上", "第2卷 下", "第4～第6卷 合集", "山谷 91", "番外"))]).preview(title_override="自定")
        self.assertEqual((data["original_title"], data["suggested_title"], data["title"]),
                         ("【完结】山谷", "山谷", "自定"))
        self.assertIn("完结", data["recognition"]["basis"])
        first, second, span, weak, extra = data["volumes"]
        self.assertEqual(first["recognition"]["confidence"], "high")
        self.assertFalse(second["recognition"]["conflicts"])
        self.assertIn("范围", span["recognition"]["summary"])
        self.assertIn("孤立数字", weak["recognition"]["conflicts"][0])
        self.assertEqual(extra["recognition"]["confidence"], "low")
