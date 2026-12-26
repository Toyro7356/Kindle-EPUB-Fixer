"""HTML parsers for ESJZone pages."""

from __future__ import annotations

import html as html_lib
from collections import Counter
from collections.abc import Callable
from hashlib import sha256
from urllib.parse import urlsplit

import lxml.etree as etree

from ...novel_catalog import Folder
from .html_utils import (
    _detail_value,
    _first_attr,
    _first_text,
    _has_chapter_content,
    _has_class,
    _inner_html,
    _text,
)
from .models import EsjzoneBookInfo, EsjzoneChapterRef, EsjzoneSearchResult


def parse_search_results(
    doc: etree._Element,
    resolve_url: Callable[[str], str],
) -> list[EsjzoneSearchResult]:
    cards = doc.xpath(
        "//div[contains(concat(' ', normalize-space(@class), ' '), ' product-item ')]"
        "|//div[contains(concat(' ', normalize-space(@class), ' '), ' card ')]"
        "[.//a[contains(@href, '/detail/')]]"
    )
    results: list[EsjzoneSearchResult] = []
    seen: set[str] = set()
    for card in cards:
        href = _first_attr(card, ".//a[contains(@href, '/detail/')][1]/@href")
        if not href:
            continue
        url = resolve_url(href)
        if url in seen:
            continue
        seen.add(url)

        title = _first_text(card, ".//*[contains(concat(' ', normalize-space(@class), ' '), ' product-title ')]//a/text()")
        if not title:
            title = _first_text(card, ".//*[contains(concat(' ', normalize-space(@class), ' '), ' card-title ')]//a/text()")
        if not title:
            title = _first_text(card, ".//a[contains(@href, '/detail/')][1]/text()")

        author = _first_text(card, ".//*[contains(concat(' ', normalize-space(@class), ' '), ' card-author ')]//a/text()")
        latest = _first_text(card, ".//*[contains(concat(' ', normalize-space(@class), ' '), ' card-ep ')]//text()")
        if not latest:
            latest = _first_text(card, ".//*[contains(concat(' ', normalize-space(@class), ' '), ' book-ep ')]//a/text()")
        summary = _first_text(card, ".//*[contains(concat(' ', normalize-space(@class), ' '), ' book-ep ')]//text()")
        cover = _first_attr(card, ".//img/@data-src") or _first_attr(card, ".//img/@src")
        if "empty" in cover:
            cover = ""
        results.append(
            EsjzoneSearchResult(
                title=title,
                author=author,
                url=url,
                cover_url=resolve_url(cover) if cover else "",
                latest_chapter=latest,
                summary=summary,
            )
        )
    return results


def parse_book_info(
    doc: etree._Element,
    book_url: str,
    resolve_url: Callable[[str], str],
) -> EsjzoneBookInfo:
    title = _first_text(
        doc,
        "//*[contains(concat(' ', normalize-space(@class), ' '), ' book-detail ')]"
        "/descendant-or-self::*[self::h1 or self::h2]",
    )
    title_basis = "ESJZone 书籍详情区"
    title_conflicts = ()
    if not title:
        title = _first_text(doc, "//h2") or _first_text(doc, "//h1")
        title_basis = "页面通用标题"
        title_conflicts = ("缺少书籍详情区标题，可能包含站点名称",)
    author = _detail_value(doc, "作者")
    cover = _first_attr(doc, "//div[contains(@class, 'col-md-3')]//img[1]/@src")
    if "empty" in cover:
        cover = ""

    tags = [
        _text(item.text_content())
        for item in doc.xpath("//section[contains(@class, 'm-t-20')]//a[contains(@class, 'tag')]")
        if _text(item.text_content())
    ]
    desc = doc.xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' description ')]")
    description = _text(desc[0].text_content()) if desc else ""
    intro_parts: list[str] = []
    if tags:
        intro_parts.append("<p>" + html_lib.escape("🏷️" + " / ".join(tags)) + "</p>")
    if desc:
        intro_parts.append(_inner_html(desc[0]))

    kind = _detail_value(doc, "类型", "類型")
    word_count = _first_text(doc, "//*[contains(concat(' ', normalize-space(@class), ' '), ' icon-file-text ')]/parent::*//text()")

    chapters = parse_chapters(doc, resolve_url)
    latest = next((chapter.title for chapter in reversed(chapters) if not chapter.is_volume), "")
    if not latest:
        latest = _first_text(doc, "//*[@id='chapterList']//a[last()]/text()")

    return EsjzoneBookInfo(
        title=title or "ESJZone Book",
        author=author or "未知作者",
        url=book_url,
        cover_url=resolve_url(cover) if cover else "",
        intro_html="\n".join(part for part in intro_parts if part),
        description=description,
        tags=tuple(tags),
        kind=kind,
        word_count=word_count,
        latest_chapter=latest,
        chapters=chapters,
        title_basis=title_basis,
        title_conflicts=title_conflicts,
    )


