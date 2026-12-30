"""Regression fixtures for book analysis and the repairs selected by that analysis."""

import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

from src.book_profile import detect_book_profile
from src.book_type import detect_book_type
from src.comic_fix import ensure_original_resolution_meta
from src.content_analysis import analyze_content
from src.core import process_epub, process_files
from src.language_fix import detect_language_from_book, fix_language_tags
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.novel_source import NovelBook, NovelChapter
from src.vertical_fix import fix_vertical_writing_mode


DC = "http://purl.org/dc/elements/1.1/"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
ZH = "这是一个关于山谷的故事，我们在这里看见了春天。" * 10
TW = "這是一本寫給旅人的書，我們從這裡出發，來到風中的山城。" * 12
JA = "これは山あいの町で暮らしている少女たちの物語です。" * 10
KO = "산골 마을에서 살고 있는 소녀들의 이야기입니다." * 10
RESPONSIVE = '<meta name="viewport" content="width=device-width, initial-scale=1.0"/>'
FIXED = '<meta content="height = 1600; width = 1066, initial-scale=1" name="viewport"/>'
LINK = '<link rel="stylesheet" href="../Styles/main.css" />'
VERTICAL = 'body { -epub-writing-mode: vertical-rl !important; color: black; }'


class BookAnalysisTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "META-INF").mkdir()
        (self.root / "META-INF/container.xml").write_text(
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="book.opf"/></rootfiles></container>', "utf-8")
        self.opf = str(self.root / "book.opf")

    def make_book(self, bodies, *, languages=("zh-CN",), tags=None, head="", css=None,
                  metadata="", spine_properties="", rtl=False):
        tags = tags if tags is not None else [languages[0] if languages else ""] * len(bodies)
        manifest, spine = [], []
        (self.root / "Text").mkdir(exist_ok=True)
        (self.root / "Styles").mkdir(exist_ok=True)
        for i, (body, tag) in enumerate(zip(bodies, tags, strict=True)):
            attrs = f' lang="{tag}" xml:lang="{tag}"' if tag else ""
            (self.root / f"Text/{i}.xhtml").write_text(
                f'<html xmlns="http://www.w3.org/1999/xhtml"{attrs}><head><title>书</title>{head}</head>'
                f'<body>{body}</body></html>', "utf-8")
            manifest.append(f'<item id="p{i}" href="Text/{i}.xhtml" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="p{i}" properties="{spine_properties if i == 0 else ""}"/>')
        for i, (name, content) in enumerate((css or {}).items()):
            (self.root / "Styles" / name).write_text(content, "utf-8")
            manifest.append(f'<item id="s{i}" href="Styles/{name}" media-type="text/css"/>')
        declaration = "".join(f"<dc:language>{lang}</dc:language>" for lang in languages)
        direction = "rtl" if rtl else "ltr"
        Path(self.opf).write_text(
            f'<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="{DC}" version="3.0">'
            f'<metadata>{declaration}{metadata}</metadata><manifest>{"".join(manifest)}</manifest>'
            f'<spine page-progression-direction="{direction}">{"".join(spine)}</spine></package>', "utf-8")

    def page(self, index=0):
        return etree.parse(str(self.root / f"Text/{index}.xhtml")).getroot()

    def languages(self):
        return etree.parse(self.opf).xpath("//dc:language/text()", namespaces={"dc": DC})

    def direction(self):
        return etree.parse(self.opf).find("{*}spine").get("page-progression-direction")

    def hints(self):
        return etree.parse(self.opf).xpath('//*[local-name()="meta" and @name="primary-writing-mode"]/@content')

    def test_traditional_vertical_mixed_layout_preserves_css_spine_and_prose(self):
        css = {"main.css": '@import url("sub.css");',
               "sub.css": '@import "main.css"; html, .hltr {writing-mode:horizontal-tb}'
                          '.vrtl {-epub-writing-mode:vertical-rl; -webkit-writing-mode:vertical-rl}'}
        self.make_book(["封面", TW], languages=("zh-TW",), head=LINK, css=css, rtl=True,
                       metadata='<meta property="rendition:layout">reflowable</meta>',
                       spine_properties="rendition:layout-pre-paginated")
        for i, cls in enumerate(("hltr", "vrtl")):
            page = self.page(i)
            page.set("class", cls)
            page.getroottree().write(str(self.root / f"Text/{i}.xhtml"), encoding="utf-8")
        logs = []
        for _ in range(2):
            process_files(str(self.root), log=logs.append)
            self.assertEqual(self.hints(), ["horizontal-rl"])
            self.assertEqual(self.languages(), ["zh-TW"])
            self.assertEqual(self.direction(), "rtl")
            self.assertEqual(self.page(1).findtext("{*}body"), TW)
            self.assertEqual(self.page(0).get("class"), "hltr")
            self.assertEqual(etree.parse(self.opf).xpath("//*[local-name()='itemref']/@idref"), ["p0", "p1"])
            for name, original in css.items():
                self.assertEqual((self.root / "Styles" / name).read_text("utf-8"), original)
        self.assertEqual(sum("补充 Kindle" in line for line in logs), 1)
        self.assertFalse(any("Downgraded" in line for line in logs))

    def test_vertical_body_and_horizontal_fallback_do_not_leave_conflicting_hint(self):
        for language in ("zh-TW", "zh-Hant", "zh-Hant-TW"):
            with self.subTest(language=language):
                self.make_book([TW], languages=(language,), head=LINK, css={"main.css": VERTICAL}, rtl=True)
                process_files(str(self.root))
                self.assertEqual((self.hints(), self.direction()), (["horizontal-rl"], "rtl"))
                process_files(str(self.root), direction_mode="horizontal")
                self.assertEqual((self.hints(), self.direction()), ([], "ltr"))
                self.assertIn("horizontal-tb", (self.root / "Styles/main.css").read_text("utf-8"))

    def test_hint_requires_active_vertical_prose(self):
        for css in (".unused {writing-mode:vertical-rl}", "body {writing-mode:vertical-lr}",
                    "@media print {" + VERTICAL + "}", '@import "sub.css" print;',
                    '@supports (writing-mode:vertical-rl) {' + VERTICAL + "}",
                    '/* ' + VERTICAL + ' */ body::after {content:"writing-mode:vertical-rl;"}',
                    "html{writing-mode:vertical-rl}body{writing-mode:horizontal-tb}",
                    "body{writing-mode:vertical-rl;writing-mode:horizontal-tb}"):
            with self.subTest(css=css):
                self.make_book([TW], languages=("zh-TW",), rtl=True, head=LINK,
                               css={"main.css": css, "sub.css": VERTICAL})
                process_files(str(self.root))
                self.assertEqual(self.hints(), [])

    def test_direction_evidence_is_per_page_and_weighted_by_prose(self):
        for properties in ("", "rendition:layout-pre-paginated"):
            self.make_book([TW * 2, TW], languages=("zh-TW",), rtl=True, head=LINK,
                           css={"main.css": VERTICAL}, spine_properties=properties)
            page = self.page(1)
            page.find("{*}head").remove(page.find(".//{*}link"))
            page.getroottree().write(str(self.root / "Text/1.xhtml"), encoding="utf-8")
            process_files(str(self.root))
            self.assertEqual(self.hints(), [] if properties else ["horizontal-rl"])

    def test_rtl_hint_protects_existing_declarations_and_other_layouts(self):
        existing = '<meta name="primary-writing-mode" content="vertical-rl"/>'
        for meta, rtl, head in ((existing, True, ""), ("", False, ""), ("", True, FIXED),
                                ('<meta property="rendition:layout">pre-paginated</meta>', True, ""),
                                ('<meta property="rendition:writing-mode">vertical-rl</meta>', True, "")):
            with self.subTest(meta=meta, rtl=rtl, head=head):
                self.make_book([TW], languages=("zh-TW",), head=head + LINK,
                               css={"main.css": VERTICAL}, rtl=rtl, metadata=meta)
                process_files(str(self.root))
                self.assertEqual(self.hints(), ["vertical-rl"] if meta == existing else [])
                if rtl:
                    self.assertEqual(self.direction(), "rtl")
                    self.assertEqual((self.root / "Styles/main.css").read_text("utf-8"), VERTICAL)

    def test_explicit_preserve_and_unknown_direction(self):
        self.make_book([ZH], head=LINK, css={"main.css": VERTICAL}, rtl=True)
        process_files(str(self.root), direction_mode="preserve")
        self.assertEqual(self.direction(), "rtl")
        self.assertEqual(self.hints(), [])
        self.assertEqual((self.root / "Styles/main.css").read_text("utf-8"), VERTICAL)
        with self.assertRaises(ValueError):
            process_files(str(self.root), direction_mode="unknown")

    def test_protected_packages_get_no_direction_hint(self):
        for name in ("encryption.xml", "signatures.xml"):
            self.make_book([TW], languages=("zh-TW",), head=LINK, css={"main.css": VERTICAL}, rtl=True)
            marker = self.root / "META-INF" / name
            marker.write_text("<root/>", encoding="utf-8")
            process_files(str(self.root))
            self.assertEqual((self.hints(), self.direction()), ([], "rtl"))
            marker.unlink()

    def test_hint_uses_inline_body_direction_but_not_a_vertical_caption(self):
        for on_body in (False, True):
            self.make_book([f'<p style="writing-mode:vertical-rl">{TW}</p>'], languages=("zh-TW",), rtl=True)
            if on_body:
                page = self.page()
                page.find("{*}body").set("style", "writing-mode:vertical-rl")
                page.getroottree().write(str(self.root / "Text/0.xhtml"), encoding="utf-8")
            process_files(str(self.root))
            self.assertEqual(self.hints(), ["horizontal-rl"] if on_body else [])

    def test_generated_novel_round_trip(self):
        book = NovelBook("山谷", "作家", "", chapters=[NovelChapter("序", f"<p>{ZH}こんにちは、はじめまして。</p>")])
        original = KindleNovelEpubConverter(lambda _: None).convert(book, EpubConversionOptions(output_dir=str(self.root)))
        logs = []
        path = process_epub(original, str(self.root / "fixed.epub"), log=logs.append)
        self.assertIn("Detected layout mode: reflowable", logs)
        self.assertFalse(any("preserve-layout" in msg for msg in logs), logs)
        with ZipFile(path) as epub:
            self.assertEqual(etree.fromstring(epub.read("OEBPS/content.opf")).findtext(f".//{{{DC}}}language"), "zh-CN")
            for name in epub.namelist():
                if name.endswith(".xhtml"):
                    self.assertEqual(etree.fromstring(epub.read(name)).get(XML_LANG), "zh-CN")

    def test_illustrated_text_with_responsive_or_incomplete_viewport(self):
        for data in ("width=device-width,initial-scale=1", "initial-scale=1", "width=720",
                     "width=0,height=900", "width=100%,height=100%", "width=device-width, height=900"):
            with self.subTest(content=data):
                self.make_book([f'<p>{ZH}</p><img src="ill.png"/>'], head=f'<meta name="viewport" content="{data}"/>')
                profile = detect_book_profile(self.opf)
                self.assertTrue(profile.has_viewport_pages)
                self.assertEqual(profile.layout_mode, "reflowable")
                self.assertFalse(profile.preserve_layout)

    def test_recognition_explains_conflicts_without_copying_prose(self):
        self.make_book([ZH, JA], head=FIXED + LINK, css={"main.css": VERTICAL}, rtl=True,
                       tags=["zh-CN", "ja"], metadata='<meta property="rendition:layout">reflowable</meta>')
        logs = []
        process_files(str(self.root), log=logs.append)
        evidence = [msg for msg in logs if msg.startswith("[识别]")]
        self.assertEqual(len(evidence), 3)
        self.assertIn("固定宽高 100%", evidence[0])
        self.assertIn("保护原布局", evidence[0])
        self.assertIn("保留原书写方向", evidence[1])
        self.assertIn("多种语言声明", evidence[2])
        self.assertIn("置信度低", evidence[2])
        self.assertNotIn("山谷", "".join(evidence))
        self.assertEqual(self.direction(), "rtl")

    def test_language_evidence_distinguishes_conflict_refinement_and_no_data(self):
        for tag, text, conflict, detail in [
            ("zh", ZH * 10, False, "细化 zh"),
            ("zh-TW", ZH * 10, True, "按正文修正"),
            ("en", "<img/>", False, "样本不足"),
        ]:
            with self.subTest(tag=tag):
                self.make_book([text], languages=[tag])
                recognition = analyze_content(self.opf).language.recognition
                self.assertEqual(bool(recognition.conflicts), conflict)
                self.assertIn(detail, recognition.summary)

    def test_fixed_dimensions_metadata_and_spine_overrides(self):
        self.make_book([f"<p>{ZH}</p>"], head=FIXED)
        profile = detect_book_profile(self.opf)
        self.assertTrue(profile.preserve_layout)
        self.assertEqual(profile.layout_mode, "pre-paginated")
        self.assertTrue(ensure_original_resolution_meta(self.opf))
        self.assertIn('content="1066x1600"', Path(self.opf).read_text("utf-8"))
        for meta in ('<meta property="rendition:layout">pre-paginated</meta>', '<meta name="fixed-layout" content="true"/>'):
            self.make_book(['<img src="cover.png"/>'], head=RESPONSIVE, metadata=meta)
            self.assertTrue(detect_book_profile(self.opf).has_fixed_layout_metadata)
        self.make_book([f"<p>{ZH}</p>", f"<p>{ZH}</p>"], spine_properties="rendition:layout-pre-paginated")
        self.assertTrue(detect_book_profile(self.opf).preserve_layout)
        process_files(str(self.root))
        self.assertIn("rendition:layout-pre-paginated", Path(self.opf).read_text("utf-8"))

    def test_illustration_in_long_text_is_not_a_comic_page(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg"><image href="ill.png"/></svg>'
        self.make_book([f"<p>{ZH * 2}</p>{svg}"], head=RESPONSIVE)
        self.assertFalse(detect_book_profile(self.opf).preserve_layout)
        self.make_book([svg] * 5, head=FIXED)
        profile = detect_book_profile(self.opf)
        self.assertEqual(profile.layout_mode, "pre-paginated")
        self.assertTrue(profile.preserve_layout)

    def test_explicit_reflowable_and_raster_comics(self):
        self.make_book(['<img src="page.jpg"/>'] * 4, head=FIXED)
        self.assertEqual(detect_book_type(self.opf), "comic")
        self.assertTrue(detect_book_profile(self.opf).preserve_layout)
        self.make_book([f"<p>{ZH}</p>"], head=RESPONSIVE,
                       metadata='<meta property="rendition:layout">reflowable</meta>')
        process_files(str(self.root))
        self.assertEqual(detect_book_type(self.opf), "novel")
        self.assertEqual(detect_book_profile(self.opf).layout_mode, "reflowable")
        self.assertIn(">reflowable</meta>", Path(self.opf).read_text("utf-8"))

    def test_common_markup_damage_does_not_hide_vertical_css(self):
        self.make_book([f"<p>{ZH}&nbsp;</p>"], head=LINK, css={"main.css": VERTICAL})
        self.assertTrue(detect_book_profile(self.opf).has_vertical_writing)
        process_files(str(self.root))
        self.assertIn("horizontal-tb", (self.root / "Styles/main.css").read_text("utf-8"))

    def test_vertical_css_in_all_three_locations_uses_the_same_rules(self):
        for location in ("external", "head", "inline"):
            with self.subTest(location=location):
                body = f'<p style="writing-mode: vertical-lr !important;">{ZH}</p>' if location == "inline" else f"<p>{ZH}</p>"
                head = {"inline": "", "head": f"<style>{VERTICAL}</style>", "external": LINK}[location]
                css = {"main.css": VERTICAL} if location == "external" else {}
                self.make_book([body], head=head, css=css, rtl=True)
                self.assertTrue(detect_book_profile(self.opf).has_vertical_writing)
                logs = []
                process_files(str(self.root), log=logs.append)
                self.assertTrue(any("preserve-layout" in message for message in logs))
                text = (self.root / ("Styles/main.css" if css else "Text/0.xhtml")).read_text("utf-8")
                self.assertIn("horizontal-tb !important", text)
                self.assertEqual(self.direction(), "ltr")
                self.assertFalse(analyze_content(self.opf).has_vertical_writing)
                self.assertEqual(fix_vertical_writing_mode(self.opf), 0)

    def test_css_imports_are_local_resolved_once_and_cycle_safe(self):
        css = {"main.css": '@import url("sub%20file.css");',
               "sub file.css": '@import "main.css"; p { -WEBKIT-writing-mode: /*note*/ VERTICAL-RL; }'}
        self.make_book([ZH, ZH], head=LINK, css=css)
        self.assertTrue(detect_book_profile(self.opf).has_vertical_writing)
        self.assertEqual(fix_vertical_writing_mode(self.opf), 1)
        self.assertIn("/*note*/ horizontal-tb", (self.root / "Styles/sub file.css").read_text("utf-8"))

    def test_vertical_lookalikes_and_unused_styles_do_not_trigger_repair(self):
        css = ('/* writing-mode:vertical-rl; */ .vertical { writing-mode:horizontal-tb; } '
               'p::after {content:"writing-mode:vertical-lr;"} @supports (writing-mode:vertical-rl) {p{color:red}}')
        self.make_book([f'<p class="vertical-rl">{ZH}writing-mode:vertical-rl;</p>'],
                       head=LINK + f'<style>{css}</style>', css={"main.css": css, "unused.css": VERTICAL})
        self.assertFalse(detect_book_profile(self.opf).has_vertical_writing)
        self.assertEqual(fix_vertical_writing_mode(self.opf), 0)
        self.assertEqual((self.root / "Styles/main.css").read_text("utf-8"), css)
        self.assertEqual((self.root / "Styles/unused.css").read_text("utf-8"), VERTICAL)

    def test_explicit_vertical_metadata_is_removed_only_for_compatible_novels(self):
        for meta in ('<meta name="primary-writing-mode" content="vertical-rl"/>',
                     '<meta property="rendition:writing-mode">vertical-lr</meta>'):
            self.make_book([ZH], metadata=meta, rtl=True)
            self.assertTrue(detect_book_profile(self.opf).has_vertical_writing)
            process_files(str(self.root))
            self.assertNotIn("writing-mode", Path(self.opf).read_text("utf-8"))
            self.assertEqual(self.direction(), "ltr")

    def test_japanese_mixed_unknown_and_fixed_books_keep_writing_direction(self):
        for languages, tags, bodies, head in [
            (("ja-JP",), ["ja"], [JA], ""),
            (("zh-Hant", "ja"), ["zh-TW", "ja-JP"], [ZH, JA], ""),
            (("zh-CN",), ["zh-CN", "zh-CN"], [ZH, JA], ""),
            (("zh-CN",), ["zh-CN", "ja"], [ZH, "日本語"], ""),
            (("zh-CN",), ["zh-CN"], [ZH + JA], ""),
            (("zh-CN",), ["zh-CN"], [ZH + KO], ""),
            (("zh-CN",), ["zh-CN"], [f"<p>{ZH}</p><p>{JA * 3}</p>"], ""),
            ((), [""], ["一二三"], ""),
            (("ar",), ["ar"], ["ألف ليلة وليلة" * 20], ""),
            (("zh-CN",), ["zh-CN"], [ZH], FIXED),
        ]:
            with self.subTest(languages=languages, tags=tags, head=head, length=len(bodies[0])):
                self.make_book(bodies, languages=languages, tags=tags, head=head + LINK, rtl=True,
                               css={"main.css": VERTICAL}, metadata='<meta name="primary-writing-mode" content="vertical-rl"/>')
                logs = []
                process_files(str(self.root), log=logs.append)
                self.assertEqual(tuple(self.languages()), languages)
                self.assertEqual(self.direction(), "rtl")
                self.assertIn("vertical-rl", Path(self.opf).read_text("utf-8"))
                self.assertEqual((self.root / "Styles/main.css").read_text("utf-8"), VERTICAL)
                for i, tag in enumerate(tags):
                    self.assertEqual(self.page(i).get(XML_LANG, ""), tag)
                    self.assertEqual(self.page(i).get("lang", ""), tag)
                self.assertFalse(any("Downgraded vertical" in msg for msg in logs))

    def test_language_keeps_specific_tags_quotes_and_original_spelling(self):
        self.make_book([f"<p>{ZH}こんにちは、はじめまして。</p><q lang='ja'>{JA}</q>"
                        f"<ruby>谷<rt>{JA}</rt></ruby><script>{KO}</script>"],
                       languages=("zh-Hans-CN",), tags=["zh-CN"])
        self.assertFalse(fix_language_tags(self.opf))
        self.assertEqual(self.languages(), ["zh-Hans-CN"])
        self.assertEqual(self.page().get("lang"), "zh-CN")
        self.assertEqual(self.page().find(".//{*}q").get("lang"), "ja")

    def test_foreign_language_blocks_are_not_treated_as_quotations(self):
        for tag in ("p", "section"):
            with self.subTest(tag=tag):
                self.make_book([f'<p>{ZH}</p><{tag} xml:lang="ja" style="writing-mode: vertical-rl">{JA}</{tag}>'],
                               head=LINK, css={"main.css": VERTICAL}, rtl=True)
                process_files(str(self.root))
                self.assertEqual(self.direction(), "rtl")
                self.assertEqual(self.languages(), ["zh-CN"])
                self.assertEqual(self.page().xpath('//*[@xml:lang="ja"]/@style'), ["writing-mode: vertical-rl"])
                self.assertEqual((self.root / "Styles/main.css").read_text("utf-8"), VERTICAL)

    def test_language_fills_missing_dc_and_replaces_strongly_contradicted_defaults(self):
        for language, body in [("zh-CN", ZH), ("zh-TW", "這是個關於書裡的故事，我們在這裡看見春天。" * 10),
                               ("ja", JA), ("ko", KO)]:
            for original in ((), ("en",)):
                with self.subTest(language=language, original=original):
                    self.make_book([body], languages=original)
                    self.assertEqual(detect_language_from_book(self.opf), language)
                    self.assertTrue(fix_language_tags(self.opf))
                    self.assertEqual(self.languages(), [language])
                    self.assertEqual(self.page().get("lang"), language)
                    self.assertEqual(self.page().get(XML_LANG), language)
                    self.assertFalse(fix_language_tags(self.opf))

    def test_language_preserves_mixed_chapters_and_reports_conflict(self):
        self.make_book([ZH * 5, JA], languages=("zh-Hant",), tags=["zh-HK", "ja"])
        logs = []
        process_files(str(self.root), log=logs.append)
        self.assertEqual(self.languages(), ["zh-Hant"])
        self.assertEqual(self.page(0).get(XML_LANG), "zh-HK")
        self.assertEqual(self.page(1).get(XML_LANG), "ja")
        self.assertTrue(any("mixed" in msg.lower() for msg in logs), logs)

    def test_chinese_script_correction_needs_strong_consistent_evidence(self):
        traditional = "這是個關於書裡的故事，我們在這裡看見春天。" * 100
        self.make_book([traditional])
        self.assertTrue(fix_language_tags(self.opf))
        self.assertEqual(self.languages(), ["zh-TW"])
        self.assertEqual(self.page().get("lang"), "zh-TW")
        self.make_book([traditional, ZH], tags=["zh-TW", "zh-CN"])
        self.assertFalse(fix_language_tags(self.opf))
        self.assertEqual(self.languages(), ["zh-CN"])
        self.assertEqual(self.page().get("lang"), "zh-TW")
        self.make_book([traditional], languages=("zh-Hant-HK",))
        self.assertFalse(fix_language_tags(self.opf))
        self.assertEqual(self.page().get("lang"), "zh-Hant-HK")

    def test_small_imprint_and_empty_cover_do_not_outvote_chapters(self):
        self.make_book(["<img src='cover.png'/>", "ISBN Publisher and credit 2025 版权所有", ZH * 50],
                       languages=(), tags=["en", "zh-Hans", "zh-Hans"])
        self.assertTrue(fix_language_tags(self.opf))
        self.assertEqual(self.languages(), ["zh-Hans"])
        self.assertEqual(self.page(0).get(XML_LANG), "en")

    def test_supplement_and_inline_language_markup_are_not_flattened(self):
        self.make_book([f'<p lang="zh-TW">{ZH}</p>', JA], languages=(), tags=["zh-TW", "ja-JP"])
        tree = etree.parse(self.opf)
        tree.findall("{*}spine/{*}itemref")[-1].set("linear", "no")
        tree.write(self.opf, encoding="utf-8")
        self.assertTrue(fix_language_tags(self.opf))
        self.assertEqual(self.languages(), ["zh-TW"])
        self.assertEqual(self.page(1).get(XML_LANG), "ja-JP")
