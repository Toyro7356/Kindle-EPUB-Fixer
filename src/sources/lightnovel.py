"""LightNovel.fun source."""

from __future__ import annotations

import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from html import escape
from urllib.parse import urljoin, urlsplit

import lxml.html

from ..image_codec import image_size
from ..novel_build import missing_chapter_titles, read_novel_chapters, select_readable_chapters
from ..novel_html import fragment
from ..novel_source import NovelAsset, NovelBook, NovelChapter, NovelReadOptions
from ..utils import LogCallback
from .content import decode_data_image, lazy_image_source, _inner_html
from .transport import image_type
from .lightnovel_parts.models import (
    LightNovelVolume,
    LightNovelResourcePost,
    LightNovelPurchasePlan,
    _ChapterRef,
)
from .lightnovel_parts.client import (
    BASE_URL,
    HOSTS,
    AUTH_COOKIES,
    PAGE_SIZE,
    LightNovelClient,
)
from .lightnovel_parts.parsing import (
    _book_address,
    _is_locked,
    _access_requirement,
    _is_epub_resource,
    _coin_price,
    _resource_links,
    _chapter_markup,
)
from .lightnovel_parts.front_matter import (
    FRONT_MATTER_TITLE,
    SUMMARY_LABEL,
    SUMMARY_HEADING,
    FRONT_MATTER_END,
    _volume_summary,
    _front_matter_detection,
)
from .lightnovel_parts.purchase import LightNovelPurchases


