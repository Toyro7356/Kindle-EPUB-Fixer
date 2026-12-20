import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree
from PIL import Image

from src.local_book import local_book
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter


def image(color):
    output = io.BytesIO()
    Image.new("RGB", (28, 42), color).save(output, "PNG")
    return output.getvalue()


class LocalBookTests(unittest.TestCase):
    def test_chapters_and_images_survive_without_network_or_threads(self):
        cover, art = image("orange"), image("green")
        with tempfile.TemporaryDirectory() as folder, patch("threading.Thread.start", side_effect=AssertionError):
            book = local_book("本地书", "作者", "# 上卷\n天气 < 10 & 温度\n[[叶子.png]]\n# 终章\n尾声",
                              cover, {"叶子.png": art})
            path = KindleNovelEpubConverter(lambda message: None).convert(
                book, EpubConversionOptions(output_path=str(Path(folder) / "out.epub")))
            with ZipFile(path) as archive:
                nav = etree.fromstring(archive.read("OEBPS/nav.xhtml"))
                self.assertEqual([link.text for link in nav.iter("{*}a")][-2:], ["上卷", "终章"])
                self.assertEqual(archive.read("OEBPS/Images/cover.png"), cover)
                self.assertEqual(archive.read("OEBPS/Images/art-1.png"), art)
                pages = sorted(name for name in archive.namelist() if "/Text/chapter-" in name)
                self.assertEqual(len(pages), 2)
                self.assertIn("天气 < 10 & 温度", "".join(etree.fromstring(archive.read(pages[0])).itertext()))
                self.assertIn("../Images/art-1.png", archive.read(pages[0]).decode())
                self.assertIn("尾声", archive.read(pages[1]).decode())

    def test_reject_incomplete_inputs(self):
        for text in ("", "无标题", "前言\n# 甲\n内容", "# 空白章", "# 甲\n[[未提供.png]]", "# 甲\n\x00"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                local_book("书名", "", text)
        with self.assertRaises(ValueError):
            local_book("书名", "", "# 甲\n正文", b"bad")
        with self.assertRaises(ValueError):
            local_book("书名", "", "# 甲\n正文", None, {"unused.png": image("red")})
