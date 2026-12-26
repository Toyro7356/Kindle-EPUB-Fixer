
import base64
from io import BytesIO
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from web.preview import describe, metadata, read_page


class BrowserPreviewTests(unittest.TestCase):
    def setUp(self):
        image = BytesIO()
        Image.new("RGB", (240, 320), "red").save(image, "PNG")
        self.files = {
            "META-INF/container.xml": '<container><rootfile full-path="OPS/book.opf"/></container>',
            "OPS/book.opf": """<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="urn:dc">
                <metadata><dc:title>阅读室</dc:title><dc:creator>读者</dc:creator></metadata>
                <manifest>
                  <item id="one" href="text/one.xhtml"/>
                  <item id="two" href="text/second%20part.xhtml"/>
                  <item id="nav" href="nav.xhtml" properties="nav"/>
                  <item id="art" href="art.png" properties="cover-image"/>
                </manifest>
                <spine><itemref idref="two"/><itemref idref="one"/></spine>
                </package>""",
            "OPS/nav.xhtml": """<html><body><nav>
                <a href="text/one.xhtml">尾声</a>
                <a href="text/second%20part.xhtml#begin">第一章</a>
                </nav></body></html>""",
            "OPS/text/second part.xhtml": """<html xmlns="http://www.w3.org/1999/xhtml">
                <head><title>页面标题</title></head><body>
                <p>你好<em>世界</em>！</p><p>&lt;b&gt;原文&lt;/b&gt;</p>
                <script>ignored</script><style>ignored</style>
                <a href="https://example.invalid/">链接文字</a>
                <img src="../art.png"/><img src="https://example.invalid/photo.png"/>
                <img src="../../../OPS/art.png"/><img src="../extra.png"/>
                </body></html>""",
            "OPS/text/one.xhtml": "<html><body><p>完</p></body></html>",
            "OPS/art.png": image.getvalue(),
            "OPS/extra.png": image.getvalue(),
        }

    def book(self):
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            for name, value in self.files.items():
                archive.writestr(name, value)
        return data

    def test_cover_thumbnail_and_metadata(self):
        book = describe(self.book())
        self.assertEqual((book["title"], book["author"]), ("阅读室", "读者"))
        with Image.open(BytesIO(base64.b64decode(book["thumbnail"].split(",")[1]))) as cover:
            self.assertEqual(cover.format, "JPEG")
            self.assertLessEqual(cover.width, 112)
            self.assertLessEqual(cover.height, 156)

    def test_spine_order_and_passive_content(self):
        page = read_page(self.book(), 0)
        self.assertEqual(page["titles"], ["第一章", "尾声"])
        blocks = page["blocks"]
        self.assertEqual([block["text"] for block in blocks[:3]], ["你好世界！", "<b>原文</b>", "链接文字"])
        self.assertTrue(blocks[3]["image"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(blocks[4:], [{"text": "〔图片未预览〕"}] * 3)
        self.assertEqual(read_page(self.book(), 1)["blocks"], [{"text": "完"}])

    def test_legacy_toc_and_cover(self):
        self.files["OPS/book.opf"] = (self.files["OPS/book.opf"]
                                     .replace('properties="nav"', 'media-type="application/x-dtbncx+xml"')
                                     .replace('properties="cover-image"', '')
                                     .replace("<metadata>", '<metadata><meta name="cover" content="art"/>'))
        self.files["OPS/nav.xhtml"] = """<ncx><navMap><navPoint>
            <navLabel><text>旧版目录</text></navLabel><content src="text/one.xhtml"/>
            </navPoint></navMap></ncx>"""
        self.assertTrue(describe(self.book())["thumbnail"])
        self.assertEqual(read_page(self.book(), 0)["titles"], ["第 1 节", "旧版目录"])

    def test_missing_resource_and_bounds(self):
        del self.files["OPS/text/second part.xhtml"]
        self.assertIn("无法预览", read_page(self.book(), 0)["blocks"][0]["text"])
        self.assertEqual(read_page(self.book(), 1)["blocks"], [{"text": "完"}])
        for index in [-1, 2]:
            with self.assertRaises(ValueError):
                read_page(self.book(), index)

    def test_preview_limits_and_unreadable_metadata(self):
        with patch("web.preview.MAX_BLOCKS", 2):
            blocks = read_page(self.book(), 0)["blocks"]
            self.assertIn("章节较长", blocks[-1]["text"])
            self.assertLessEqual(len(blocks), 3)
        with patch("web.preview.describe", side_effect=ValueError("missing package")):
            self.assertEqual(metadata(), "{}")
