from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from lxml import etree
from PIL import Image

from src import source_service
from src.novel_build import NovelBuildOptions, build_novel_epubs
from src.sources.lightnovel import BASE_URL, LightNovelClient, LightNovelSource, _ChapterRef


class LightNovelTests(unittest.TestCase):
    def test_purchase_respects_budget_and_verifies_unlock(self):
        client = Mock(spec=LightNovelClient)
        client.session.return_value = {"logged_in": 1, "user": {"coin": 20}}
        source = LightNovelSource(client, lambda message: None, auto_purchase=True, max_purchase_cost=5)
        chapter = _ChapterRef("10", "1", "Paid chapter", f"{BASE_URL}/cn/reader/1/10")
        locked = {"locked": 1, "unlocked": 0, "access_type": "coin", "coin_price": 6}
        client.read_api.return_value = locked
        with self.assertRaisesRegex(RuntimeError, "价格已变化"):
            source._purchase("1", [chapter])
        client.unlock_chapter.assert_not_called()

        locked["coin_price"] = 5
        client.read_api.side_effect = [locked, locked, {"locked": 0, "unlocked": 1}]
        source._purchase("1", [chapter, chapter])
        client.unlock_chapter.assert_called_once_with(chapter)

    def test_purchase_does_not_repeat_unconfirmed_request(self):
        client = Mock(spec=LightNovelClient)
        client.session.return_value = {"logged_in": 1, "user": {"coin": 20}}
        source = LightNovelSource(client, lambda message: None, auto_purchase=True, max_purchase_cost=5)
        chapter = _ChapterRef("10", "1", "Paid chapter", f"{BASE_URL}/cn/reader/1/10")
        client.read_api.return_value = {"locked": 1, "access_type": "coin", "coin_price": 5}
        client.unlock_chapter.side_effect = TimeoutError("timeout")
        with self.assertRaisesRegex(RuntimeError, "解锁请求未确认"):
            source._purchase("1", [chapter])
        client.unlock_chapter.assert_called_once_with(chapter)

    def test_authentication_stays_on_site_requests(self):
        client = LightNovelClient(cookie="lk_security_key=example%2Bkey; lk_uid=123")
        client._opener = Mock()
        client._opener.open.side_effect = [
            io.BytesIO(b'{"code": 0, "data": {}}'),
            io.BytesIO(b"image"),
        ]
        client.read_api("get-book-volumes", referer=f"{BASE_URL}/cn/book/1", book_id="1")
        client.request("https://images.example.org/illustration.jpg")

        request = client._opener.open.call_args_list[0].args[0]
        self.assertEqual(json.loads(request.data)["security_key"], "example+key")
        self.assertEqual(request.get_header("Cookie"), "lk_security_key=example%2Bkey; lk_uid=123")
        self.assertNotIn("Cookie", request.headers)
        image_request = client._opener.open.call_args_list[1].args[0]
        self.assertIsNone(image_request.get_header("Cookie"))
        self.assertIsNone(image_request.data)

    def test_session_verification_requires_site_confirmation(self):
        client = LightNovelClient(cookie="lk_security_key=example%2Bkey")
        client._opener = Mock()
        client._opener.open.side_effect = [
            io.BytesIO(b'{"code": 0, "data": {"logged_in": 1}}'),
            io.BytesIO(b'{"code": 0, "data": {"logged_in": 0}}'),
        ]
        self.assertTrue(client.verify_session())
        request = client._opener.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/api/bff/auth-session-v1"))
        self.assertEqual(json.loads(request.data), {"security_key": "example+key"})
        with self.assertRaisesRegex(RuntimeError, "登录已失效"):
            client.check_configured_session()

    def test_resource_posts_report_access_and_links_without_converting_preview(self):
        client = Mock(spec=LightNovelClient)
        client.security_key = "existing-session"

        def catalog(operation, **kwargs):
            if operation == "get-book-volumes":
                return [
                    {"volume_id": number, "title": f"Volume {number}", "chapter_count": 1}
                    for number in (1, 2)
                ]
            return [{"chapter_id": kwargs["volume_id"], "title": "Download", "locked": 1}]

        def read_api(operation, **kwargs):
            if operation == "get-book-detail":
                return {"title": "Book", "work_type": {"code": "epub"}}
            if kwargs["chapter_id"] == "1":
                return {
                    "locked": 1, "access_type": "coin", "coin_price": 15,
                    "body_snapshot": {"body_html": "<a href='https://example.org/preview'>Preview</a>"},
                }
            return {
                "locked": 0, "unlocked": 1,
                "body_snapshot": {"body_html": "<a href='https://example.org/book'>Download</a>"},
            }

        client.catalog.side_effect = catalog
        client.read_api.side_effect = read_api
        source = LightNovelSource(client, lambda message: None)
        url = f"{BASE_URL}/cn/book/1"
        volumes, posts = source.inspect_catalog(url)
        self.assertEqual(len(volumes), 2)
        self.assertEqual(posts[0].access, "coin")
        self.assertEqual(posts[0].coin_price, 15)
        self.assertEqual(posts[0].links, ())
        self.assertEqual(posts[1].links, (("Download", "https://example.org/book"),))
        with self.assertRaisesRegex(RuntimeError, "EPUB 资源帖"):
            source.read_books(url, Mock(), split=False)

    def test_volume_selection_preserves_order_in_both_toc_formats(self):
        client = Mock(spec=LightNovelClient)
        def catalog(operation, **kwargs):
            if operation == "get-book-volumes":
                return [
                    {"volume_id": number, "title": f"Volume {number}", "chapter_count": 1}
                    for number in (1, 2, 3)
                ]
            return [{"chapter_id": kwargs["volume_id"], "title": f"Chapter {kwargs['volume_id']}"}]

        client.catalog.side_effect = catalog

        def read_api(operation, **kwargs):
            if operation == "get-book-detail":
                return {"title": "Example", "summary": "Summary", "author_name": "Writer", "is_completed": 1}
            return {"unlocked": 1, "body_snapshot": {"body_html": "<p>Body</p>"}}

        client.read_api.side_effect = read_api
        source = LightNovelSource(client, lambda message: None)
        book_url = f"{BASE_URL}/cn/book/1"

        with tempfile.TemporaryDirectory() as directory:
            merged, = build_novel_epubs(
                source, NovelBuildOptions(book_url, output_dir=directory, volume_ids=("3", "1")), source.log,
            )
            with ZipFile(merged) as epub:
                nav = etree.fromstring(epub.read("OEBPS/nav.xhtml"))
                ncx = etree.fromstring(epub.read("OEBPS/toc.ncx"))
            self.assertEqual(nav.xpath("//*[local-name()='li'][*[local-name()='ol']]/*[local-name()='a']/text()"), [
                "01", "03",
            ])
            self.assertEqual(ncx.xpath("//*[local-name()='navPoint']/*[local-name()='navPoint']"
                                       "/*[local-name()='navLabel']/*[local-name()='text']/text()"), [
                "Chapter 1", "Chapter 3",
            ])

            separate = build_novel_epubs(
                source, NovelBuildOptions(book_url, output_dir=directory, volume_ids=("3", "1"), split_volumes=True),
                source.log,
            )
            self.assertEqual([Path(path).stem for path in separate], ["Example 01", "Example 03"])

    def test_volume_front_matter_overrides_metadata_and_reuses_cover(self):
        client = Mock(spec=LightNovelClient)
        titles = ("錄入信息+下載", "出版资料", "封面上的少女", "序章")
        pages = (
            "<p>翻譯：Tester</p><img src='/ill.png'><img src='/cover.png' alt='封面'>"
            "<p>【簡介】<br>第一卷的<strong>简介</strong>。<br>第二段。</p><h2>CONTENTS</h2><p>第一章</p>",
            "<p>译者：Tester</p>",
            "<p>正文</p><img src='/scene.png'>",
            "<p>简介：卷四介绍</p><img src='/scene.png'>",
        )

        def catalog(operation, **kwargs):
            if operation == "get-book-volumes":
                return [
                    {"volume_id": index, "title": f"Volume {index}", "chapter_count": 1}
                    for index in range(1, len(titles) + 1)
                ]
            volume = int(kwargs["volume_id"])
            return [{"chapter_id": volume, "title": titles[volume - 1]}]

        def read_api(operation, **kwargs):
            if operation == "get-book-detail":
                return {"title": "Example", "summary": "Fallback summary", "cover_url": "/series.png"}
            if operation == "get-volume-chapters":
                return {"list": catalog(operation, **kwargs)}
            return {"unlocked": 1, "body_snapshot": {"body_html": pages[int(kwargs["chapter_id"]) - 1]}}

        with io.BytesIO() as data:
            Image.new("RGB", (16, 24)).save(data, format="PNG")
            client.request.return_value = data.getvalue()
        client.catalog.side_effect = catalog
        client.read_api.side_effect = read_api
        source = LightNovelSource(client, lambda message: None)
        url = f"{BASE_URL}/cn/book/1"
        volumes, _ = source.inspect_catalog(url)
        self.assertEqual([volume.first_chapter_title for volume in volumes], list(titles))
        self.assertEqual([volume.front_matter_detection for volume in volumes], ["title", "title", "none", "summary"])
        rows = source_service.catalog(source, url)["volumes"]
        self.assertEqual([row["front_matter_recognition"]["confidence"] for row in rows],
                         ["high", "high", "medium", "medium"])
        self.assertIn("不替换站点封面", rows[-1]["front_matter_recognition"]["basis"])

        with tempfile.TemporaryDirectory() as directory:
            first, second, third, fourth = build_novel_epubs(
                source, NovelBuildOptions(url, output_dir=directory, split_volumes=True), source.log,
            )
            for filename, desc, cover in (
                (first, "第一卷的简介。\n第二段。", "Images/chapter-0001-002.png"),
                (second, "Fallback summary", "Images/cover.png"),
                (third, "Fallback summary", "Images/cover.png"),
                (fourth, "卷四介绍", "Images/cover.png"),
            ):
                with ZipFile(filename) as epub:
                    opf = etree.fromstring(epub.read("OEBPS/content.opf"))
                    self.assertEqual(opf.xpath("string(//*[local-name()='description'])"), desc)
                    href = opf.xpath("string(//*[@properties='cover-image']/@href)")
                    self.assertEqual(href, cover)
                    self.assertEqual(epub.namelist().count(f"OEBPS/{href}"), 1)
                    self.assertNotIn(f"OEBPS/{href[:-4]}-2.png", epub.namelist())
                    intro = etree.fromstring(epub.read("OEBPS/Text/intro.xhtml"))
                    self.assertIn(desc.splitlines()[0], "".join(intro.itertext()))

            disabled, enabled = build_novel_epubs(
                source,
                NovelBuildOptions(
                    url, output_dir=directory, split_volumes=True, volume_ids=("1", "3"),
                    front_matter_overrides={"1": False, "3": True},
                ),
                source.log,
            )
            for filename, cover in (
                (disabled, "Images/cover.png"), (enabled, "Images/chapter-0001-001.png"),
            ):
                with ZipFile(filename) as epub:
                    opf = etree.fromstring(epub.read("OEBPS/content.opf"))
                    self.assertEqual(opf.xpath("string(//*[local-name()='description'])"), "Fallback summary")
                    self.assertEqual(opf.xpath("string(//*[@properties='cover-image']/@href)"), cover)


if __name__ == "__main__":
    unittest.main()
