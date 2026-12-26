import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from web.browser_engine import repair_container


class BrowserContainerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "source.epub"
        self.result = Path(folder.name) / "output.epub"
        self.files = {
            "META-INF/container.xml": b'<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                                      b'<rootfiles><rootfile full-path="book/content.opf"/></rootfiles></container>',
            "book/content.opf": b'<package xmlns="http://www.idpf.org/2007/opf"><manifest/></package>',
            "book/序章.xhtml": "<p>第一行</p>\r\n".encode(),
            "book/style.css": b"p { font-family: Test; }\r\n",
            "book/font.woff2": b"wOF2\x00\xff",
            "book/picture.jpg": bytes(range(256)),
        }

    def write(self, entries):
        with ZipFile(self.source, "w", ZIP_DEFLATED) as source:
            for name, data in entries.items():
                source.writestr(name, data)

    def test_rebuild_preserves_payloads_and_first_copy(self):
        self.write({**self.files, "mimetype": b"wrong", "book/./style.css": b"duplicate",
                    "__MACOSX/info": b"sidecar", "book/.DS_Store": b"metadata"})
        before = self.source.read_bytes()
        warnings = repair_container(self.source, self.result)
        self.assertIn("1 个重复", warnings[0])
        self.assertEqual(self.source.read_bytes(), before)
        with ZipFile(self.result) as output:
            self.assertIsNone(output.testzip())
            self.assertEqual(output.namelist(), ["mimetype", *self.files])
            self.assertEqual(output.getinfo("mimetype").compress_type, ZIP_STORED)
            self.assertEqual(output.read("mimetype"), b"application/epub+zip")
            for name, data in self.files.items():
                self.assertEqual(output.read(name), data)

    def test_missing_mimetype_and_normalized_paths(self):
        self.write({name.replace("/", "\\"): data for name, data in self.files.items()})
        self.assertEqual(repair_container(self.source, self.result), [])
        with ZipFile(self.result) as output:
            self.assertEqual(output.namelist(), ["mimetype", *self.files])

    def test_requires_container_and_package(self):
        for missing in ["META-INF/container.xml", "book/content.opf"]:
            with self.subTest(missing=missing):
                self.write({name: data for name, data in self.files.items() if name != missing})
                with self.assertRaisesRegex(ValueError, "清单"):
                    repair_container(self.source, self.result)

    def test_invalid_paths_and_limits(self):
        for bad in ("../outside", "/absolute", "C:/drive", r"foo\..\outside"):
            with self.subTest(path=bad):
                self.write({**self.files, bad: b"invalid"})
                with self.assertRaisesRegex(ValueError, "路径"):
                    repair_container(self.source, self.result)
        self.write(self.files)
        with patch("web.browser_engine.MAX_ENTRIES", 1):
            with self.assertRaisesRegex(ValueError, "客户端"):
                repair_container(self.source, self.result)
