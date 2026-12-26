import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree, html
from PIL import Image

from src import backend_cli
from src.novel_source import NovelBook, NovelChapter
from src.sources.lightnovel import LightNovelSource


class BackendEvents(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.book = NovelBook("Offline", "Author", "", chapters=[NovelChapter("One", "<p>Text</p>")])

    def run_cli(self, *args):
        stream = io.StringIO()
        code = 0
        with patch.object(sys, "argv", ["backend", *args, "--output-dir", str(self.root)]), redirect_stdout(stream):
            try:
                backend_cli.main()
            except SystemExit as error:
                code = error.code
        events = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertTrue(all(item["event"] in {"done", "log", "progress", "error", "volumes", "novel_title"} for item in events))
        return code, events[-1]

    def assert_epub_title(self, path, title):
        self.assertEqual(Path(path).name, title + ".epub")
        with ZipFile(path) as epub:
            self.assertIsNone(epub.testzip())
            opf = etree.fromstring(epub.read("OEBPS/content.opf"))
            ncx = etree.fromstring(epub.read("OEBPS/toc.ncx"))
            self.assertEqual(opf.findtext(".//{*}title"), title)
            self.assertEqual(ncx.findtext(".//{*}docTitle/{*}text"), title)

    def test_title_preview_and_override(self):
        sources = [
            ("esjzone", "https://www.esjzone.cc/detail/1.html", "EsjzoneClient",
             '<h2>【完结】 暗杀学科的天才教授</h2><div id="chapterList"><a href="/forum/1/1.html">开篇</a></div>',
             '<div class="forum-content"><p>内容</p></div>', "暗杀学科的天才教授"),
            ("esjzone", "https://www.esjzone.cc/detail/2.html", "EsjzoneClient",
             '<h2>全站推荐</h2><div class="book-detail"><h2>【完结】 <span>山谷</span>的夜晚</h2></div>'
             '<div id="chapterList"><a href="/forum/1/1.html">开篇</a></div>',
             '<div class="forum-content"><p>内容</p></div>', "山谷的夜晚"),
            ("masiro", "https://masiro.me/admin/novelView?novel_id=1", "MasiroClient",
             '<div class="n-h"><div class="novel-title">【本篇完结】 学院受害者</div></div>'
             '<ul class="episode-ul"><a href="/admin/novelReading?cid=1"><li class="episode-box"><span>开篇</span></li></a></ul>',
             '<div class="box-body nvl-content"><p>内容</p></div>', "学院受害者"),
        ]
        for source, url, client, detail, chapter, title in sources:
            args = ("--novel-source", source, "--novel-url", url)
            def document(link, **kwargs):
                return html.fromstring(f"<html><body>{detail if link == url else chapter}</body></html>")

            with self.subTest(source=source), patch(f"src.sources.{source}.client.{client}.get_document", side_effect=document) as fetch:
                code, info = self.run_cli(*args, "--novel-preview-title")
                self.assertEqual((code, info.get("title")), (0, title), info)
                self.assertEqual(fetch.call_count, 1)
                self.assertFalse(list(self.root.glob(title + "*.epub")))
                code, result = self.run_cli(*args)
                self.assertEqual(code, 0, result)
                self.assert_epub_title(result["output"], title)
                custom = f"【完结】{source} & {title}"
                code, info = self.run_cli(*args, "--novel-preview-title", f"--novel-title={custom}")
                self.assertEqual((code, info["title"]), (0, custom))
                code, result = self.run_cli(*args, f"--novel-title={custom}")
                self.assertEqual(code, 0, result)
                self.assert_epub_title(result["output"], custom)

    @patch("src.sources.lightnovel.LightNovelClient.read_api")
    @patch("src.sources.lightnovel.LightNovelClient.catalog")
    def test_catalog_names_match_split_merged_and_overridden_epubs(self, catalog, api):
        args = ("--novel-source", "lightnovel", "--novel-url", "https://www.lightnovel.fun/cn/book/950")
        volumes = ["１巻（2024-03-25 完本）", "【悲報】异名 1[台/繁]", "第4卷【2025-10-06 长假内一定更完】", "番外"]

        def entries(operation, **kwargs):
            if operation == "get-book-volumes":
                return [{"volume_id": index, "title": title, "chapter_count": 1} for index, title in enumerate(volumes, 7)]
            return [{"chapter_id": kwargs["volume_id"], "title": "开篇 " + kwargs["volume_id"]}]

        def data(operation, **kwargs):
            if operation == "get-book-detail":
                return {"title": "【本篇完结】 书名", "author_name": "作者"}
            if operation == "get-volume-chapters":
                return {"list": entries(operation, **kwargs)}
            return {"unlocked": 1, "body_snapshot": {"body_html": "<p>正文</p>"}}

        api.side_effect = data
        catalog.side_effect = entries
        code, info = self.run_cli(*args, "--novel-list-volumes")
        self.assertEqual((code, info["title"]), (0, "书名"))
        self.assertEqual([item["title"] for item in info["volumes"]], volumes)
        self.assertEqual([item["export_label"] for item in info["volumes"]], ["01", "01", "04", "番外"])
        self.assertFalse(info["volumes"][-1]["number_detected"])
        code, reply = self.run_cli(*args, "--novel-split-volumes")
        self.assertEqual((code, len(reply["outputs"])), (0, 4), reply)
        for path, label in zip(reply["outputs"], ["01", "01 (2)", "04", "番外"]):
            self.assert_epub_title(path, "书名 " + label)
        code, reply = self.run_cli(*args, "--novel-volume", "8", "--novel-title=别名")
        self.assert_epub_title(reply["output"], "别名 01")
        custom = (*args, "--novel-volume", "10", "--novel-volume", "8", "--novel-title=手动书名",
                  "--novel-volume-title=8=01 台版", "--novel-volume-title=10=05")
        code, reply = self.run_cli(*custom, "--novel-split-volumes")
        self.assert_epub_title(reply["outputs"][0], "手动书名 01 台版")
        self.assert_epub_title(reply["outputs"][1], "手动书名 05")
        code, reply = self.run_cli(*custom)
        self.assert_epub_title(reply["output"], "手动书名")
        with ZipFile(reply["output"]) as epub:
            nav = etree.fromstring(epub.read("OEBPS/nav.xhtml"))
            self.assertEqual(nav.xpath("//*[local-name()='li']/*[local-name()='a']/text()"),
                             ["书籍信息", "01 台版", "开篇 8", "05", "开篇 10"])
        code, reply = self.run_cli(*args, "--novel-volume", "7", "--novel-volume-title=10=02")
        self.assertEqual(code, 1)
        self.assertIn("未选择", reply["message"])
        code, reply = self.run_cli(*args, "--novel-volume", "7", "--novel-volume-title=7=")
        self.assert_epub_title(reply["output"], "书名")

    @patch("src.sources.lightnovel.LightNovelClient.read_api")
    @patch("src.sources.lightnovel.LightNovelClient.catalog")
    def test_structured_volume_names_survive_preview_split_nav_and_ncx(self, catalog, api):
        args = ("--novel-source", "lightnovel", "--novel-url", "https://www.lightnovel.fun/cn/book/1")
        names = ["第2卷 上", "第2卷 下", "外传 第2卷", "第4～第6卷 合集", "全12卷"]
        labels = ["02 上", "02 下", "外传 02", "04–06 合集", "全12卷"]

        def entries(operation, **kwargs):
            if operation == "get-book-volumes":
                return [{"volume_id": idx, "title": name, "chapter_count": 1} for idx, name in enumerate(names, 1)]
            return [{"chapter_id": kwargs["volume_id"], "title": "序章"}]

        catalog.side_effect = entries
        api.side_effect = lambda operation, **kwargs: (
            {"title": "山谷 | 完结"} if operation == "get-book-detail"
            else {"unlocked": 1, "body_snapshot": {"body_html": "<p>正文</p>"}}
        )
        code, info = self.run_cli(*args, "--novel-list-volumes")
        self.assertEqual((code, info["original_title"], info["title"]), (0, "山谷 | 完结", "山谷"))
        self.assertEqual([i["title"] for i in info["volumes"]], names)
        self.assertEqual([i["export_label"] for i in info["volumes"]], labels)
        self.assertEqual([i["number_detected"] for i in info["volumes"]], [True] * 4 + [False])
        code, split = self.run_cli(*args, "--novel-split-volumes")
        self.assertEqual(code, 0, split)
        for path, label in zip(split["outputs"], labels, strict=True):
            self.assert_epub_title(path, "山谷 " + label)
        code, merged = self.run_cli(*args)
        self.assertEqual(code, 0, merged)
        self.assert_epub_title(merged["output"], "山谷")
        with ZipFile(merged["output"]) as epub:
            nav = etree.fromstring(epub.read("OEBPS/nav.xhtml"))
            ncx = etree.fromstring(epub.read("OEBPS/toc.ncx"))
            self.assertEqual(nav.xpath("//*[local-name()='li'][*[local-name()='ol']]/*[local-name()='a']/text()"), labels)
            self.assertEqual(ncx.xpath("//*[local-name()='navPoint'][*[local-name()='navPoint']]"
                                       "/*[local-name()='navLabel']/*[local-name()='text']/text()"), labels)

    def test_legacy_sources_and_repair(self):
        for source in ("esjzone", "masiro"):
            with patch.object(backend_cli, "create_novel_source") as factory:
                factory.return_value.read.return_value = self.book
                code, reply = self.run_cli("--" + source + "-url", "offline")
                self.assertEqual((code, reply["event"], reply["status"]), (0, "done", "success"))
                self.assertEqual(reply["outputs"], [reply["output"]])
        code, reply = self.run_cli("--input", reply["output"], "--output", str(self.root / "copy.epub"))
        self.assertEqual((code, reply["event"]), (0, "done"))

    @patch("ssl.SSLContext.wrap_socket")
    @patch("src.sources.transport.socket.socket")
    @patch("src.sources.transport.socket.getaddrinfo")
    def test_fake_ip_includes_redirected_external_images_only_when_enabled(self, lookup, sock, wrap):
        args = ("--novel-source", "esjzone", "--novel-url", "https://www.esjzone.cc/detail/7.html",
                "--novel-cookie", "session=example")
        addresses = {"www.esjzone.cc": "198.18.0.42", "p.sda1.dev": "198.18.0.43", "cdn.example": "172.22.0.7"}
        lookup.side_effect = lambda host, port, *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (addresses[host], port))
        ]
        code, reply = self.run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("兼容 Fake IP", reply["message"])
        sock.assert_not_called()

        def response(body):
            return io.BytesIO(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + body)

        png = io.BytesIO()
        Image.new("RGB", (12, 16), "blue").save(png, "PNG")
        wrap.return_value.makefile.side_effect = [
            response(b'<div id="chapterList"><a href="/forum/7/1.html">First</a></div>'),
            response('<div class="forum-content"><p>First chapter</p><img src="https://p.sda1.dev/22/插图 1.png"></div>'.encode()),
            io.BytesIO(b"HTTP/1.1 302 Found\r\nLocation: https://cdn.example/image.png\r\nContent-Length: 0\r\n\r\n"),
            response(png.getvalue()),
        ]
        code, reply = self.run_cli(*args, "--allow-fake-ip")
        self.assertEqual((code, reply["status"]), (0, "success"), reply)
        with ZipFile(reply["output"]) as epub:
            self.assertIn(png.getvalue(), [epub.read(path) for path in epub.namelist() if path.endswith(".png")])
        hosts = ["www.esjzone.cc", "www.esjzone.cc", "p.sda1.dev", "cdn.example"]
        self.assertEqual([call.args[0] for call in sock.return_value.connect.call_args_list],
                         [(addresses[host], 443) for host in hosts])
        self.assertEqual([call.kwargs["server_hostname"] for call in wrap.call_args_list], hosts)
        requests = [call.args[0] for call in wrap.return_value.sendall.call_args_list]
        self.assertEqual([b"session=example" in request for request in requests], [True, True, False, False])

        code, reply = self.run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("兼容 Fake IP", reply["message"])
        self.assertEqual(sock.return_value.connect.call_count, 4)

    def test_multivolume_incomplete_and_failure(self):
        args = ("--novel-source", "lightnovel", "--novel-url", "offline", "--novel-split-volumes")
        with patch.object(LightNovelSource, "iter_books", return_value=iter((self.book, self.book))):
            code, reply = self.run_cli(*args)
        self.assertEqual((code, len(reply["outputs"])), (0, 2))

        def interrupted(*args, **kwargs):
            yield self.book
            raise RuntimeError("missing volume")

        with patch.object(LightNovelSource, "iter_books", interrupted):
            code, reply = self.run_cli(*args)
            self.assertEqual((code, reply["event"], reply["status"]), (3, "done", "partial"))
            self.assertEqual(reply["errors"], ["missing volume"])
            self.assertTrue(Path(reply["output"]).is_file())
        with patch.object(LightNovelSource, "iter_books", side_effect=RuntimeError("offline")):
            code, reply = self.run_cli(*args)
            self.assertEqual((code, reply["event"], reply["status"]), (1, "error", "failed"))
            self.assertEqual(reply["outputs"], [])

    def test_cooperative_cancellation(self):
        with patch.dict(os.environ, {"KINDLE_EPUB_FIXER_CANCEL_FILE": str(self.root)}):
            code, reply = self.run_cli("--esjzone-url", "offline")
        self.assertEqual((code, reply["event"], reply["status"]), (130, "error", "cancelled"))
        self.assertFalse(list(self.root.iterdir()))

    def test_cancel_between_quote_and_resource_confirmation(self):
        signal = self.root / "stop"
        with patch.dict(os.environ, {"KINDLE_EPUB_FIXER_CANCEL_FILE": str(signal)}), \
                patch.object(backend_cli.source_service, "confirm", side_effect=lambda *args: signal.touch()), \
                patch.object(LightNovelSource, "unlock_resources", side_effect=AssertionError("cancelled")) as unlock:
            code, reply = self.run_cli("--novel-source", "lightnovel", "--novel-url", "offline",
                                       "--novel-auto-purchase", "--novel-approved-chapters", "1",
                                       "--novel-max-purchase-cost", "1", "--lightnovel-resource", "1",
                                       "--lightnovel-unlock-resources")
        unlock.assert_not_called()
        self.assertEqual((code, reply["status"]), (130, "cancelled"))

    def test_cancel_signal_reaches_reader_before_any_network(self):
        signal = self.root / "stop"

        def create(*args, **kwargs):
            signal.touch()
            return original(*args, **kwargs)

        original = backend_cli.create_novel_source
        with patch.dict(os.environ, {"KINDLE_EPUB_FIXER_CANCEL_FILE": str(signal)}), \
                patch.object(backend_cli, "create_novel_source", side_effect=create), \
                patch("src.sources.transport.source_opener") as opener:
            opener.return_value.open.side_effect = AssertionError("cancelled")
            code, reply = self.run_cli("--novel-source", "esjzone", "--novel-search", "demo")
        opener.return_value.open.assert_not_called()
        self.assertEqual((code, reply["status"]), (130, "cancelled"))
