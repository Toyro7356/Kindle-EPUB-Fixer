"""LightNovel.fun catalog, metadata and reader integration."""

from __future__ import annotations

import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html import escape
from urllib.error import HTTPError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import lxml.html
from PIL import Image

from ..novel_build import read_novel_chapters, select_readable_chapters
from ..novel_source import NovelAsset, NovelBook, NovelChapter, NovelReadOptions
from ..utils import LogCallback
from .esjzone.assets import _decode_data_image, _image_source
from .esjzone.html_utils import _inner_html


BASE_URL = "https://www.lightnovel.fun"
HOSTS = {"www.lightnovel.fun", "lightnovel.fun"}
AUTH_COOKIES = ("lk_security_key", "security_key", "lkSecurityKey", "pc_security_key")
PAGE_SIZE = 50


class _HttpsRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.data is not None or urlsplit(newurl).scheme != "https":
            raise RuntimeError("轻之国度请求返回了意外的重定向。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class LightNovelClient:
    def __init__(self, cookie: str = "", user_agent: str = "") -> None:
        cookie = re.sub(r"[\r\n\t\ufeff\u200b]", "", cookie).strip().removeprefix("Cookie:")
        self.cookie = "; ".join(part.strip() for part in cookie.split(";") if "=" in part)
        cookies = dict(part.split("=", 1) for part in self.cookie.split("; ") if part)
        self.security_key = next((unquote(cookies[name]) for name in AUTH_COOKIES if cookies.get(name)), "")
        self.user_agent = user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/138.0 Safari/537.36"
        self._opener = build_opener(_HttpsRedirectHandler)

    def request(self, url: str, *, referer: str = "", timeout: float = 20, payload: dict | None = None) -> bytes:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("轻之国度资源需要使用 HTTPS 地址。")
        headers = {"User-Agent": self.user_agent, "Accept-Language": "zh-CN,zh;q=0.9"}
        if referer:
            headers["Referer"] = referer
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers.update({"Content-Type": "application/json", "Accept": "application/json", "Origin": BASE_URL})
        request = Request(url, body, headers)
        if self.cookie and parts.netloc in HOSTS:
            request.add_unredirected_header("Cookie", self.cookie)
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return response.read()
        except HTTPError as exc:
            with exc:
                if exc.code in (401, 403):
                    raise RuntimeError(f"请求被拒绝（HTTP {exc.code}），请检查访问权限或刷新轻之国度登录。") from exc
                raise RuntimeError(f"轻之国度请求失败（HTTP {exc.code}）。") from exc

    def _post_api(self, route: str, *, referer: str, timeout: float, payload: dict, require_data: bool = True):
        url = f"{BASE_URL}/api/pc-proxy/api/{route}"
        response = json.loads(self.request(url, referer=referer, timeout=timeout, payload=payload))
        if response.get("code") != 0 or (require_data and not isinstance(response.get("data"), dict)):
            raise RuntimeError(f"轻之国度接口 {route.rsplit('/', 1)[-1]} 返回错误（{response.get('code', '未知')}）。")
        return response.get("data")

    def session(self) -> dict:
        if not self.security_key:
            return {}
        return self._post_api(
            "bff/auth-session-v1", referer=BASE_URL + "/", timeout=12,
            payload={"security_key": self.security_key},
        )

    def verify_session(self) -> bool:
        data = self.session()
        return data.get("logged_in") in (1, "1", True)

    def unlock_chapter(self, chapter: _ChapterRef) -> None:
        if not self.security_key:
            raise RuntimeError("请先登录轻之国度。")
        self._post_api(
            "new-content-read/unlock-chapter", referer=chapter.url, timeout=20,
            payload={"security_key": self.security_key, "chapter_id": chapter.id},
            require_data=False,
        )

    def check_configured_session(self) -> None:
        if self.cookie and not self.verify_session():
            raise RuntimeError("轻之国度登录已失效或 Cookie 缺少会话信息，请在应用内重新登录。")

    def read_api(self, operation: str, *, referer: str, timeout: float = 20, **payload) -> dict:
        if self.security_key:
            payload["security_key"] = self.security_key
        return self._post_api(f"new-content-read/{operation}", referer=referer, timeout=timeout, payload=payload)

    def catalog(self, operation: str, *, referer: str, **payload) -> list[dict]:
        items = []
        page = 1
        while True:
            data = self.read_api(operation, referer=referer, page=page, pageSize=PAGE_SIZE, page_size=PAGE_SIZE, **payload)
            entries = data.get("list")
            if not isinstance(entries, list):
                raise RuntimeError("轻之国度返回了无效的目录。")
            items.extend(entries)
            if page >= data.get("pagination", {}).get("page_count", 1):
                return items
            if not entries:
                raise RuntimeError("轻之国度目录分页缺少条目。")
            page += 1


@dataclass(frozen=True)
class LightNovelVolume:
    id: str
    title: str
    chapter_count: int
    cover_url: str


@dataclass(frozen=True)
class LightNovelResourcePost:
    volume_title: str
    chapter_title: str
    reader_url: str
    access: str
    coin_price: int = 0
    links: tuple[tuple[str, str], ...] = ()
    chapter_id: str = ""


@dataclass(frozen=True)
class LightNovelPurchasePlan:
    chapter_count: int
    total_cost: int
    account_balance: int | None
    logged_in: bool


@dataclass(frozen=True)
class _ChapterRef:
    id: str
    volume_id: str
    title: str
    url: str
    is_volume: bool = False


def _book_address(book_url: str) -> tuple[str, str]:
    parts = urlsplit(book_url.strip())
    match = re.fullmatch(r"/(?:cn/)?book/([0-9]+)/?", parts.path)
    if parts.scheme not in ("https", "http") or parts.netloc.lower() not in HOSTS or not match:
        raise ValueError("请输入正确的轻之国度书籍详情页地址。")
    book_id = match[1]
    return book_id, f"{BASE_URL}/cn/book/{book_id}"


def _is_locked(data: dict) -> bool:
    return data.get("locked") in (1, "1", True) or data.get("unlocked") in (0, "0", False)


def _access_requirement(data: dict) -> str:
    if data.get("brave_required") in (1, "1", True) and data.get("brave_allowed") in (0, "0", False):
        return "brave"
    if data.get("access_type") == "coin":
        return "coin"
    if data.get("access_type") == "brave" or data.get("brave_required") in (1, "1", True):
        return "brave"
    return "restricted"


def _is_epub_resource(data: dict) -> bool:
    return (data.get("work_type") or {}).get("code") == "epub"


def _coin_price(data: dict) -> int:
    price = int(data.get("coin_price") or 0)
    if price < 0:
        raise RuntimeError("轻之国度返回了无效的轻币价格。")
    return price


def _resource_links(data: dict, referer: str) -> tuple[tuple[str, str], ...]:
    markup = (data.get("body_snapshot") or {}).get("body_html")
    if not markup:
        return ()
    doc = lxml.html.fragment_fromstring(markup, create_parent="div")
    links = {}
    for link in doc.xpath(".//a[@href]"):
        url = urljoin(referer, link.get("href").strip())
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.hostname and not (parts.username or parts.password):
            links.setdefault(url, " ".join(link.text_content().split()) or parts.hostname)
    return tuple((label, url) for url, label in links.items())


class LightNovelSource:
    source_id = "lightnovel"
    display_name = "轻之国度"

    def __init__(self, client: LightNovelClient, log: LogCallback, *,
                 auto_purchase: bool = False, max_purchase_cost: int | None = None) -> None:
        self.client = client
        self.log = log
        self.auto_purchase = auto_purchase
        self.max_purchase_cost = max_purchase_cost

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
            return volumes, None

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

    def _selected_chapters(self, book_id: str, url: str, volumes: list[LightNovelVolume],
                           options: NovelReadOptions, split: bool) -> list[list[_ChapterRef]]:
        unknown = set(options.volume_ids) - {volume.id for volume in volumes}
        if unknown:
            raise ValueError("找不到所选卷，请重新读取卷目录：" + "、".join(sorted(unknown)))
        selected = [volume for volume in volumes if not options.volume_ids or volume.id in options.volume_ids]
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

    def _purchase_targets(self, book_id: str, refs: list[_ChapterRef]) -> list[tuple[_ChapterRef, int]]:
        refs = list({chapter.id: chapter for chapter in refs}.values())
        def inspect(chapter: _ChapterRef):
            data = self._chapter_details(book_id, chapter, timeout=20)
            if not _is_locked(data):
                return None
            requirement = _access_requirement(data)
            if requirement != "coin":
                raise RuntimeError(f"「{chapter.title}」需要其他阅读权限，请在原站确认。")
            price = _coin_price(data)
            if price == 0:
                raise RuntimeError(f"「{chapter.title}」没有返回可确认的轻币价格。")
            return chapter, price

        with ThreadPoolExecutor(max_workers=4) as pool:
            return [target for target in pool.map(inspect, refs) if target is not None]

    def _session_plan(self, targets: list[tuple[_ChapterRef, int]]) -> LightNovelPurchasePlan:
        data = self.client.session()
        logged_in = data.get("logged_in") in (1, "1", True)
        user = data.get("user") or {}
        balance = user.get("balance")
        fields = [user, balance] if isinstance(balance, dict) else [user]
        amount = next((field[name] for field in fields for name in ("coin", "light_coin", "lightCoin")
                       if field.get(name) is not None), None)
        return LightNovelPurchasePlan(
            len(targets), sum(price for _, price in targets),
            int(amount) if amount is not None else None, logged_in,
        )

    def _resource_refs(self, book_id: str, url: str, volumes: list[LightNovelVolume],
                       chapter_ids: tuple[str, ...]) -> list[_ChapterRef]:
        if not chapter_ids:
            raise ValueError("请先选择要解锁的 EPUB 资源。")
        refs = [chapter for volume in volumes for chapter, _ in self._volume_chapters(book_id, url, volume.id)
                if chapter.id in chapter_ids]
        if set(chapter_ids) != {chapter.id for chapter in refs}:
            raise ValueError("所选资源已变化，请重新读取目录。")
        return refs

    def preview_purchase(self, book_url: str, options: NovelReadOptions,
                         *, split: bool = False, resource_ids: tuple[str, ...] = ()) -> LightNovelPurchasePlan:
        book_id, url = _book_address(book_url)
        self.client.check_configured_session()
        volumes = self.list_volumes(url)
        if resource_ids:
            if not _is_epub_resource(self._book_details(book_id, url)):
                raise ValueError("当前作品不属于 EPUB 资源帖。")
            refs = self._resource_refs(book_id, url, volumes, resource_ids)
        else:
            refs = [ref for group in self._selected_chapters(book_id, url, volumes, options, split) for ref in group]
        return self._session_plan(self._purchase_targets(book_id, refs))

    def _purchase(self, book_id: str, refs: list[_ChapterRef]) -> None:
        if not self.auto_purchase or self.max_purchase_cost is None or self.max_purchase_cost < 0:
            raise RuntimeError("请先确认本次解锁金额。")
        targets = self._purchase_targets(book_id, refs)
        plan = self._session_plan(targets)
        if not targets:
            return
        if not plan.logged_in:
            raise RuntimeError("请先登录轻之国度再解锁。")
        if plan.total_cost > self.max_purchase_cost:
            raise RuntimeError("轻币价格已变化，请重新确认解锁金额。")
        if plan.account_balance is not None and plan.total_cost > plan.account_balance:
            raise RuntimeError("轻币余额不足，请在原站确认余额。")
        spent = 0
        for chapter, quoted_price in targets:
            current = self._chapter_details(book_id, chapter, timeout=20)
            if not _is_locked(current):
                continue
            price = _coin_price(current)
            if _access_requirement(current) != "coin" or price != quoted_price or spent + price > self.max_purchase_cost:
                raise RuntimeError("章节权限或价格已变化，请重新确认解锁金额。")
            try:
                self.client.unlock_chapter(chapter)
            except Exception as error:
                raise RuntimeError(f"「{chapter.title}」解锁请求未确认。请刷新目录检查结果后重试。") from error
            unlocked = self._chapter_details(book_id, chapter, timeout=20)
            if _is_locked(unlocked):
                raise RuntimeError(f"「{chapter.title}」解锁结果未确认，请刷新目录后检查。")
            spent += price
            self.log(f"已解锁「{chapter.title}」（{price} 轻币）")

    def unlock_resources(self, book_url: str, chapter_ids: tuple[str, ...]):
        book_id, url = _book_address(book_url)
        self.client.check_configured_session()
        if not _is_epub_resource(self._book_details(book_id, url)):
            raise ValueError("当前作品不属于 EPUB 资源帖。")
        volumes = self.list_volumes(url)
        refs = self._resource_refs(book_id, url, volumes, chapter_ids)
        self._purchase(book_id, refs)
        return self.inspect_catalog(url)

    def read_books(self, book_url: str, options: NovelReadOptions, *, split: bool) -> list[NovelBook]:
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
            body = data.get("body_snapshot") or {}
            markup = body.get("body_html")
            if not markup or not markup.strip():
                plain = body.get("body_text") or ""
                markup = "\n".join(f"<p>{escape(line)}</p>" for line in plain.splitlines() if line.strip())
            if not markup:
                raise RuntimeError(f"轻之国度没有返回「{chapter.title}」的正文。")
            wrapper = lxml.html.fragment_fromstring(markup, create_parent="div")
            for node in wrapper.xpath(".//script|.//style|.//iframe|.//form|.//object|.//embed|.//link"):
                node.drop_tree()
            for image_index, node in enumerate(wrapper.xpath(".//img"), 1):
                src = _image_source(node)
                asset = self._load_image(src, f"chapter-{index:04d}-{image_index:03d}", chapter.url) if src else None
                if asset is None:
                    node.drop_tree()
                    continue
                assets.append(asset)
                node.set("src", f"asset:{asset.id}")
                for attr in ("srcset", "data-srcset", "data-src", "data-original", "data-lazy-src"):
                    node.attrib.pop(attr, None)
            return _inner_html(wrapper), ()

        books = []
        groups = [[volume] for volume in selected] if split else [selected]
        for group, refs in zip(groups, selected_groups, strict=True):
            assets: list[NovelAsset] = []
            chapters = read_novel_chapters(refs, assets, fetch, prepare, self.log, options)
            if len(chapters) != len(refs):
                fetched_urls = {chapter.source_url for chapter in chapters}
                missing = [ref.title for ref in refs if ref.url not in fetched_urls]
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
            cover = (get_cover(volume.cover_url) if volume else None) or get_cover(book_cover_url)
            books.append(NovelBook(
                **{**metadata, "title": title}, source_url=url, identifier=identifier,
                cover=cover, assets=assets, chapters=chapters,
            ))
        return books

    def _book_details(self, book_id: str, url: str) -> dict:
        return self.client.read_api("get-book-detail", referer=url, book_id=book_id, with_volumes=0)

    def _volume_chapters(self, book_id: str, url: str, volume_id: str) -> list[tuple[_ChapterRef, dict]]:
        entries = self.client.catalog("get-volume-chapters", referer=url, book_id=book_id, volume_id=volume_id)
        return [
            (_ChapterRef(
                str(entry["chapter_id"]), volume_id, str(entry["title"]),
                f"{BASE_URL}/cn/reader/{book_id}/{entry['chapter_id']}",
            ), entry)
            for entry in entries
        ]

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
                data, _, _ = _decode_data_image(source) or (b"", "", "")
            else:
                data = self.client.request(urljoin(referer, source), referer=referer)
            with Image.open(io.BytesIO(data)) as image:
                image_format = image.format
                image.verify()
            suffix, media_type = {
                "JPEG": (".jpg", "image/jpeg"), "PNG": (".png", "image/png"),
                "GIF": (".gif", "image/gif"), "WEBP": (".webp", "image/webp"),
            }[image_format]
        except (OSError, KeyError, ValueError, RuntimeError, SyntaxError) as exc:
            self.log(f"[Warning] Image download failed: {urlsplit(source).hostname or 'inline'} ({type(exc).__name__})")
            return None
        return NovelAsset(asset_id, f"{asset_id}{suffix}", data, media_type)
