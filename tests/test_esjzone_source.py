from __future__ import annotations

import io
import posixpath
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import lxml.etree as etree
import lxml.html as lxml_html
from PIL import Image

from src.novel_build import NovelBuildOptions, build_novel_epub
from src.novel_source import NovelAsset
from src.source_registry import available_novel_sources, create_novel_source
from src.sources.esjzone import EsjzoneBuildOptions, EsjzoneClient, EsjzoneSource
from src.sources.esjzone.chapter_processor import EsjzoneChapterProcessor
from src.sources.esjzone.parser import extract_chapter_html, parse_book_info, parse_search_results


def _resolve_url(value: str) -> str:
    if value.startswith("/"):
        return "https://www.esjzone.cc" + value
    return value


class DummyClient:
    def absolute_url(self, url: str) -> str:
        return _resolve_url(url)

    def get_bytes(self, url: str, *, referer: str = "") -> bytes:
        raise AssertionError(f"Unexpected network request: {url}")


class EsjzoneParserTests(unittest.TestCase):
    def test_parse_book_info_extracts_metadata_and_chapters(self) -> None:
        doc = lxml_html.fromstring(
            """
            <html><body>
              <div class="book-detail"><h2>\u6d4b\u8bd5\u4e66</h2></div>
              <ul class="book-detail">
                <li>\u4f5c\u8005\uff1a\u6d4b\u8bd5\u4f5c\u8005</li>
                <li>\u7c7b\u578b\uff1a\u5947\u5e7b</li>
              </ul>
              <div class="col-md-3"><img src="/cover.jpg" /></div>
              <section class="m-t-20"><a class="tag">\u6807\u7b7eA</a></section>
              <div class="description"><p>\u7b80\u4ecb</p></div>
              <div id="chapterList">
                <p>\u5377\u6807\u9898</p>
                <a href="/forum/1/1.html" data-title="\u7b2c\u4e00\u7ae0">x</a>
              </div>
            </body></html>
            """
        )

        info = parse_book_info(doc, "https://www.esjzone.cc/detail/1.html", _resolve_url)

        self.assertEqual(info.title, "\u6d4b\u8bd5\u4e66")
        self.assertEqual(info.author, "\u6d4b\u8bd5\u4f5c\u8005")
        self.assertEqual(info.kind, "\u5947\u5e7b")
        self.assertEqual(info.description, "\u7b80\u4ecb")
        self.assertEqual(info.tags, ("\u6807\u7b7eA",))
        self.assertEqual(info.cover_url, "https://www.esjzone.cc/cover.jpg")
        self.assertEqual(info.latest_chapter, "\u7b2c\u4e00\u7ae0")
        self.assertEqual(len(info.chapters), 1)
        self.assertEqual(info.chapters[0].url, "https://www.esjzone.cc/forum/1/1.html")

    def test_parse_search_results_deduplicates_books(self) -> None:
        doc = lxml_html.fromstring(
            """
            <html><body>
              <div class="product-item">
                <a href="/detail/1.html">\u6d4b\u8bd5\u4e66</a>
                <div class="product-title"><a href="/detail/1.html">\u6d4b\u8bd5\u4e66</a></div>
                <div class="card-author"><a>\u6d4b\u8bd5\u4f5c\u8005</a></div>
                <img data-src="/cover.jpg" />
              </div>
              <div class="product-item">
                <a href="/detail/1.html">\u91cd\u590d</a>
              </div>
            </body></html>
            """
        )

        results = parse_search_results(doc, _resolve_url)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "\u6d4b\u8bd5\u4e66")
        self.assertEqual(results[0].author, "\u6d4b\u8bd5\u4f5c\u8005")
        self.assertEqual(results[0].cover_url, "https://www.esjzone.cc/cover.jpg")

    def test_extract_chapter_html_uses_forum_content(self) -> None:
        doc = lxml_html.fromstring(
            '<html><body><div class="forum-content mt-3"><p>\u6b63\u6587</p></div></body></html>'
        )

        self.assertIn("\u6b63\u6587", extract_chapter_html(doc))

    def test_extract_chapter_html_excludes_surrounding_page(self) -> None:
        for container in (
            '<div class="forum-content"><p>正文</p></div>',
            '<article class="forum-content"><p>正文</p></article>',
            '<div class="forum-content">旁栏</div><div class="mt-3 forum-content extra"><p>正文</p></div>',
            '<div class="d_post_content j_d_post_content"><p>正文</p></div>',
        ):
            with self.subTest(container=container):
                doc = lxml_html.fromstring(f"<main><p>导航</p>{container}</main>")
                self.assertEqual(extract_chapter_html(doc), "<p>正文</p>")

    def test_extract_chapter_html_rejects_missing_or_empty_content(self) -> None:
        for page in (
            '<div class="forum-content-preview mt-3">预览</div>',
            '<main><article>请先登录</article></main>',
            '<div class="forum-content mt-3"><p>&nbsp;<br></p></div>',
            '<div class="forum-content"><script>load()</script><form>登录</form></div>',
            '<div class="forum-content"><img src="" alt="插图"></div>',
        ):
            with self.subTest(page=page), self.assertRaisesRegex(RuntimeError, "ESJZone chapter content"):
                extract_chapter_html(lxml_html.fromstring(page))


