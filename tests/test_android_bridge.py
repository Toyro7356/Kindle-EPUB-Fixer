from __future__ import annotations

import importlib.util
import io
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from lxml import etree, html

from src import backend_cli
from src.epub_validator import validate_epub
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.novel_source import NovelBook, NovelChapter, NovelSearchResult
from src.sources import transport
from src.sources.lightnovel import LightNovelPurchasePlan, LightNovelVolume, LightNovelResourcePost

MODULE = Path(__file__).parents[1] / "android/app/src/main/python/mobile.py"
spec = importlib.util.spec_from_file_location("android_mobile", MODULE)
mobile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mobile)


class MobileBridgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        environment = patch.dict(os.environ, {"KINDLE_EPUB_FIXER_TEMP_DIR": str(self.root)})
        environment.start()
        self.addCleanup(environment.stop)
        self.client = Mock()
        self.client.stopped.return_value = False
        self.request = {
            "work": str(self.root), "output": str(self.root),
            "source": "lightnovel", "url": "https://www.lightnovel.fun/cn/book/111",
        }
        self.book = NovelBook(
            title="旅途", author="范例", source_url=self.request["url"],
            chapters=[NovelChapter("起点", "<p>从第一章开始。</p>")],
        )

    def run_command(self, operation, cookie="", **kwargs):
        command = dict(self.request, operation=operation, **kwargs)
        return json.loads(mobile.execute(json.dumps(command), cookie, "Android", self.client))

    def test_repair_replaces_bad_mimetype_filters_junk_and_preserves_original(self):
        filename = KindleNovelEpubConverter(self.client.report).convert(
            self.book, EpubConversionOptions(output_dir=str(self.root)))
        with zipfile.ZipFile(filename, "r") as source, zipfile.ZipFile(self.root / "input.epub", "w") as target:
            for path in source.namelist():
                if path != "mimetype":
                    target.writestr(path, source.read(path))
            target.writestr("__MACOSX/toc", "junk")
            target.writestr("OEBPS/.DS_Store", "junk")
            target.writestr("mimetype", "wrong")
        original = self.root / "input.epub"
        before = original.read_bytes()
        response = self.run_command("repair", input=str(original))
        self.assertEqual(response, {"outputs": ["book.epub"]})
        self.assertEqual(before, original.read_bytes())
        result = self.root / "book.epub"
        with zipfile.ZipFile(result) as archive:
            self.assertEqual(archive.infolist()[0].filename, "mimetype")
            self.assertEqual(archive.infolist()[0].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(archive.read("mimetype"), b"application/epub+zip")
            self.assertFalse(any("__MACOSX" in name or ".DS_Store" in name for name in archive.namelist()))
        self.assertFalse(validate_epub(str(result)))

    def test_cancellation_during_extraction_discards_temporary_files(self):
        source = self.root / "input.epub"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("OPS/cover.png", bytes(300_000))
        self.client.stopped.side_effect = [False, False, False, False, True]
        response = self.run_command("repair", input=str(source))
        self.assertEqual(response, {"cancelled": True})
        self.assertEqual(list(self.root.iterdir()), [source])

    def test_missing_package_fails_without_publish(self):
        input_path = self.root / "input.epub"
        with zipfile.ZipFile(input_path, "w") as archive:
            archive.writestr("notes.txt", "no container")
        response = self.run_command("repair", input=str(input_path))
        self.assertIn("error", response)
        self.assertFalse((self.root / "book.epub").exists())

    @patch("src.sources.transport.socket.create_connection")
    @patch("src.sources.transport.socket.getaddrinfo")
    def test_virtual_dns_only_on_preset_site_https(self, lookup, connect):
        hosts = mobile.HOSTS["esjzone"]
        site = "www.esjzone.cc"
        for ip in ("127.0.0.1", "192.168.1.1", "10.1.1.1", "fd00::1"):
            lookup.return_value = [(None, None, None, "", (ip, 443))]
            with self.assertRaises(ValueError):
                transport._public_connection((site, 443), 5, None, virtual_hosts=hosts)
        lookup.return_value = [(None, None, None, "", ("198.18.0.12", 443))]
        for host, port in ((site, 80), ("cdn.example", 443), ("www.esjzone.cc.example", 443)):
            with self.assertRaises(ValueError):
                transport._public_connection((host, port), 5, None, virtual_hosts=hosts)
        with self.assertRaises(ValueError):
            transport._public_connection((site, 443), 5, None)
        connect.assert_not_called()
        transport._public_connection((site, 443), 5, None, virtual_hosts=hosts)
        connect.assert_called_once_with(("198.18.0.12", 443), 5, None)

    def test_esjzone_entire_bridge_with_offline_html(self):
        def document(url, **kwargs):
            if "/detail/" in url:
                return html.fromstring("""
                    <div><div class="book-detail"><h2>薄荷</h2></div>
                    <ul class="book-detail"><li>作者：图书管理员</li></ul>
                    <div id="chapterList"><a href="/forum/1/1.html" data-title="起点">起点</a></div></div>""")
            return html.fromstring('<div><div class="forum-content"><p>初夏的阅读室</p></div></div>')

        args = {"url": "https://www.esjzone.cc/detail/1.html", "source": "esjzone"}
        with patch("src.sources.esjzone.client.EsjzoneClient.get_document", side_effect=document):
            info = self.run_command("catalog", **args)
            self.assertEqual(info.get("title"), "薄荷", info)
            self.assertEqual(info["chapters"], [{"title": "起点", "cost": 0}])
            result = self.run_command("convert", **args)
            self.assertIn("outputs", result, result)
            output = self.root / result["outputs"][0]
            self.assertFalse(validate_epub(str(output)))
            with zipfile.ZipFile(output) as archive:
                chapter, = [name for name in archive.namelist() if name.startswith("OEBPS/Text/chapter-")]
                body = etree.fromstring(archive.read(chapter)).find("{*}body")
                self.assertEqual(body.findtext("{*}h1"), "起点")
                self.assertEqual(body.findtext("{*}p"), "初夏的阅读室")

    def test_esjzone_missing_content_fails_without_output(self):
        def document(url, **kwargs):
            if "/detail/" in url:
                return html.fromstring('<div id="chapterList"><a href="/forum/1/1.html">起点</a></div>')
            return html.fromstring("<main><article>请先登录</article></main>")

        with patch("src.sources.esjzone.client.EsjzoneClient.get_document", side_effect=document):
            result = self.run_command("convert", source="esjzone", url="https://www.esjzone.cc/detail/1.html")
        self.assertIn("No chapters were fetched successfully", result.get("error", ""))
        self.assertNotIn("outputs", result)
        self.assertFalse(list(self.root.glob("*.epub")))

    def test_same_partial_book_on_cli_and_bridge(self):
        def document(url, **kwargs):
            if "/detail/" in url:
                return html.fromstring('<div id="chapterList"><a href="/one">第一章</a><a href="/two">未取得</a></div>')
            if url.endswith("/one"):
                return html.fromstring('<div class="forum-content"><p>初夏的阅读室</p><img src="/img.jpg"/></div>')
            return html.fromstring("<div>缺章</div>")

        from PIL import Image
        jpeg = io.BytesIO()
        Image.new("RGB", (24, 32)).save(jpeg, "JPEG")
        stream = io.StringIO()
        url = "https://www.esjzone.cc/detail/1.html"
        with patch("src.sources.esjzone.client.EsjzoneClient.get_document", side_effect=document), \
                patch("src.sources.esjzone.client.EsjzoneClient.get_bytes", return_value=jpeg.getvalue()):
            android = self.run_command("convert", source="esjzone", url=url)
            with patch("sys.argv", ["backend", "--novel-url", url, "--novel-source", "esjzone",
                                    "--output-dir", str(self.root)]), redirect_stdout(stream), self.assertRaises(SystemExit) as exit_code:
                backend_cli.main()
        self.assertEqual(exit_code.exception.code, 3)
        desktop = json.loads(stream.getvalue().splitlines()[-1])
        self.assertEqual(android["status"], "partial")
        self.assertEqual(android["missing_chapters"], ["未取得"])
        self.assertEqual(android["missing_chapters"], desktop["missing_chapters"])
        self.assertEqual(android["status"], desktop["status"])
        with zipfile.ZipFile(self.root / android["outputs"][0]) as first, zipfile.ZipFile(desktop["output"]) as second:
            parts = [name for name in first.namelist() if name.startswith(("OEBPS/Text/chapter-", "OEBPS/Images/"))]
            self.assertEqual(len(parts), 2)
            for name in parts:
                self.assertEqual(first.read(name), second.read(name))

    @patch("src.sources.esjzone.client.EsjzoneClient.get_bytes")
    def test_esjzone_only_illustration_unavailable_fails_without_output(self, fetch):
        fetch.side_effect = [
            '<div id="chapterList"><a href="/forum/1/1.html">插图</a></div>'.encode(),
            b'<div class="forum-content"><img src="/missing.png"></div>',
            RuntimeError("Image unavailable"),
        ]
        result = self.run_command("convert", source="esjzone", url="https://www.esjzone.cc/detail/1.html")
        self.assertIn("No chapters were fetched successfully", result.get("error", ""))
        self.assertNotIn("outputs", result)
        self.assertFalse(list(self.root.glob("*.epub")))

    def test_masiro_entire_bridge_skips_priced_chapters(self):
        def document(url, **kwargs):
            if "novelView" in url:
                return html.fromstring("""
                    <html><body><div class="box n-h"><div class="novel-title">星夜</div>
                    <div class="n-detail"><div class="author"><a>作者</a></div></div></div>
                    <ul class="episode-ul">
                    <a href="/admin/novelReading?cid=1"><li class="episode-box"><span>第一章</span></li></a>
                    <a href="/admin/novelReading?cid=2"><li class="episode-box"><span>第二章</span><small>2G</small></li></a>
                    </ul></body></html>""")
            return html.fromstring('<div><div class="box-body nvl-content"><p>初夏的阅读室</p></div></div>')

        args = {"url": "https://masiro.me/admin/novelView?novel_id=7", "source": "masiro"}
        with patch("src.sources.masiro.client.MasiroClient.get_document", side_effect=document) as fetch:
            info = self.run_command("catalog", **args)
            self.assertEqual(info.get("title"), "星夜", info)
            self.assertEqual(self.run_command("quote", **args)["total_cost"], 2)
            result = self.run_command("convert", **args)
            self.assertIn("outputs", result, result)
            self.assertFalse(validate_epub(str(self.root / result["outputs"][0])))
            self.assertFalse(any("cid=2" in call.args[0] for call in fetch.call_args_list))
            self.assertNotIn("Missing chapter", str(self.client.report.call_args_list))

    def test_lightnovel_entire_bridge_splits_actual_volumes(self):
        def catalog(operation, **kwargs):
            if operation == "get-book-volumes":
                return [{"volume_id": index, "title": f"第{index}卷", "chapter_count": 1} for index in (1, 2)]
            return [{"chapter_id": kwargs["volume_id"], "title": "起点"}]

        def data(operation, **kwargs):
            if operation == "get-book-detail":
                return {"title": "樱夜", "summary": "简介", "author_name": "作者", "is_completed": 1}
            return {"unlocked": 1, "body_snapshot": {"body_html": "<p>书页</p>"}}

        with patch("src.sources.lightnovel.LightNovelClient.catalog", side_effect=catalog), \
                patch("src.sources.lightnovel.LightNovelClient.read_api", side_effect=data):
            info = self.run_command("catalog")
            self.assertIn("volumes", info, info)
            self.assertEqual([item["id"] for item in info["volumes"]], ["1", "2"])
            result = self.run_command("convert", split=True, volumes=["1", "2"])
            self.assertIn("outputs", result, result)
            self.assertEqual(len(set(result["outputs"])), 2)
            for path in result["outputs"]:
                self.assertFalse(validate_epub(str(self.root / path)))

    @patch.object(mobile, "create_novel_source")
    def test_empty_catalog_does_not_offer_conversion(self, factory):
        source = factory.return_value
        source.inspect_catalog.return_value = ([], None)
        self.assertIn("error", self.run_command("catalog"))
        source.reader.fetch_book_info.return_value.chapters = []
        self.assertIn("error", self.run_command(
            "catalog", source="esjzone", url="https://www.esjzone.cc/detail/1.html"))

    def test_cover_hosts_are_not_authentication_destinations(self):
        url = "https://i.meee.com.tw/cover.jpg"
        hosts = mobile.HOSTS["esjzone"]
        request = transport.source_request(url, {}, hosts, "test=value")
        self.assertFalse(request.has_header("Cookie"))
        with self.assertRaises(ValueError):
            transport.source_request(url, {}, hosts, "test=value", document=True)

    @patch.object(mobile, "create_novel_source")
    def test_search_and_catalog(self, factory):
        source = factory.return_value
        source.search.return_value = [NovelSearchResult("esjzone", "试读", "作者", "https://www.esjzone.cc/detail/88.html")]
        response = self.run_command("search", source="esjzone", keyword="试读", page=2)
        source.search.assert_called_once_with("试读", page=2)
        self.assertEqual(response["results"][0]["title"], "试读")
        source.inspect_catalog.return_value = (
            [LightNovelVolume("8", "第一卷", 4, "", first_chapter_title="卷首", front_matter_detection="title")],
            [LightNovelResourcePost("资源", "第一卷", "https://www.lightnovel.fun/", "open",
                                    links=(("下载", "https://example.org/book.epub"),), chapter_id="10")],
        )
        catalog = self.run_command("catalog")
        self.assertEqual(catalog["volumes"][0]["detection"], "title")
        self.assertEqual(catalog["resources"][0]["links"][0][0], "下载")

    @patch.object(mobile, "create_novel_source")
    def test_split_volume_outputs_are_distinct(self, factory):
        source = factory.return_value
        source.source_id = "lightnovel"
        source.read_books.return_value = [self.book, self.book]
        result = self.run_command("convert", volumes=["80", "85"], split=True,
                                  overrides={"80": True}, start=1, end=5)
        self.assertEqual(len(set(result["outputs"])), 2)
        self.assertEqual(source.read_books.call_args.args[1].volume_ids, ("80", "85"))
        self.assertEqual(source.read_books.call_args.args[1].front_matter_overrides, {"80": True})
        for name in result["outputs"]:
            self.assertFalse(validate_epub(str(self.root / name)))

    @patch.object(mobile, "create_novel_source")
    def test_approval_rechecks_price_and_count(self, factory):
        source = factory.return_value
        source.source_id = "lightnovel"
        source.preview_purchase.return_value = LightNovelPurchasePlan(1, 4, 10, True)
        self.assertIn("error", self.run_command("unlock", resources=["88"]))
        self.assertEqual(self.run_command("quote", resources=["88"])["total_cost"], 4)
        self.assertFalse(factory.call_args.kwargs["auto_purchase"])
        for count, cost in ((1, 5), (2, 4), (1, 3), (0, 0)):
            result = self.run_command("unlock", "example=1", resources=["88"],
                                      approval={"total_cost": cost, "chapter_count": count})
            self.assertIn("error", result)
        source.unlock_resources.assert_not_called()
        source.unlock_resources.return_value = ([], [])
        result = self.run_command("unlock", "example=1", resources=["88"],
                                  approval={"total_cost": 4, "chapter_count": 1})
        self.assertEqual(result["resources"], [])
        self.assertTrue(factory.call_args.kwargs["auto_purchase"])
        self.assertEqual(factory.call_args.kwargs["max_purchase_cost"], 4)

    @patch.object(mobile, "create_novel_source")
    def test_cancel_and_invalid_inputs_do_not_start_download(self, factory):
        for args in ({"start": 8, "end": 2}, {"overrides": {"bogus": True}},
                     {"url": "https://example.org/book/1"}, {"url": "file:///book/1"}):
            self.assertIn("error", self.run_command("convert", **args))
        self.client.stopped.return_value = True
        self.assertTrue(self.run_command("convert")["cancelled"])
        factory.assert_not_called()

    @patch.object(mobile, "create_novel_source")
    def test_no_sensitive_data_in_ui(self, factory):
        factory.side_effect = ValueError("Cookie: fake=value")
        self.assertNotIn("fake", self.run_command("catalog", "fake=value")["error"])
        callback = mobile.Progress(self.client)
        callback("Cookie: abc")
        callback("https://example.com/?param=private")
        self.assertNotIn("private", str(self.client.report.call_args_list))
        self.assertNotIn("abc", str(self.client.report.call_args_list))
