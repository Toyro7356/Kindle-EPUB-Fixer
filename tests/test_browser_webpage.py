import base64
import json
import unittest

from src.local_book import local_book
from tests.test_font_repair import tiny_font, web_font
from web.webpage import apply_fonts, parse, parse_json


class WebPageTests(unittest.TestCase):
    def test_esj_catalogue_order_and_exclusions(self):
        markup = """
          <div class="book-detail"><h2>山谷</h2></div><ul class="book-detail"><li>作者：林</li></ul>
          <div id="chapterList">
            <a href="/forum/4/2.html" data-title="开场">1</a>
            <a href="/forum/4/2.html">重复</a>
            <a href="https://example.invalid/other">外部</a>
            <a href="/forum/4/3.html">结束</a>
          </div>"""
        info = parse(markup, "esjzone", "https://www.esjzone.cc/detail/4.html", "catalog")
        self.assertEqual((info["title"], info["author"]), ("山谷", "林"))
        self.assertEqual([c["title"] for c in info["chapters"]], ["开场", "结束"])

    def test_masiro_json_and_locked_page(self):
        markup = """<div class="n-h"><div class="novel-title">星空</div></div>
          <script id="chapters-json" type="application/json">
          [{"id": 5, "title": "星光", "cost": 4}]</script>"""
        data = parse(markup, "masiro", "https://masiro.me/admin/novelView?novel_id=7", "catalog")
        self.assertEqual(data["chapters"], [
            {"title": "星光", "cost": 4, "url": "https://masiro.me/admin/novelReading?cid=5"}])
        response = parse_json(json.dumps({"source": "masiro", "markup": "<p>权限不足</p>"}))
        self.assertIn("error", json.loads(response))

    def test_plain_html_does_not_run_scripts_or_include_boilerplate(self):
        page = parse("""<html><head><meta name="author" content="甲"></head><body>
          <nav>菜单</nav><article><h1>秋</h1><p>山<em>雨</em>。<br>树影。</p>
          <script>ignored</script><p hidden>ignored</p><form>ignored</form>
          <a href="https://example.invalid/">文字</a>
          <img data-src="a.png" src="blank.png"><iframe src="https://example.invalid/"></iframe>
          <footer>尾栏</footer></article></body></html>""")
        self.assertEqual((page["title"], page["author"]), ("秋", "甲"))
        self.assertEqual(page["blocks"], ["山雨。", "树影。", "文字", {"image": "a.png"}])

    def test_light_fragment_and_empty_body(self):
        result = parse("<section><p>青石</p><p>流水</p></section>", "lightnovel", fallback="一")
        self.assertEqual(result["blocks"], ["青石", "流水"])
        with self.assertRaises(ValueError):
            parse("<script>only script</script>", "lightnovel")

    def test_esj_font_is_scoped_to_its_chapter(self):
        data = base64.b64encode(web_font(tiny_font(), "woff2")).decode("ascii")
        chapter = parse('<style>@font-face{font-family: Test;src:url(data:font/woff2;base64,' +
                        data + ')}</style><div class="forum-content"><p>中文</p></div>', "esjzone")
        font = chapter["font"]
        self.assertEqual(font["type"], "font/ttf")
        original = local_book("书", "林", "# 甲\n中文\n# 乙\n其他")
        result = apply_fonts(original, [{**font, "chapters": [0]}])
        self.assertEqual(len(result.assets), 1)
        self.assertIn(font["id"], result.chapters[0].head_css[0])
        self.assertEqual(result.chapters[1], original.chapters[1])
