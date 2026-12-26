"""Extract a passive chapter or catalogue. This module performs no I/O."""

from __future__ import annotations

import base64
from dataclasses import replace
import json
import re
from urllib.parse import urljoin, urlsplit

from lxml import etree, html

from src.esjzone_font import extract_esjzone_font
from src.novel_html import fragment
from src.novel_catalog import CatalogChapter, Folder, NovelCatalog, NovelVolume
from src.novel_epub import book_filename
from src.novel_source import NovelAsset, NovelBook, NovelChapter, NovelReadOptions
from src.sources.content import lazy_image_source
from src.sources.esjzone import parser as esj
from src.sources.masiro import parser as masiro


def clean(text):
    return " ".join((text or "").split())


def first(doc, path):
    for value in doc.xpath(path):
        text = clean(value if isinstance(value, str) else value.text_content())
        if text:
            return text[:200]
    return ""


def catalogue(doc, source, base):
    def resolve(href):
        return urljoin(base, href)

    if source == "esjzone":
        info = esj.parse_book_info(doc, base, resolve)
    elif source == "masiro":
        info = masiro.parse_book_info(doc, base, resolve)
    else:
        raise ValueError("无法识别该作品目录。")
    chapters = []
    for ref in info.chapters:
        url = urlsplit(ref.url)
        origin = urlsplit(base)
        if url.scheme != "https" or url.netloc != origin.netloc:
            continue
        chapters.append(replace(ref, title=clean(ref.title)[:200]))
    if not chapters:
        raise ValueError("没有可读取的目录，请检查登录状态，或导入已保存的章节网页。")
    if len(chapters) > 10000:
        raise ValueError("作品目录过长，请分批导入章节网页。")
    directory = NovelCatalog.from_info(info, chapters)
    return {**directory.preview(include_urls=True), "author": clean(info.author)[:200], "cover": info.cover_url}


def web_catalog(data):
    """The browser supplies only passive catalog fields, never login or payment details."""
    if len(data["volumes"]) > 10000:
        raise ValueError("卷目录过长，请分批导入。")
    volumes = [
        NovelVolume(str(item["id"]), (item["title"] or "").strip() or "未命名卷", item["chapter_count"],
                    parent_id=item.get("parent_id", ""),
                    ancestors=tuple(Folder(**parent) for parent in item.get("ancestors", [])),
                    ungrouped=item.get("ungrouped", False))
        for item in data["volumes"]
    ]
    directory = NovelCatalog(data["title"], volumes)
    directory.selected_volumes(NovelReadOptions())
    return directory


def web_plan(data):
    """Describe each output using the shared selection, labels and navigation tree."""
    directory = web_catalog(data)
    chapters = data["volume_ids"]
    if not 1 <= len(chapters) <= 1000:
        raise ValueError("请选择 1 至 1,000 章。")
    refs = tuple(CatalogChapter("", str(i), volume_id=key) for i, key in enumerate(chapters))
    options = NovelReadOptions(volume_ids=tuple(dict.fromkeys(chapters)), title_override=data["title"],
                               volume_title_overrides=data.get("labels", {}))
    plans = []
    used = set()
    for part in replace(directory, chapters=refs).plan(options, data.get("split", False)):
        outline = part.apply(NovelBook(part.title, "", "", chapters=[
            NovelChapter("", source_url=ref.url, volume_id=ref.volume_id) for ref in part.chapters
        ]))
        rows, headings = [], []
        depth = 0
        for entry in outline.chapters:
            if entry.is_volume:
                headings.append("#" * (entry.nav_depth + 2) + " " + clean(entry.title))
                depth = entry.nav_depth + 1
                continue
            if depth > (entry.nav_depth or 0):
                depth = entry.nav_depth or 0
                headings.append("#" * (depth + 2))
            rows.append({"index": int(entry.source_url), "headings": headings})
            headings = []
        plans.append({"title": outline.title, "volume_label": outline.volume_label,
                      "filename": book_filename(outline, used), "rows": rows})
    return {"plans": plans}


_SKIP = {"script", "style", "link", "meta", "head", "iframe", "form", "object", "embed", "noscript",
         "header", "nav", "footer", "button", "textarea", "input", "select", "aside", "svg", "canvas", "rt", "rp"}
_BREAK = {"br", "hr", "div", "p", "section", "article", "blockquote", "li", "tr", "pre", "figure", "figcaption",
          "h1", "h2", "h3", "h4", "h5", "h6"}
_JUNK = {"advert", "ads", "ad", "comments", "pagination", "toolbar", "breadcrumb", "share", "chapter-nav", "menu"}