def parse_chapters(
    doc: etree._Element,
    resolve_url: Callable[[str], str],
) -> list[EsjzoneChapterRef]:
    chapters: list[EsjzoneChapterRef] = []
    seen_urls: set[str] = set()
    occurrences = Counter()

    def heading(node, parents: tuple[Folder, ...]) -> tuple[Folder, ...]:
        title = _text(node.get("data-title") or node.text_content())
        if not title:
            return parents
        parent_id = parents[-1].id if parents else ""
        # ESJZone headings often have no ID. Keep IDs stable when unrelated sections move.
        key = (parent_id, title)
        occurrences[key] += 1
        digest = sha256(f"{parent_id}/{title}/{occurrences[key]}".encode()).hexdigest()[:16]
        folder = Folder(f"esj-{digest}", title, parent_id, f"目录 {node.tag} 标题")
        return (*parents, folder)

    def add(link, parents):
        title = _text(link.get("data-title") or link.text_content())
        href = (link.get("href") or "").strip()
        if not title or not href or href.startswith("#") or _has_class(link.get("class", ""), "non"):
            return
        url = resolve_url(href)
        if not url or url in seen_urls:
            return
        seen_urls.add(url)
        key = parents[-1].id if parents else ""
        chapter_id = urlsplit(url).path.rsplit("/", 1)[-1].removesuffix(".html")
        chapters.append(EsjzoneChapterRef(title, url, id=chapter_id, volume_id=key, parent_id=key,
                                          folders=parents))

    def visit(container, parents=()):
        current = parents
        for node in container:
            if not isinstance(node.tag, str):
                continue
            tag = node.tag.lower()
            if tag == "details":
                # A summary owns only its details subtree. Restore the outer heading afterwards.
                visit(node, current)
            elif tag == "summary":
                current = heading(node, parents)
                if container.tag == "details":
                    parents = current
            elif (tag == "p" or _has_class(node.get("class", ""), "non")) and not node.xpath(
                    ".//a[@href and not(contains(concat(' ', normalize-space(@class), ' '), ' non '))]"):
                current = heading(node, parents)
            elif tag == "a":
                add(node, current)
            elif tag not in {"style", "script", "template"}:
                visit(node, current)

    for section in doc.xpath("//*[@id='chapterList']"):
        visit(section)
    if not chapters:
        for link in doc.xpath("//a[contains(@href, '.html') and contains(@href, '/forum/')]"
                              "[not(ancestor::summary)]"):
            add(link, ())
    return chapters


def extract_chapter_html(doc: etree._Element) -> str:
    content_nodes = doc.xpath(
        "//div[contains(concat(' ', normalize-space(@class), ' '), ' forum-content ') "
        "and contains(concat(' ', normalize-space(@class), ' '), ' mt-3 ')]"
        "|//div[contains(concat(' ', normalize-space(@class), ' '), ' d_post_content ') "
        "and contains(concat(' ', normalize-space(@class), ' '), ' j_d_post_content ')]"
    )
    if not content_nodes:
        content_nodes = doc.xpath(
            "//*[self::div or self::article or self::main]"
            "[contains(concat(' ', normalize-space(@class), ' '), ' forum-content ')]"
        )
    if not content_nodes:
        raise RuntimeError("ESJZone chapter content was not found")
    if not _has_chapter_content(content_nodes[0]):
        raise RuntimeError("ESJZone chapter content is empty")
    return _inner_html(content_nodes[0])