class LightNovelSource(LightNovelPurchases):
    source_id = "lightnovel"
    display_name = "轻之国度"

    def __init__(self, client: LightNovelClient, log: LogCallback, *,
                 auto_purchase: bool = False, max_purchase_cost: int | None = None, approved_count: int | None = None) -> None:
        self.client = client
        self.log = log
        self.auto_purchase = auto_purchase
        self.max_purchase_cost = max_purchase_cost
        self.approved_count = approved_count

    def search(self, keyword: str, page: int = 1):
        raise ValueError("请使用轻之国度的书籍详情页地址。")

    def list_volumes(self, book_url: str) -> list[LightNovelVolume]:
        book_id, url = _book_address(book_url)
        entries = self.client.catalog("get-book-volumes", referer=url, book_id=book_id)
        volumes = [
            LightNovelVolume(
                str(entry["volume_id"]),
                str(entry.get("title") or entry.get("origin_title") or f"卷 {index}"),
                int(entry.get("chapter_count") or 0),
                str(entry.get("cover_url") or entry.get("cover") or ""),
                str(entry.get("summary") or entry.get("description") or entry.get("intro") or "").strip(),
            )
            for index, entry in enumerate(entries, 1)
        ]
        if not volumes:
            raise RuntimeError("轻之国度没有返回可导出的卷。")
        return volumes

    def read(self, book_url: str, options: NovelReadOptions) -> NovelBook:
        return self.read_books(book_url, options, split=False)[0]

    def inspect_catalog(self, book_url: str) -> tuple[list[LightNovelVolume], list[LightNovelResourcePost] | None]:
        book_id, url = _book_address(book_url)
        self.client.check_configured_session()
        details = self._book_details(book_id, url)
        volumes = self.list_volumes(url)
        if not _is_epub_resource(details):
            with ThreadPoolExecutor(max_workers=4) as pool:
                return list(pool.map(lambda volume: self._inspect_front_matter(book_id, url, volume), volumes)), None

        def inspect_volume(volume: LightNovelVolume) -> list[LightNovelResourcePost]:
            posts = []
            for chapter, entry in self._volume_chapters(book_id, url, volume.id):
                if self.client.security_key or not _is_locked(entry):
                    entry = self._chapter_details(book_id, chapter, timeout=12)
                if _is_locked(entry):
                    posts.append(LightNovelResourcePost(
                        volume.title, chapter.title, chapter.url, _access_requirement(entry),
                        _coin_price(entry), chapter_id=chapter.id,
                    ))
                else:
                    posts.append(LightNovelResourcePost(
                        volume.title, chapter.title, chapter.url, "open", links=_resource_links(entry, chapter.url),
                        chapter_id=chapter.id,
                    ))
            return posts

        with ThreadPoolExecutor(max_workers=4) as pool:
            posts = [post for group in pool.map(inspect_volume, volumes) for post in group]
        return volumes, posts

    def _inspect_front_matter(self, book_id: str, url: str, volume: LightNovelVolume) -> LightNovelVolume:
        try:
            data = self.client.read_api(
                "get-volume-chapters", referer=url, timeout=12, book_id=book_id, volume_id=volume.id,
                page=1, pageSize=1, page_size=1,
            )
            entries = data.get("list") or []
            if not entries:
                return volume
            chapter = self._chapter_ref(book_id, volume.id, entries[0], first=True)
            volume = replace(volume, first_chapter_title=chapter.title)
            if _front_matter_detection(chapter.title) == "title":
                return replace(volume, front_matter_detection="title")
            if _is_locked(entries[0]):
                return volume
            chapter_data = self._chapter_details(book_id, chapter, timeout=12)
            if _is_locked(chapter_data):
                return volume
            markup = _chapter_markup(chapter_data)
            if not markup:
                return volume
            wrapper = fragment(markup)
            detection = _front_matter_detection(chapter.title, _volume_summary(wrapper, chapter.title))
            return replace(volume, front_matter_detection=detection)
        except (OSError, RuntimeError, ValueError, lxml.etree.LxmlError) as error:
            self.log(f"无法检查「{volume.title}」的第一章：{error}")
            return volume

    def _selected_chapters(self, book_id: str, url: str, volumes: list[LightNovelVolume],
                           options: NovelReadOptions, split: bool) -> list[list[_ChapterRef]]:
        unknown = set(options.volume_ids) - {volume.id for volume in volumes}
        if unknown:
            raise ValueError("找不到所选卷，请重新读取卷目录：" + "、".join(sorted(unknown)))
        selected = [volume for volume in volumes if not options.volume_ids or volume.id in options.volume_ids]
        unknown_overrides = options.front_matter_overrides.keys() - {volume.id for volume in selected}
        if unknown_overrides:
            raise ValueError("卷首设置包含未选择的卷：" + "、".join(sorted(unknown_overrides)))
        refs_by_volume = {}
        for volume in selected:
            refs_by_volume[volume.id] = [chapter for chapter, _ in self._volume_chapters(book_id, url, volume.id)]
            if not refs_by_volume[volume.id]:
                raise RuntimeError(f"「{volume.title}」没有可导出的章节。")
        groups = [[volume] for volume in selected] if split else [selected]
        return [
            select_readable_chapters([ref for volume in group for ref in refs_by_volume[volume.id]], options)
            for group in groups
        ]

    def read_books(self, book_url: str, options: NovelReadOptions, *, split: bool) -> list[NovelBook]:
        return list(self.iter_books(book_url, options, split=split))

    def iter_books(self, book_url: str, options: NovelReadOptions, *, split: bool) -> Iterator[NovelBook]:
        book_id, url = _book_address(book_url)
        self.client.check_configured_session()
        details = self._book_details(book_id, url)
        if _is_epub_resource(details):
            raise RuntimeError("这是 EPUB 资源帖。请使用卷目录里的链接下载原文件，再在「修复」页处理。")
        volumes = self.list_volumes(url)
        selected = [volume for volume in volumes if not options.volume_ids or volume.id in options.volume_ids]
        metadata, book_cover_url = self._metadata(details)
        selected_groups = self._selected_chapters(book_id, url, volumes, options, split)
        if self.auto_purchase:
            self._purchase(book_id, [ref for group in selected_groups for ref in group])

        covers = {}

        def get_cover(cover_url: str) -> NovelAsset | None:
            if cover_url and cover_url not in covers:
                covers[cover_url] = self._load_image(cover_url, "cover", url)
            return covers.get(cover_url)

        def fetch(chapter: _ChapterRef, timeout: float) -> tuple[str, dict]:
            return "", self._chapter_details(book_id, chapter, timeout=timeout)

        volume_details: dict[str, tuple[NovelAsset | None, list[str]]] = {}

        def prepare(_markup: str, data: dict, chapter: _ChapterRef, index: int, assets: list[NovelAsset]):
            if _is_locked(data):
                if not self.client.security_key:
                    raise RuntimeError(f"「{chapter.title}」需要登录查看，请在应用内打开轻之国度网页登录。")
                requirement = _access_requirement(data)
                if requirement == "coin":
                    raise RuntimeError(f"「{chapter.title}」需要轻币解锁，请在原站确认该章节的阅读权限。")
                if requirement == "brave":
                    raise RuntimeError(f"「{chapter.title}」限勇者账户阅读，请在原站确认权限。")
                raise RuntimeError(f"「{chapter.title}」的访问受限，请在原站确认阅读权限。")
            markup = _chapter_markup(data)
            if not markup:
                raise RuntimeError(f"轻之国度没有返回「{chapter.title}」的正文。")
            wrapper = fragment(markup)
            for node in wrapper.xpath(".//script|.//style|.//iframe|.//form|.//object|.//embed|.//link"):
                node.drop_tree()
            override = options.front_matter_overrides.get(chapter.volume_id)
            summary = _volume_summary(wrapper, chapter.title) if chapter.is_first_in_volume and override is not False else []
            is_front_matter = chapter.is_first_in_volume and (
                override if override is not None else _front_matter_detection(chapter.title, summary) in ("title", "summary")
            )
            cover = None
            portrait_cover = None
            explicit_cover = None
            for image_index, node in enumerate(wrapper.xpath(".//img"), 1):
                src = lazy_image_source(node)
                asset = self._load_image(src, f"chapter-{index:04d}-{image_index:03d}", chapter.url) if src else None
                if asset is None:
                    node.drop_tree()
                    continue
                if is_front_matter:
                    cover = cover or asset
                    if re.search(r"封面|表紙|\bcover\b", " ".join(node.get(attr, "") for attr in ("alt", "title", "class")), re.I):
                        explicit_cover = explicit_cover or asset
                    if portrait_cover is None:
                        width, height = image_size(asset.data)
                        if height > width:
                            portrait_cover = asset
                assets.append(asset)
                node.set("src", f"asset:{asset.id}")
                for attr in ("srcset", "data-srcset", "data-src", "data-original", "data-lazy-src"):
                    node.attrib.pop(attr, None)
            if is_front_matter:
                volume_details[chapter.volume_id] = (explicit_cover or portrait_cover or cover, summary)
            return _inner_html(wrapper), ()

        groups = [[volume] for volume in selected] if split else [selected]
        for group, refs in zip(groups, selected_groups, strict=True):
            volume_details.clear()
            assets: list[NovelAsset] = []
            chapters = read_novel_chapters(refs, assets, fetch, prepare, self.log, options)
            missing = missing_chapter_titles(refs, chapters)
            if missing:
                raise RuntimeError("部分章节未能读取，已停止导出：" + "、".join(missing))

            if len(group) > 1:
                sections = []
                previous_volume = ""
                titles = {volume.id: volume.title for volume in group}
                for ref, chapter in zip(refs, chapters):
                    if ref.volume_id != previous_volume:
                        sections.append(NovelChapter(title=titles[ref.volume_id], is_volume=True))
                        previous_volume = ref.volume_id
                    sections.append(chapter)
                chapters = sections

            volume = group[0] if len(group) == 1 else None
            title = metadata["title"]
            identifier = ""
            if volume is not None and len(volumes) > 1:
                title = f"{title} - {volume.title}"
                identifier = f"{url}#volume-{volume.id}"
                if sum(item.title.casefold() == volume.title.casefold() for item in volumes) > 1:
                    title = f"{title} ({volume.id})"
            elif len(selected) != len(volumes):
                identifier = f"{url}#volumes-" + "-".join(item.id for item in group)
            exported_volumes = {ref.volume_id for ref in refs}
            included = [item for item in group if item.id in exported_volumes]
            first_volume = included[0]
            first_cover, _ = volume_details.get(first_volume.id, (None, []))
            cover = first_cover or get_cover(first_volume.cover_url) or get_cover(book_cover_url)

            descriptions: list[str] = []
            intro_parts: list[str] = []
            for item in included:
                _, summary = volume_details.get(item.id, (None, []))
                summary = summary or item.description.splitlines()
                if not summary:
                    continue
                if len(included) > 1:
                    descriptions.append(item.title)
                    intro_parts.append(f"<h2>{escape(item.title)}</h2>")
                descriptions.append("\n".join(summary))
                intro_parts.extend(f"<p>{escape(line)}</p>" for line in summary if line.strip())

            if not descriptions:
                description = metadata["description"]
                intro_parts.extend(f"<p>{escape(line)}</p>" for line in description.splitlines() if line.strip())
            else:
                description = "\n\n".join(descriptions)
            yield NovelBook(
                **{**metadata, "title": title, "description": description, "intro_html": "\n".join(intro_parts)},
                source_url=url, identifier=identifier,
                cover=cover, assets=assets, chapters=chapters,
            )
            del assets, chapters, cover, first_cover
            if split:
                covers.clear()

    def _book_details(self, book_id: str, url: str) -> dict:
        return self.client.read_api("get-book-detail", referer=url, book_id=book_id, with_volumes=0)

    def _volume_chapters(self, book_id: str, url: str, volume_id: str) -> list[tuple[_ChapterRef, dict]]:
        entries = self.client.catalog("get-volume-chapters", referer=url, book_id=book_id, volume_id=volume_id)
        return [
            (self._chapter_ref(book_id, volume_id, entry, first=index == 0), entry)
            for index, entry in enumerate(entries)
        ]

    @staticmethod
    def _chapter_ref(book_id: str, volume_id: str, entry: dict, *, first: bool) -> _ChapterRef:
        chapter_id = str(entry["chapter_id"])
        return _ChapterRef(
            chapter_id, volume_id, str(entry["title"]),
            f"{BASE_URL}/cn/reader/{book_id}/{chapter_id}", is_first_in_volume=first,
        )

    def _chapter_details(self, book_id: str, chapter: _ChapterRef, *, timeout: float) -> dict:
        return self.client.read_api(
            "get-chapter-detail", referer=chapter.url, timeout=timeout, book_id=book_id,
            chapter_id=chapter.id, with_render_preview=0, with_reader_metadata=0,
        )

    def _metadata(self, data: dict) -> tuple[dict, str]:
        title = str(data.get("title") or "").strip()
        if not title:
            raise RuntimeError("轻之国度的书籍详情缺少书名。")
        status = ""
        if data.get("is_completed") in (1, "1", True):
            status = "完结"
        elif data.get("serial_status") == "serializing":
            status = "连载中"
        return {
            "title": title,
            "author": str(data.get("author_name") or "").strip(),
            "description": str(data.get("summary") or data.get("summary_short") or "").strip(),
            "status": status,
            "subjects": tuple(tag for tag in (data.get("tags") or []) if isinstance(tag, str)),
        }, str(data.get("cover_url") or "")

    def _load_image(self, source: str, asset_id: str, referer: str) -> NovelAsset | None:
        try:
            if source.startswith("data:"):
                data, _, _ = decode_data_image(source) or (b"", "", "")
            else:
                data = self.client.request(urljoin(referer, source), referer=referer)
            suffix, media_type = image_type(data)
        except (OSError, KeyError, ValueError, RuntimeError, SyntaxError) as exc:
            self.log(f"[Warning] Image download failed: {urlsplit(source).hostname or 'inline'} ({type(exc).__name__})")
            return None
        return NovelAsset(asset_id, f"{asset_id}{suffix}", data, media_type)