def blocks(root):
    result = []
    lines = []

    def flush():
        text = clean("".join(lines))
        if text:
            result.append(text)
        lines.clear()

    def visit(node):
        tag = node.tag
        if not isinstance(tag, str) or tag in _SKIP or "hidden" in node.attrib:
            return
        if (node.get("aria-hidden") == "true" or _JUNK.intersection(node.get("class", "").split())
                or re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", node.get("style", ""), re.I)):
            return
        if tag == "img":
            flush()
            ref = lazy_image_source(node)
            if ref:
                result.append({"image": ref})
            return
        if tag in _BREAK:
            flush()
        if node.text:
            lines.append(node.text)
        for child in node:
            visit(child)
            if child.tail:
                lines.append(child.tail)
            if len(result) > 50000:
                raise ValueError("单章段落过多，请拆分后再转制。")
        if tag in _BREAK:
            flush()

    visit(root)
    flush()
    return result


def parse(markup, source="local", base="", mode="chapter", fallback=""):
    if not markup.strip():
        raise ValueError("网页里没有正文。")
    if len(markup.encode("utf-8")) > 8 * 1024**2:
        raise ValueError("单个网页超过 8 MiB，请分批处理。")
    font = None
    if source == "lightnovel":
        root = fragment(markup)
        title, author = fallback, ""
    else:
        doc = html.document_fromstring(markup.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8", no_network=True))
        if mode == "catalog":
            return catalogue(doc, source, base)
        title = first(doc, "//h1") or first(doc, "//*[@class='chapter-title' or @class='nvl-title']") or first(doc, "//title")
        author = first(doc, "//meta[@name='author']/@content")
        if source == "esjzone" or (source == "local" and doc.xpath("//*[contains(@class,'forum-content')]")):
            root = fragment(esj.extract_chapter_html(doc))
            try:
                embedded = extract_esjzone_font(doc)
            except Exception as exc:
                raise ValueError("该章专用字体无法读取，请用桌面客户端核对。") from exc
            if embedded:
                if len(embedded.data) > 4 * 1024**2:
                    raise ValueError("该章字体超过 4 MiB，请使用桌面客户端。")
                font = {"id": embedded.asset_id, "type": embedded.media_type,
                        "data": base64.b64encode(embedded.data).decode("ascii")}
        elif source == "masiro" or (source == "local" and doc.xpath("//*[contains(@class,'nvl-content')]")):
            root = fragment(masiro.extract_chapter_html(doc))
        else:
            candidates = doc.xpath("//*[@id='chapter-content' or @id='content' or @id='chapterContent' or "
                                   "contains(concat(' ',normalize-space(@class),' '),' chapter-content ') or "
                                   "contains(concat(' ',normalize-space(@class),' '),' reader-content ')]")
            roots = candidates or doc.xpath("//article") or doc.xpath("//main") or doc.xpath("//body")
            if not roots or doc.xpath("//input[@type='password']") and not candidates:
                raise ValueError("未找到正文，请打开可阅读的章节后再保存。")
            root = max(roots, key=lambda item: len(item.text_content()))
    title = clean(fallback or title or "正文")[:200]
    content = blocks(root)
    if content and content[0] == title:
        content.pop(0)
    if not content:
        raise ValueError("未找到章节正文，请核对阅读权限或改用保存的章节网页。")
    return {"title": title, "author": author, "blocks": content, "font": font}


def apply_fonts(book, fonts):
    """Carry the reader's embedded typeface only into its corresponding chapters."""
    chapters = list(book.chapters)
    readable = [i for i, chapter in enumerate(chapters) if not chapter.is_volume]
    assets = list(book.assets)
    total = 0
    for font in fonts:
        key = font["id"]
        if not re.fullmatch(r"esjzone-font-[a-f0-9]{12}", key) or font["type"] not in ("font/otf", "font/ttf"):
            raise ValueError("章节字体信息无效。")
        data = base64.b64decode(font["data"], validate=True)
        total += len(data)
        if total > 16 * 1024**2:
            raise ValueError("章节字体合计超过 16 MiB，请分批转制。")
        assets.append(NovelAsset(key, key + "." + font["type"].split("/")[1], data, font["type"], "font"))
        css = (f'@font-face {{font-family: "{key}"; src: url("asset:{key}");}}'
               f'.esj-text, .esj-text p {{font-family: "{key}", serif;}}')
        for number in font["chapters"]:
            index = readable[number]
            chapter = chapters[index]
            chapters[index] = replace(chapter, head_css=(css,),
                                      content_html=f'<div class="esj-text">{chapter.content_html}</div>')
    return replace(book, chapters=chapters, assets=assets)


def parse_json(request):
    try:
        data = json.loads(request)
        if data.get("mode") == "light_catalog":
            result = web_catalog(data).preview()
        elif data.get("mode") == "plan":
            result = web_plan(data)
        else:
            result = parse(**data)
    except (RuntimeError, etree.ParserError, etree.XMLSyntaxError):
        result = {"error": "未找到可读内容，请核对登录状态和阅读权限，或导入保存的章节网页。"}
    except ValueError as exc:
        result = {"error": str(exc)}
    return json.dumps(result, ensure_ascii=False)
