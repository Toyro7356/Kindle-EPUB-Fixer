import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from PIL import Image

from src.core import process_epub
from src.epub_validator import validate_epub
from src.novel_epub import KindleNovelEpubConverter, EpubConversionOptions
from src.novel_source import NovelAsset, NovelBook, NovelChapter


class ZipPolicyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        image = io.BytesIO()
        Image.new("RGB", (24, 32)).save(image, "JPEG")
        self.art = NovelAsset("art", "art.jpg", image.getvalue(), "image/jpeg")
        self.converter = KindleNovelEpubConverter(lambda message: None)
        self.book = NovelBook("测试", "作者", "", cover=self.art, assets=[self.art],
                              chapters=[NovelChapter("插图", '<img src="asset:art" alt=""/>')])

    def test_identical_images_and_compressed_text(self):
        path = self.converter.convert(self.book, EpubConversionOptions(output_dir=str(self.root)))
        repaired = process_epub(path, str(self.root / "copy.epub"))
        for filename in (path, repaired):
            with ZipFile(filename) as archive:
                self.assertEqual(archive.infolist()[0].filename, "mimetype")
                self.assertEqual(archive.infolist()[0].compress_type, ZIP_STORED)
                self.assertEqual(archive.getinfo("OEBPS/Images/art.jpg").compress_type, ZIP_STORED)
                self.assertEqual(archive.read("OEBPS/Images/art.jpg"), self.art.data)
                self.assertEqual(archive.getinfo("OEBPS/content.opf").compress_type, ZIP_DEFLATED)
                self.assertIn(b"cover-image", archive.read("OEBPS/content.opf"))
                self.assertIn(b"chapter-0001", archive.read("OEBPS/nav.xhtml"))
            self.assertEqual(validate_epub(filename), [])

    def test_cancelled_zip_leaves_existing_book_untouched(self):
        existing = self.root / "keep.epub"
        existing.write_bytes(b"original")
        for options in (EpubConversionOptions(output_dir=str(self.root)), EpubConversionOptions(output_path=str(existing))):
            with patch.object(ZipFile, "write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                self.converter.convert(self.book, options)
            self.assertEqual(existing.read_bytes(), b"original")
            self.assertEqual(list(self.root.iterdir()), [existing])