class EsjzoneEpubTests(unittest.TestCase):
    def test_retries_missing_chapters_and_keeps_local_illustration_in_order(self) -> None:
        image = io.BytesIO()
        Image.new("RGB", (12, 16), "blue").save(image, "PNG")
        detail = """
            <div id="chapterList">
              <a href="/forum/1/1.html">开篇</a>
              <a href="/forum/1/2.html">缺章</a>
              <a href="/forum/1/3.html">失效插图</a>
              <a href="/forum/1/4.html">插图</a>
            </div>"""
        opening_pages = iter(("<div>加载中</div>", '<div class="forum-content mt-3"><p>重试成功</p></div>'))
        pages = {
            "/detail/1.html": detail,
            "/forum/1/2.html": "<div>没有正文</div>",
            "/forum/1/3.html": '<div class="forum-content"><p><img src="/missing.png"></p></div>',
            "/forum/1/4.html": '<div class="forum-content"><p><img data-src="/art.png"></p></div>',
        }

        def get_bytes(url: str, **kwargs) -> bytes:
            path = url.removeprefix("https://www.esjzone.cc")
            if path == "/art.png":
                return image.getvalue()
            if path == "/missing.png":
                raise RuntimeError("Image unavailable")
            return (next(opening_pages) if path == "/forum/1/1.html" else pages[path]).encode()

        logs = []
        client = EsjzoneClient()
        source = EsjzoneSource(client, logs.append)
        with tempfile.TemporaryDirectory() as folder, patch.object(client, "get_bytes", side_effect=get_bytes) as fetch:
            options = NovelBuildOptions(book_url=_resolve_url("/detail/1.html"), output_dir=folder, chapter_retries=1)
            output = build_novel_epub(source, options, logs.append)
            with ZipFile(output) as epub:
                chapters = sorted(name for name in epub.namelist() if name.startswith("OEBPS/Text/chapter-"))
                bodies = [etree.fromstring(epub.read(name)).find("{*}body") for name in chapters]
                self.assertEqual([body.findtext("{*}h1") for body in bodies], ["开篇", "插图"])
                self.assertEqual(bodies[0].findtext("{*}p"), "重试成功")
                src = bodies[1].find(".//{*}img").get("src")
                target = posixpath.normpath(posixpath.join(posixpath.dirname(chapters[1]), src))
                self.assertTrue(target.startswith("OEBPS/Images/"), target)
                self.assertEqual(epub.read(target), image.getvalue())

        requests = [call.args[0] for call in fetch.call_args_list]
        self.assertEqual(requests.count(_resolve_url("/forum/1/1.html")), 2)
        self.assertEqual(requests.count(_resolve_url("/forum/1/2.html")), 2)
        self.assertTrue(any("Chapter skipped after retries: 缺章" in message for message in logs), logs)
        self.assertTrue(any("skipped" in message and "失效插图" in message for message in logs), logs)
        self.assertIn("[Validation Error] Missing chapter: 缺章", logs)
        self.assertIn("[Validation Error] Missing chapter: 失效插图", logs)


class EsjzoneChapterProcessorTests(unittest.TestCase):
    def test_cleanup_keeps_text_after_removed_elements(self) -> None:
        client = EsjzoneClient()
        processor = EsjzoneChapterProcessor(client, lambda message: None)
        for prefix in ('<img src="/lost.png">', '<img src="">', "<script>load()</script>", "<p><br></p>"):
            with self.subTest(prefix=prefix), patch.object(client, "get_bytes", side_effect=RuntimeError("offline")):
                doc = lxml_html.fromstring(f'<div class="forum-content">{prefix}初夏的阅读室</div>')
                content, _ = processor.prepare(extract_chapter_html(doc), doc, _resolve_url("/forum/1/1.html"), 1, [])
                self.assertEqual(content, "初夏的阅读室")

    def test_prepare_embeds_data_uri_images_as_assets(self) -> None:
        doc = lxml_html.fromstring(
            '<html><body><div class="forum-content mt-3"><p>\u6b63\u6587</p></div></body></html>'
        )
        raw_html = '<p>\u6b63\u6587<img src="data:image/png;base64,iVBORw0KGgo=" /></p>'
        assets: list[NovelAsset] = []
        processor = EsjzoneChapterProcessor(DummyClient(), lambda message: None)  # type: ignore[arg-type]

        content_html, head_css = processor.prepare(
            raw_html,
            doc,
            "https://www.esjzone.cc/forum/1/1.html",
            1,
            assets,
        )

        self.assertEqual(head_css, ())
        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0].id, "chapter-0001-001")
        self.assertEqual(assets[0].media_type, "image/png")
        self.assertIn("asset:chapter-0001-001", content_html)


class EsjzoneRegistryTests(unittest.TestCase):
    def test_legacy_models_and_registry_remain_available(self) -> None:
        self.assertEqual(available_novel_sources(), ("esjzone", "masiro", "lightnovel"))
        self.assertIsInstance(create_novel_source("esjzone"), EsjzoneSource)
        self.assertEqual(EsjzoneBuildOptions(book_url="u").book_url, "u")


if __name__ == "__main__":
    unittest.main()
