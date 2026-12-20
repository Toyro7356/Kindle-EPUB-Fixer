import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from src.epub_validator import validate_epub
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.novel_source import NovelBook, NovelChapter


class ValidationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def fixture(self, links="", extra="", files=None, body="文字", fixed=False, page=None):
        path = self.root / "test.epub"
        meta = '<meta property="rendition:layout">pre-paginated</meta>' if fixed else ""
        with ZipFile(path, "w") as archive:
            archive.writestr("mimetype", b"application/epub+zip", compress_type=ZIP_STORED)
            archive.writestr("META-INF/container.xml", '<container><rootfile full-path="OPS/book.opf"/></container>')
            archive.writestr("OPS/book.opf", f"""<package><metadata>{meta}</metadata><manifest>
                <item id="p" href="a.xhtml" media-type="application/xhtml+xml"/>{extra}
                </manifest><spine><itemref idref="p"/></spine></package>""")
            archive.writestr("OPS/a.xhtml", page if page is not None else f"""<!DOCTYPE html><html><head>
                <meta name="viewport" content="width=320,height=480"/>{links}</head><body>{body}</body></html>""")
            for name, data in (files or {}).items():
                archive.writestr("OPS/" + name, data)
        return str(path)

    def test_local_chain_missing_undeclared_and_mismatched(self):
        css = '<link href="style.css" rel="stylesheet"/>'
        face = '@font-face { font-family: sample; src: url("Fonts/sample.ttf"); }'
        style_item = '<item id="s" href="style.css" media-type="text/css"/>'
        font_item = '<item id="f" href="Fonts/sample.ttf" media-type="font/ttf"/>'
        files = {"style.css": face, "Fonts/sample.ttf": b"wOFFbad"}
        for items, resources, category, name in (
            ("", {}, "missing", "a.xhtml -> style.css"),
            ("", {"style.css": face}, "undeclared", "a.xhtml -> style.css"),
            (style_item, {"style.css": face}, "missing", "style.css -> Fonts/sample.ttf"),
            (style_item, files, "undeclared", "style.css -> Fonts/sample.ttf"),
            (style_item + font_item, files, "format", "Fonts/sample.ttf"),
        ):
            with self.subTest(category=category, name=name):
                issues = validate_epub(self.fixture(css, items, resources))
                self.assertTrue(any(name in issue and issue.category == category and issue.severity == "error"
                                    for issue in issues), issues)

    def test_image_page_svg_fragment_and_compatibility(self):
        item = '<item id="i" href="art%20one.svg" media-type="image/svg+xml"/>'
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><path id="a"/></svg>'
        body = '<svg><image href="art%20one.svg#a"/></svg>'
        self.assertEqual(validate_epub(self.fixture("", item, {"art one.svg": svg}, body, True), "comic"), [])
        issues = validate_epub(self.fixture(body="<script>run()</script>"))
        self.assertTrue(issues)
        self.assertTrue(all(issue.severity == "warning" for issue in issues))
        issues = validate_epub(self.fixture(body=body))
        self.assertTrue(any("art%20one.svg#a" in issue and issue.category == "missing" for issue in issues))

    def test_generated_chapter_empty_after_image_cleanup_is_located(self):
        book = NovelBook("测试", "作者", "", chapters=[NovelChapter("空白章", '<img src="asset:absent"/>')])
        logs = []
        KindleNovelEpubConverter(logs.append).convert(book, EpubConversionOptions(output_dir=str(self.root)))
        self.assertTrue(any("空白章" in entry and "chapter-0001" in entry for entry in logs), logs)

    def test_unreadable_chapter_and_absent_manifest_href(self):
        issues = validate_epub(self.fixture(page=b"\xff<html>", extra='<item id="missing" media-type="text/css"/>'))
        self.assertTrue(any("a.xhtml" in issue and issue.severity == "error" for issue in issues), issues)
        self.assertTrue(any("missing" in issue and issue.category == "missing" for issue in issues), issues)

    def test_utf16_links_checked_and_quoted_parentheses_resolved(self):
        page = '<html><head/><body><img src="absent.png"/></body></html>'.encode("utf-16")
        issues = validate_epub(self.fixture(page=page))
        self.assertTrue(any("absent.png" in issue for issue in issues), issues)
        style = '<style>p { background-image: url("art(1).png") }</style>'
        image = '<item id="art" href="art(1).png" media-type="image/png"/>'
        self.assertEqual(validate_epub(self.fixture(style, image, {"art(1).png": b"image"})), [])
