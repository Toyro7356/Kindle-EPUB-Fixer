from __future__ import annotations

import base64
import io
import posixpath
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from fontTools import subset
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.ttLib import TTCollection, TTFont
from lxml import etree

from src.core import process_epub
from src.font_handler import ImportedFontSpec, resolve_missing_font_plan
from src.font_manifest import _rewrite_asset_paths_in_text
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.novel_source import NovelAsset, NovelBook, NovelChapter
from src.sources.esjzone import EsjzoneClient
from src.sources.esjzone.chapter_processor import EsjzoneChapterProcessor
from src.novel_html import document


BUNDLED = Path(__file__).resolve().parents[1] / "fonts/common/ZhuqueFangsong-Regular.ttf"


def tiny_font() -> bytes:
    with TTFont(BUNDLED) as font:
        subsetter = subset.Subsetter()
        subsetter.populate(text="中文")
        subsetter.subset(font)
        output = io.BytesIO()
        font.save(output)
        return output.getvalue()


def cff_font() -> bytes:
    builder = FontBuilder(1000, isTTF=False)
    glyphs = [".notdef", "uni4E2D"]
    builder.setupGlyphOrder(glyphs)
    builder.setupCharacterMap({ord("中"): glyphs[1]})
    builder.setupHorizontalMetrics({name: (1000, 0) for name in glyphs})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "TestCFF", "styleName": "Regular"})
    builder.setupOS2()
    builder.setupPost()
    chars = {}
    for name in glyphs:
        pen = T2CharStringPen(1000, None)
        pen.moveTo((10, 10))
        pen.lineTo((500, 500))
        pen.lineTo((500, 10))
        pen.closePath()
        chars[name] = pen.getCharString()
    builder.setupCFF("TestCFF", {}, chars, {})
    output = io.BytesIO()
    builder.save(output)
    return output.getvalue()


def web_font(data: bytes, flavor: str) -> bytes:
    with TTFont(io.BytesIO(data)) as font:
        font.flavor = flavor
        output = io.BytesIO()
        font.save(output)
        return output.getvalue()


def make_book(folder: Path, css: str, assets: list[NovelAsset]) -> str:
    book = NovelBook(
        title="字体样本", author="离线作者", source_url="",
        assets=assets, chapters=[NovelChapter("测试", "<p>中文</p>", head_css=(css,))],
    )
    return KindleNovelEpubConverter(lambda message: None).convert(
        book, EpubConversionOptions(output_dir=str(folder))
    )


def resolve(owner: str, href: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(owner), href))


class FontRepairTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.font = self.root / "sample.ttf"
        self.font.write_bytes(tiny_font())
        self.logs = []
        fonts = patch("src.font_matching._load_system_font_index", return_value={})
        fonts.start()
        self.addCleanup(fonts.stop)

    def test_import_manifest_and_links_survive_two_repairs(self):
        existing = NovelAsset("existing", "existing.ttf", self.font.read_bytes(), "font/ttf", kind="font")
        source = make_book(
            self.root,
            '@font-face {font-family: OldFace; src: url("asset:existing")} p {font-family: AddedFace, OldFace}',
            [existing],
        )
        for attempt in (1, 2):
            source = process_epub(source, str(self.root / f"output-{attempt}.epub"), self.logs.append,
                                  imported_fonts={"AddedFace": str(self.font)})
            with ZipFile(source) as archive:
                package = etree.fromstring(archive.read("OEBPS/content.opf"))
                self.assertEqual(package.findtext("{*}metadata/{*}creator"), "离线作者")
                items = package.findall("{*}manifest/{*}item")
                hrefs = [item.get("href") for item in items]
                for href in ("Styles/kindle-fonts.css", "Fonts/addedface.ttf", "Fonts/existing.ttf"):
                    self.assertEqual(hrefs.count(href), 1, (href, hrefs))
                self.assertEqual(archive.read("OEBPS/Fonts/existing.ttf"), existing.data)
                chapter, = [name for name in archive.namelist() if name.startswith("OEBPS/Text/chapter-")]
                page = etree.fromstring(archive.read(chapter))
                self.assertIn("../Fonts/existing.ttf", "".join(page.find("{*}head").itertext()))
                styles = [resolve(chapter, link.get("href")) for link in page.findall("{*}head/{*}link")]
                stylesheet = "OEBPS/Styles/kindle-fonts.css"
                self.assertEqual(styles.count(stylesheet), 1)
                css = archive.read(stylesheet).decode()
                url, = re.findall(r'url\("([^"]+)"\)', css)
                target = resolve(stylesheet, url)
                self.assertEqual(target, "OEBPS/Fonts/addedface.ttf")
                self.assertEqual(archive.read(target), self.font.read_bytes())
        self.assertEqual(sum("已导入缺失字体 addedface" in line for line in self.logs), 1)

    def test_builtin_fallback_and_collection_face_remain_stable(self):
        plan = resolve_missing_font_plan({"serif", "offline-unavailable-font"})
        self.assertIn("serif", plan.builtin_fallbacks)
        self.assertIn("offline-unavailable-font", plan.unresolved)
        path = self.root / "sample.ttc"
        with TTFont(self.font) as first, TTFont(io.BytesIO(cff_font())) as second:
            collection = TTCollection()
            collection.fonts = [first, second]
            collection.save(path)
        source = make_book(self.root, "p {font-family: TestCollection;}", [])
        output = process_epub(source, str(self.root / "collection.epub"), self.logs.append,
                              imported_fonts={"TestCollection": ImportedFontSpec(str(path), 1)})
        with ZipFile(output) as archive:
            with TTFont(io.BytesIO(archive.read("OEBPS/Fonts/testcollection.otf"))) as font:
                self.assertIn("CFF ", font)
                self.assertIn(ord("中"), font.getBestCmap())
        self.assertTrue(any("已导入缺失字体 testcollection" in line for line in self.logs))

    def test_small_and_fontless_books_need_no_text_collection(self):
        with patch("src.font_handler._collect_text_characters", side_effect=AssertionError("redundant parse")) as collect:
            for family in ("serif", "Sample"):
                source = make_book(self.root, "p {font-family: " + family + ";}", [])
                output = process_epub(source, str(self.root / (family + ".epub")), self.logs.append,
                                      imported_fonts={"Sample": str(self.font)})
                self.assertTrue(Path(output).exists())
            collect.assert_not_called()

    def test_mislabeled_sfnt_preserves_bytes_and_updates_opf_and_embedded_css(self):
        for original, suffix, hint, blob in (("ttf", "otf", "opentype", cff_font()),
                                              ("otf", "ttf", "truetype", self.font.read_bytes())):
            with self.subTest(original=original):
                folder = self.root / original
                folder.mkdir()
                asset = NovelAsset("packed", "sample." + original, blob, "font/" + original, kind="font")
                wrong = "truetype" if original == "ttf" else "opentype"
                css = ('p{font-family:Sample} @font-face{font-family:Sample;'
                       'src:url("asset:packed") format("' + wrong + '")}')
                src = make_book(folder, css, [asset])
                errors = []
                out = process_epub(src, str(folder / "out.epub"), self.logs.append, on_validation=errors.extend)
                self.assertFalse(errors)
                with ZipFile(out) as z:
                    self.assertNotIn("OEBPS/Fonts/sample." + original, z.namelist())
                    self.assertEqual(z.read("OEBPS/Fonts/sample." + suffix), blob)
                    opf = etree.fromstring(z.read("OEBPS/content.opf"))
                    item = opf.find(f'.//{{*}}item[@href="Fonts/sample.{suffix}"]')
                    self.assertEqual(item.get("media-type"), "font/" + suffix)
                    page = z.read(next(n for n in z.namelist() if n.startswith("OEBPS/Text/chapter-"))).decode()
                    self.assertIn(f'../Fonts/sample.{suffix}") format("{hint}")', page)

    def test_font_rename_resolves_local_urls_only(self):
        css = self.root / "Styles/font.css"
        prefix = ('/* url(../Fonts/a%20b.ttf) */ .a{content:"url(../Fonts/a%20b.ttf)"}'
                  '@font-face{src:url(https://example.org/Fonts/a%20b.ttf),url(../Other/a%20b.ttf),')
        before = prefix + "url('../Fonts/a%20b.ttf?v=1#id') format('truetype')}"
        after = prefix + "url('../Fonts/a%20b_2.otf?v=1#id') format('opentype')}"
        self.assertEqual(_rewrite_asset_paths_in_text(before, css, self.root, {
            "Fonts/a b.ttf": "Fonts/a b_2.otf"}), after)

    def test_web_font_outlines_and_references(self):
        for flavor in ("woff", "woff2"):
            for suffix, table, data in (("ttf", "glyf", self.font.read_bytes()), ("otf", "CFF ", cff_font())):
                packed = web_font(data, flavor)
                for embedded in (False, True):
                    with self.subTest(flavor=flavor, suffix=suffix, embedded=embedded):
                        folder = self.root / f"{flavor}-{suffix}-{embedded}"
                        folder.mkdir()
                        path = folder / f"sample.{flavor}"
                        path.write_bytes(packed)
                        css = "p {font-family: Sample;}"
                        assets = []
                        if embedded:
                            assets.append(NovelAsset("packed", path.name, packed, "font/" + flavor, kind="font"))
                            css += f'@font-face {{font-family: Sample; src: url("asset:packed") format("{flavor}");}}'
                        book = make_book(folder, css, assets)
                        output = process_epub(book, str(folder / "result.epub"), self.logs.append,
                                              imported_fonts={} if embedded else {"Sample": str(path)})
                        with ZipFile(output) as archive:
                            filename, = [name for name in archive.namelist() if name.startswith("OEBPS/Fonts/")]
                            with TTFont(io.BytesIO(archive.read(filename))) as font:
                                self.assertIsNone(font.flavor)
                                self.assertIn(table, font)
                                self.assertIn(ord("中"), font.getBestCmap())
                            self.assertEqual(filename, "OEBPS/Fonts/sample." + suffix)
                            package = etree.fromstring(archive.read("OEBPS/content.opf"))
                            item = package.find(f'{{*}}manifest/{{*}}item[@href="Fonts/sample.{suffix}"]')
                            self.assertEqual(item.get("media-type"), "font/" + suffix)
                            owner = next(name for name in archive.namelist() if name.startswith("OEBPS/Text/chapter-")) if embedded else "OEBPS/Styles/kindle-fonts.css"
                            rules = archive.read(owner).decode()
                            self.assertIn("../Fonts/sample." + suffix, rules)
                            self.assertIn('format("truetype")' if suffix == "ttf" else 'format("opentype")', rules)
                            self.assertNotIn("." + flavor, rules)
                            self.assertEqual(path.read_bytes(), packed)

    def test_conversion_failure_retains_only_copy(self):
        for flavor in ("woff", "woff2"):
            with self.subTest(flavor=flavor):
                data = web_font(self.font.read_bytes(), flavor)
                asset = NovelAsset("packed", f"sample.{flavor}", data, "font/" + flavor, kind="font")
                book = make_book(self.root, '@font-face {font-family: Sample; src: url("asset:packed");}', [asset])
                with patch.object(TTFont, "save", side_effect=OSError("offline failure")):
                    output = process_epub(book, str(self.root / "failed.epub"), self.logs.append)
                with ZipFile(output) as archive:
                    self.assertEqual(archive.read("OEBPS/Fonts/" + asset.filename), data)
                    self.assertIn("Fonts/" + asset.filename, archive.read("OEBPS/content.opf").decode())
                    self.assertFalse(any(name.endswith((".ttf", ".otf")) for name in archive.namelist()))
                self.assertTrue(any("转换失败" in entry for entry in self.logs))
                external = self.root / asset.filename
                external.write_bytes(data)
                source = make_book(self.root, "p {font-family: Sample;}", [])
                with patch.object(TTFont, "save", side_effect=OSError("offline failure")):
                    output = process_epub(source, str(self.root / "external.epub"), self.logs.append,
                                          imported_fonts={"Sample": str(external)})
                self.assertEqual(external.read_bytes(), data)
                with ZipFile(output) as archive:
                    self.assertNotIn(b"Fonts/sample", archive.read("OEBPS/content.opf"))
                    self.assertFalse(any(name.startswith("OEBPS/Fonts/") for name in archive.namelist()))
                self.assertTrue(any("导入字体失败" in entry for entry in self.logs))

    def test_esjzone_font_only_applies_to_its_chapter(self):
        payload = base64.b64encode(web_font(self.font.read_bytes(), "woff2")).decode()
        special = document(f'<style>@font-face {{font-family: Sample; src: url(data:font/woff2;base64,{payload});}}</style>')
        processor = EsjzoneChapterProcessor(EsjzoneClient(), self.logs.append)
        assets = []
        chapters = []
        for index, page in enumerate((special, document("<div>普通</div>")), start=1):
            content, rules = processor.prepare("<p>中</p>", page, "", index, assets)
            chapters.append(NovelChapter(str(index), content, head_css=rules))
        book = NovelBook("离线", "测试", "", assets=assets, chapters=chapters)
        output = KindleNovelEpubConverter(self.logs.append).convert(book, EpubConversionOptions(output_dir=str(self.root)))
        with ZipFile(output) as archive:
            first, second = sorted(name for name in archive.namelist() if name.startswith("OEBPS/Text/chapter-"))
            self.assertIn(b"esjzone-scrambled-font", archive.read(first))
            self.assertNotIn(b"esjzone-", archive.read(second))
            with TTFont(io.BytesIO(archive.read("OEBPS/Fonts/" + assets[0].filename))) as font:
                self.assertIsNone(font.flavor)
                self.assertIn(ord("中"), font.getBestCmap())
