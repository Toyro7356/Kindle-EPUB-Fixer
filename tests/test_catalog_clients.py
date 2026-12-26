"""Use identical source directories for CLI, Android and browser-engine regression tests."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from lxml import etree, html

from src import backend_cli
from src.local_book import local_book
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.sources.lightnovel import BASE_URL
from tests.test_android_bridge import mobile
from tests.test_novel_catalog import ESJ, MASIRO, esj_detail, masiro_detail, nav_entries
from web.webpage import parse, parse_json, web_plan


LIGHT = f"{BASE_URL}/cn/book/1"
NAMES = ("第2卷 上", "第2卷 下", "外传 第2卷", "第4～第6卷 合集")
LABELS = ["02 上", "02 下", "外传 02", "04–06 合集"]


def fixture(source):
    if source == "esjzone":
        return esj_detail("".join(
            f'<details><summary>{name}</summary><a href="/forum/1/{i}.html">序章</a></details>'
            for i, name in enumerate(NAMES, 1)))
    return masiro_detail([{"id": i, "title": title} for i, title in enumerate(NAMES, 1)],
                         [{"id": i, "title": "序章", "parent_id": i} for i in range(1, 5)])


def light_catalog(action, **kwargs):
    if action == "get-book-volumes":
        return [dict(volume_id=i, title=title, chapter_count=1) for i, title in enumerate(NAMES, 1)]
    return [dict(chapter_id=kwargs["volume_id"], title="序章")]


def light_api(action, **kwargs):
    if action == "get-book-detail":
        return {"title": "【完结】山谷"}
    if action == "get-volume-chapters":
        return {"list": light_catalog(action, **kwargs)}
    return {"unlocked": 1, "body_snapshot": {"body_html": "<p>正文</p>"}}


class ClientParityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in ("android", "cli", "web"):
            (self.root / name).mkdir()
        self.callback = Mock()
        self.callback.stopped.return_value = False
        for source, name, url in (("masiro", "MasiroClient", MASIRO), ("esjzone", "EsjzoneClient", ESJ)):
            def document(link, source=source, url=url, **kwargs):
                return html.document_fromstring(fixture(source) if link == url else
                                                '<div class="forum-content nvl-content"><p>正文</p></div>')
            self.enterContext(patch(f"src.sources.{source}.client.{name}.get_document", side_effect=document))
        self.enterContext(patch("src.sources.lightnovel.LightNovelClient.catalog", side_effect=light_catalog))
        self.enterContext(patch("src.sources.lightnovel.LightNovelClient.read_api", side_effect=light_api))

    def cli(self, source, url, *args):
        stream = StringIO()
        argv = ["backend", "--novel-source", source, "--novel-url", url, *args,
                "--output-dir", str(self.root / "cli")]
        with patch.object(sys, "argv", argv), redirect_stdout(stream):
            backend_cli.main()
        return json.loads(stream.getvalue().splitlines()[-1])

    def android(self, source, url, operation, **kwargs):
        request = dict(work=str(self.root), output=str(self.root / "android"), source=source,
                       url=url, operation=operation, **kwargs)
        response = json.loads(mobile.execute(json.dumps(request), "", "Android", self.callback))
        self.assertNotIn("error", response)
        return response

    def check_parity(self, source, url):
        desktop = self.cli(source, url, "--novel-list-volumes")
        android = self.android(source, url, "catalog")
        if source == "lightnovel":
            web = json.loads(parse_json(json.dumps(dict(mode="light_catalog", title="【完结】山谷",
                volumes=[dict(id=str(i), title=name, chapter_count=1) for i, name in enumerate(NAMES, 1)]))))
        else:
            web = parse(fixture(source), source, url, "catalog")
        keys = [v["id"] for v in desktop["volumes"]]
        for preview in (desktop, android, web):
            self.assertEqual(preview["title"], "山谷")
            self.assertEqual(preview["original_title"], desktop["original_title"])
            self.assertEqual(preview["chapter_count"], 4)
            self.assertEqual([v["id"] for v in preview["volumes"]], keys)
            self.assertEqual([v["export_label"] for v in preview["volumes"]], LABELS)
            self.assertEqual([v["recognition"] for v in preview["volumes"]],
                             [v["recognition"] for v in desktop["volumes"]])
        title = "【完结】手动书名"
        labels = {keys[1]: "02 下 台版"}
        for split in (True, False):
            common = ["--novel-title=" + title, f"--novel-volume-title={keys[1]}=02 下 台版",
                      *["--novel-volume=" + key for key in reversed(keys)]]
            if split:
                common.append("--novel-split-volumes")
            desktop_paths = list(map(Path, self.cli(source, url, *common)["outputs"]))
            response = self.android(source, url, "convert", title=title, volume_titles=labels,
                                    volumes=keys[::-1], split=split)
            android_paths = [self.root / "android" / name for name in response["outputs"]]
            plans = web_plan(dict(title=title, volumes=web["volumes"], volume_ids=keys, labels=labels, split=split))
            web_paths = []
            for plan in plans["plans"]:
                text = "\n".join(line for row in plan["rows"] for line in (*row["headings"], "# 序章", "正文"))
                book = local_book(plan["title"], "作者", text, volume_syntax=True, volume_label=plan["volume_label"])
                path = KindleNovelEpubConverter(lambda _: None).convert(
                    book, EpubConversionOptions(output_dir=str(self.root / "web")))
                self.assertEqual(Path(path).name, plan["filename"])
                web_paths.append(Path(path))
            expected = [title + " " + label for label in ("02 上", "02 下 台版", *LABELS[2:])] if split else [title]
            for paths in (desktop_paths, android_paths, web_paths):
                self.assertEqual([path.stem for path in paths], expected)
                for path in paths:
                    with ZipFile(path) as book:
                        opf = etree.fromstring(book.read("OEBPS/content.opf"))
                        self.assertEqual(opf.findtext(".//{*}title"), path.stem)
                    self.assertEqual(nav_entries(path), [(1, "序章")] if split else [
                        (1, "02 上"), (2, "序章"), (1, "02 下 台版"), (2, "序章"),
                        (1, "外传 02"), (2, "序章"), (1, "04–06 合集"), (2, "序章")])

    def test_esjzone(self):
        self.check_parity("esjzone", ESJ)

    def test_masiro(self):
        self.check_parity("masiro", MASIRO)

    def test_lightnovel(self):
        self.check_parity("lightnovel", LIGHT)

    def test_web_draft_hierarchy_is_opt_in_and_checked(self):
        self.assertIn("## 注释", local_book("草稿", "", "# 正文\n## 注释").chapters[0].content_html)
        text = "## 本篇\n### 01\n# 序章\n一\n### 02\n# 序章\n二\n##\n# 附录\n三"
        book = local_book("草稿", "", text, volume_syntax=True)
        self.assertEqual([ch.nav_depth for ch in book.chapters], [0, 1, 2, 1, 2, 0])
        for bad in ("### 跳级\n# 第一章\n一", "## 空卷", "## 空卷\n## 下一卷\n# 序章\n一"):
            with self.assertRaises(ValueError):
                local_book("草稿", "", bad, volume_syntax=True)

    def test_long_titles_and_filename_collisions_after_sanitizing(self):
        title = "月夜来信" * 50
        labels = {"1": "第1卷/上", "2": "第1卷:上"}
        volumes = [dict(id=k, title=v, chapter_count=1) for k, v in labels.items()]
        plans = web_plan(dict(title=title, volumes=volumes, volume_ids=list(labels), labels=labels, split=True))
        for plan, suffix in zip(plans["plans"], (" 第1卷_上.epub", " 第1卷_上 (2).epub"), strict=True):
            book = local_book(plan["title"], "", "# 序章\n正文", volume_label=plan["volume_label"])
            self.assertEqual(book.title, title + " " + plan["volume_label"])
            self.assertLessEqual(len(plan["filename"].encode()), 255)
            self.assertTrue(plan["filename"].endswith(suffix))
            path = KindleNovelEpubConverter(lambda _: None).convert(
                book, EpubConversionOptions(output_dir=str(self.root / "long")))
            self.assertEqual(Path(path).name, plan["filename"])
