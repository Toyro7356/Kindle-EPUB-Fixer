import tempfile
import unittest
from pathlib import Path

from lxml import etree

from src.constants import NS_EPUB, NS_OPF, NS_SVG, NS_XHTML, NS_XLINK
from src.html_fix import fix_cover_image_references, repair_common_markup_damage
from src.resource_fix import repair_local_asset_references
from src.script_remove import remove_known_helper_scripts


class TargetedRepairTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.package = self.root / "package.opf"
        self.page = self.root / "Text" / "cover.xhtml"
        self.page.parent.mkdir()
        self.images = self.root / "Images"
        self.images.mkdir()

    def book(self, body, extra="", props=""):
        self.page.write_text(
            f'<html xmlns="{NS_XHTML}" xmlns:xlink="{NS_XLINK}" xmlns:svg="{NS_SVG}">'
            f'<head><title>Book</title></head><body>{body}</body></html>', encoding="utf-8"
        )
        self.package.write_text(
            f'<package xmlns="{NS_OPF}"><manifest><item id="page" href="Text/cover.xhtml" '
            f'media-type="application/xhtml+xml" properties="{props}"/>{extra}</manifest></package>',
            encoding="utf-8",
        )

    def test_preserve_prolog_and_only_strip_damage_before_declaration(self):
        prolog = '<!-- <html> --><?xml-stylesheet href="a.css"?><!DOCTYPE html><html/>'
        self.assertEqual(repair_common_markup_damage(prolog), prolog)
        content = '<?xml version="1.0"?><html/>'
        self.assertEqual(repair_common_markup_damage("junk" + content), content)
        self.assertEqual(repair_common_markup_damage("<p>first</p><html/>"), "<p>first</p><html/>")

    def test_fix_only_unique_local_images_and_preserve_suffixes(self):
        self.book(
            '<img src="images/a%20b.png?zoom=1#view"/><img src="other/no.jpg"/>'
            '<img src="https://example.org/images/a%20b.png"/><a href="images/a%20b.png">link</a>'
            '<img src="../Images/a%20b.png"/><img src="custom:images/a%20b.png"/>'
        )
        (self.images / "A b.png").touch()
        (self.images / "no.jpg").touch()
        before = self.package.read_bytes()
        self.assertEqual(repair_local_asset_references(str(self.package)), 1)
        result = self.page.read_text(encoding="utf-8")
        self.assertIn('src="../Images/A%20b.png?zoom=1#view"', result)
        self.assertIn('src="../Images/A%20b.png"', result)
        self.assertIn('src="other/no.jpg"', result)
        self.assertIn('src="https://example.org/images/a%20b.png"', result)
        self.assertIn('src="custom:images/a%20b.png"', result)
        self.assertIn('href="images/a%20b.png"', result)
        self.assertEqual(self.package.read_bytes(), before)
        self.assertEqual(repair_local_asset_references(str(self.package)), 0)

    def test_preserve_ambiguous_references_and_base_uri(self):
        (self.images / "one.png").touch()
        other = self.root / "Other"
        other.mkdir()
        (other / "one.png").touch()
        self.book('<img src="images/one.png"/>')
        self.assertEqual(repair_local_asset_references(str(self.package)), 0)
        self.book('<div xml:base="../"><img src="../images/ONE.png"/></div>')
        self.assertEqual(repair_local_asset_references(str(self.package)), 0)

    def test_css_preserves_comments_literals_and_queries(self):
        self.book("", '<item id="css" href="style.css" media-type="text/css"/>')
        (self.images / "A.png").touch()
        css = self.root / "style.css"
        prefix = '/* url(images/A.png) */ .caption {content:"url(images/A.png)"}'
        css.write_text(prefix + ".page{background:url('images/A.png?q=1#f')}", encoding="utf-8")
        self.assertEqual(repair_local_asset_references(str(self.package)), 1)
        self.assertEqual(css.read_text(encoding="utf-8"), prefix + ".page{background:url('Images/A.png?q=1#f')}")

    def test_reflow_declares_only_referenced_images_with_matching_bytes(self):
        self.book('<img src="../Images/a%20b.jpg#crop"/><img src="../Images/a%20b.jpg"/>'
                  '<img src="../Images/wrong.jpg"/><img src="../Images/missing.jpg"/>',
                  '<item id="recovered-image-1" href="Images/old.jpg" media-type="image/jpeg"/>')
        for name in ("a b.jpg", "unused.jpg", "old.jpg"):
            (self.images / name).write_bytes(b"\xff\xd8\xff\xe0")
        (self.images / "wrong.jpg").write_bytes(b"not an image")
        before = self.page.read_bytes()
        self.assertEqual(repair_local_asset_references(str(self.package), reflow=True), 1)
        item = etree.parse(str(self.package)).find(".//{*}item[@id='recovered-image-2']")
        self.assertEqual(item.get("href"), "Images/a%20b.jpg")
        self.assertEqual(item.get("media-type"), "image/jpeg")
        self.assertEqual(before, self.page.read_bytes())
        self.assertEqual(repair_local_asset_references(str(self.package), reflow=True), 0)

    def test_only_prune_missing_unused_single_backgrounds(self):
        self.book('<p class="also used">text</p>', '<item id="css" href="style.css" media-type="text/css"/>')
        (self.images / "real.jpg").touch()
        css = self.root / "style.css"
        keep = ('/* .x{background:url(missing.png)} */'
                '.used{background:url(missing.png)}.a,.b{background:url(missing.png)}'
                '.img{background:url(Images/real.jpg)}.net{background:url(https://example.org/0.jpg)}'
                '.layers{background:url(b.jpg),url(c.jpg)}.txt{content:"a{background:url(z.png)}"}')
        css.write_text(keep + '/* note */body.back{color:red;background-image:url("Images/1.jpg");padding:1em}',
                       encoding="utf-8")
        self.assertEqual(repair_local_asset_references(str(self.package)), 0)
        self.assertEqual(repair_local_asset_references(str(self.package), reflow=True), 1)
        self.assertEqual(css.read_text("utf-8"), keep + '/* note */body.back{color:red;padding:1em}')
        self.assertEqual(repair_local_asset_references(str(self.package), reflow=True), 0)

    def test_stale_css_on_image_only_cover_keeps_image_and_live_links(self):
        self.book('<img src="../Images/absent.jpg"/>')
        page = self.page.read_text("utf-8").replace(
            "<head>", '<head><link rel="stylesheet" href="gone.css"/><link rel="stylesheet" href="ok.css"/>')
        (self.page.parent / "ok.css").touch()
        self.page.write_text(page, encoding="utf-8")
        self.assertEqual(repair_local_asset_references(str(self.package), reflow=True), 0)
        self.page.write_text(page.replace("<body>", f'<body xmlns:epub="{NS_EPUB}" epub:type="cover">'),
                             encoding="utf-8")
        self.assertEqual(repair_local_asset_references(str(self.package), reflow=True), 1)
        result = self.page.read_text("utf-8")
        self.assertNotIn("gone.css", result)
        self.assertIn("ok.css", result)
        self.assertIn("absent.jpg", result)

    def test_cover_requires_a_real_target_and_single_image(self):
        extra = '<item id="art" href="Images/my%20cover.jpg" properties="cover-image" media-type="image/jpeg"/>'
        broken = '<svg:svg><svg:image xlink:href="missing.jpg"/></svg:svg>'
        self.book(broken, extra)
        self.assertEqual(fix_cover_image_references(str(self.package), self.root), 0)
        (self.images / "my cover.jpg").touch()
        self.assertEqual(fix_cover_image_references(str(self.package), self.root), 1)
        self.assertIn('xlink:href="../Images/my%20cover.jpg"', self.page.read_text(encoding="utf-8"))
        self.book(broken + '<img src="logo.jpg"/>', extra)
        self.assertEqual(fix_cover_image_references(str(self.package), self.root), 0)
        self.book('<img src="https://example.org/missing.jpg"/>', extra)
        self.assertEqual(fix_cover_image_references(str(self.package), self.root), 0)

    def test_empty_helper_preserves_interactive_script_events_and_tail_text(self):
        self.book(
            '<p onclick="openNote()">start<script src="../empty.js"></script>end</p>'
            '<script src="../script.js"></script><script>function openNote(){}</script>',
            '<item id="empty" href="empty.js" media-type="text/javascript"/>'
            '<item id="real" href="script.js" media-type="text/javascript"/>', "scripted",
        )
        empty = self.root / "empty.js"
        empty.write_bytes(b"\xef\xbb\xbf")
        script = self.root / "script.js"
        script.write_bytes(b"function openNote(){}")
        self.assertGreater(remove_known_helper_scripts(str(self.package), include_kobo=True), 0)
        self.assertFalse(empty.exists())
        self.assertTrue(script.exists())
        self.assertIn('properties="scripted"', self.package.read_text(encoding="utf-8"))
        result = etree.parse(str(self.page))
        self.assertEqual(result.find(f".//{{{NS_XHTML}}}p").text, "startend")
        self.assertEqual(len(result.findall(f".//{{{NS_XHTML}}}script")), 2)
        self.assertEqual(result.find(f".//{{{NS_XHTML}}}p").get("onclick"), "openNote()")
        self.assertEqual(remove_known_helper_scripts(str(self.package)), 0)

    def test_kobo_cleanup_only_for_detected_reflow_source(self):
        self.book('<script src="../../js/kobo.js"></script>', props="scripted svg")
        self.assertEqual(remove_known_helper_scripts(str(self.package)), 0)
        self.assertEqual(remove_known_helper_scripts(str(self.package), include_kobo=True), 1)
        self.assertIn('properties="svg"', self.package.read_text(encoding="utf-8"))

    def test_navigation_cleanup_preserves_unrelated_scripts(self):
        self.book('<script src="../js/kobo.js"/><script src="chapter.js"/>', props="nav scripted")
        self.assertEqual(remove_known_helper_scripts(str(self.package)), 1)
        result = self.page.read_text(encoding="utf-8")
        self.assertNotIn("kobo.js", result)
        self.assertIn("chapter.js", result)
        self.assertIn('properties="nav scripted"', self.package.read_text(encoding="utf-8"))

    def test_remove_missing_note_helper_only_from_local_references(self):
        self.book('<script src="../Misc/notereplace.js"/><script src="https://example.org/notereplace.js"/>')
        self.assertEqual(remove_known_helper_scripts(str(self.package)), 1)
        result = self.page.read_text(encoding="utf-8")
        self.assertNotIn("../Misc/", result)
        self.assertIn("https://example.org/notereplace.js", result)
