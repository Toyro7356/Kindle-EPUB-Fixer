"""HTML parsers for authenticated Masiro pages."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import lxml.etree as etree

from ...novel_catalog import Folder
from ..content import _inner_html, _text
from .models import MasiroBookInfo, MasiroChapterRef, MasiroPaymentInfo


def _first_text(root: etree._Element, xpath: str) -> str:
    for value in root.xpath(xpath):
        text = _text(value.text_content() if isinstance(value, etree._Element) else value)
        if text:
            return text
    return ""


def _first_attr(root: etree._Element, xpath: str) -> str:
    for value in root.xpath(xpath):
        text = _text(value)
        if text:
            return text
    return ""


def _clean_labeled_value(value: str, *labels: str) -> str:
    text = _text(value)
    for label in labels:
        text = re.sub(rf"^\s*{re.escape(label)}\s*[:：]?\s*", "", text)
    return text.strip(" :：")


def _cost_value(value: object) -> int:
    match = re.search(r"\d+", _text(value))
    return int(match.group(0)) if match else 0


def _looks_like_login(doc: etree._Element) -> bool:
    return bool(
        doc.xpath("//form[contains(@action, '/auth/login') or contains(@action, '/login')]")
        or doc.xpath("//input[@type='password']")
        or "登录" in _first_text(doc, "//title/text()")
    )


def parse_book_info(
    doc: etree._Element,
    book_url: str,
    resolve_url: Callable[[str], str],
) -> MasiroBookInfo:
    title = _first_text(doc, "//*[contains(concat(' ', normalize-space(@class), ' '), ' n-h ')]//*[contains(concat(' ', normalize-space(@class), ' '), ' novel-title ')][1]")
    if not title:
        if _looks_like_login(doc):
            raise RuntimeError("Masiro login is required. Refresh the Cookie from the web login window.")
        raise RuntimeError("Masiro book details were not found; the page may be blocked or unavailable")

    author = _first_text(doc, "//*[contains(concat(' ', normalize-space(@class), ' '), ' n-detail ')]//*[contains(concat(' ', normalize-space(@class), ' '), ' author ')]//a[1]")
    translators = tuple(
        dict.fromkeys(
            text
            for item in doc.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' n-translator ')]//a")
            if (text := _text(item.text_content()))
        )
    )
    cover = _first_attr(doc, "//*[contains(concat(' ', normalize-space(@class), ' '), ' n-h ')]//img[contains(concat(' ', normalize-space(@class), ' '), ' img-thumbnail ')][1]/@src")
    tags = [
        _text(item.text_content())
        for item in doc.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' tags ')]//*[contains(concat(' ', normalize-space(@class), ' '), ' label ')]")
        if _text(item.text_content())
    ]
    status = _clean_labeled_value(
        _first_text(doc, "//*[contains(concat(' ', normalize-space(@class), ' '), ' n-status ')]"),
        "状态",
    )
    brief = doc.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' n-h ')]//*[contains(concat(' ', normalize-space(@class), ' '), ' brief ')][1]")
    intro_html = _inner_html(brief[0]) if brief else ""
    description = _text(brief[0].text_content()) if brief else ""
    word_count = _clean_labeled_value(
        _first_text(doc, "//*[contains(concat(' ', normalize-space(@class), ' '), ' n-chapters ')]"),
        "字数",
    )
    latest = _first_text(doc, "//*[contains(concat(' ', normalize-space(@class), ' '), ' n-update ')]//a[contains(@href, 'novelReading')][1]")
    chapters = parse_chapters(doc, resolve_url)
    balance_match = re.search(r"金币\s*[:：]\s*(\d+)", _text(doc.text_content()))

    return MasiroBookInfo(
        title=title,
        author=author or "未知作者",
        translators=translators,
        url=book_url,
        cover_url=resolve_url(cover) if cover else "",
        intro_html=intro_html,
        description=description,
        tags=tuple(tags),
        status=status,
        kind=" / ".join([item for item in [status, *tags] if item]),
        word_count=word_count,
        latest_chapter=latest or (chapters[-1].title if chapters else ""),
        chapters=chapters,
        account_balance=int(balance_match.group(1)) if balance_match else None,
    )


def parse_chapters(
    doc: etree._Element,
    resolve_url: Callable[[str], str],
) -> list[MasiroChapterRef]:
    embedded = _parse_chapter_json(doc, resolve_url)
    by_id = {ref.id: ref for ref in embedded}
    chapters = []
    seen_ids = set()
    lists = doc.xpath("//ul[contains(concat(' ', normalize-space(@class), ' '), ' episode-ul ')]")
    headings = defaultdict(int)
    for group in lists:
        title = _text(group.get("data-title") or group.get("data-volume-title"))
        sibling = group.getprevious()
        if not title and sibling is not None:
            classes = set(sibling.get("class", "").split())
            if classes.intersection({"episode-title", "episode-h", "volume-title", "chapter-title", "folder-title"}):
                title = _text(sibling.text_content())
        folders = ()
        if title:
            headings[title] += 1
            digest = sha256(f"{title}/{headings[title]}".encode()).hexdigest()[:16]
            folders = (Folder(f"html-{digest}", title, basis="章节列表标题"),)
        for link in group.xpath(".//a[contains(@href, 'novelReading?cid=')]"):
            url = resolve_url(link.get("href") or "")
            key = parse_qs(urlsplit(url).query).get("cid", [""])[0]
            if not key.isdecimal() or key in seen_ids:
                continue
            box = ".//*[contains(concat(' ', normalize-space(@class), ' '), ' episode-box ')]"
            title = _first_text(link, box + "/span[1]") or _first_text(link, ".//li[1]")
            if not title:
                continue
            seen_ids.add(key)
            # The visible page reflects the current account's access. JSON supplies hierarchy only.
            cost = _cost_value(_first_text(link, box + "/small[1]"))
            ref = by_id.get(key)
            path = ref.folders if ref and ref.folders else folders
            volume_id = path[-1].id if path else ""
            conflict = ref.conflict if ref else ""
            if ref and ref.folders and folders and folders[-1].title != ref.folders[-1].title:
                conflict = "页面与目录卷名不同，按章节 ID 对应的文件夹分卷"
            chapters.append(MasiroChapterRef(title, url, cost, id=key, volume_id=volume_id,
                                             parent_id=ref.parent_id if ref else volume_id,
                                             folders=path, conflict=conflict))
    return chapters or embedded


def _parse_chapter_json(
    doc: etree._Element,
    resolve_url: Callable[[str], str],
) -> list[MasiroChapterRef]:
    folders = _read_json_script(doc, "f-chapters-json")
    entries = _read_json_script(doc, "chapters-json")
    if not isinstance(entries, list):
        return []

    def source_id(value):
        return str(value).strip() if type(value) in (int, str) else ""

    index = {}
    ambiguous = set()
    for raw in folders if isinstance(folders, list) else ():
        if not isinstance(raw, dict) or not (key := source_id(raw.get("id"))):
            continue
        if not re.fullmatch(r"[\w.-]{1,128}", key) or key == "_ungrouped":
            continue
        parent = source_id(raw.get("parent_id"))
        folder = Folder(key, _text(raw.get("title") or raw.get("name")), parent, "真白萌目录文件夹")
        if key in index and index[key] != folder:
            ambiguous.add(key)
        index[key] = folder

    def resolve_path(parent):
        parents, seen = [], set()
        while parent and (parent != "0" or parent in index):
            if parent in seen or parent in ambiguous or len(seen) >= 32:
                return (), "卷目录存在循环、重复或过深的层级，相关章节已平铺"
            seen.add(parent)
            folder = index.get(parent)
            if not folder or not folder.title:
                return tuple(reversed(parents)), "部分父卷缺失或没有名称，仅保留可确认的层级"
            parents.append(folder)
            parent = folder.parent_id
        return tuple(reversed(parents)), ""

    paths = {key: resolve_path(key) for key in index}
    ordered = defaultdict(list)
    seen_ids = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        chapter_id = source_id(entry.get("id"))
        title = _text(entry.get("title"))
        if not chapter_id.isdecimal() or chapter_id in seen_ids or not title:
            continue
        seen_ids.add(chapter_id)
        parent = source_id(entry.get("parent_id"))
        path, conflict = paths[parent] if parent in paths else resolve_path(parent)
        ordered[parent if parent in index else ""].append(MasiroChapterRef(
            title, resolve_url(f"/admin/novelReading?cid={chapter_id}"), _cost_value(entry.get("cost")),
            id=chapter_id, parent_id=parent, volume_id=path[-1].id if path else "",
            folders=path, conflict=conflict,
        ))
    return [ref for key in (*index, "") for ref in ordered.get(key, ())]


def _read_json_script(doc: etree._Element, script_id: str):
    nodes = doc.xpath(f"//script[@id='{script_id}']")
    if not nodes:
        return []
    payload = nodes[0].text or ""
    try:
        return json.loads(payload)
    except (TypeError, ValueError):
        return []


def parse_payment_info(doc: etree._Element) -> MasiroPaymentInfo | None:
    cost = _cost_value(_first_attr(doc, "//input[contains(concat(' ', normalize-space(@class), ' '), ' cost ')]/@value"))
    payment_type = _cost_value(_first_attr(doc, "//input[contains(concat(' ', normalize-space(@class), ' '), ' type ')]/@value"))
    object_id = _cost_value(_first_attr(doc, "//input[contains(concat(' ', normalize-space(@class), ' '), ' object_id ')]/@value"))
    csrf_token = _first_attr(
        doc,
        "//input[contains(concat(' ', normalize-space(@class), ' '), ' csrf ')]/@value"
        "|//meta[@name='csrf-token']/@content",
    )
    if cost <= 0 or payment_type <= 0 or object_id <= 0 or not csrf_token:
        return None
    return MasiroPaymentInfo(
        cost=cost,
        payment_type=payment_type,
        object_id=object_id,
        csrf_token=csrf_token,
    )


def extract_chapter_html(doc: etree._Element) -> str:
    content = doc.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' nvl-content ')][1]")
    if content:
        return _inner_html(content[0])
    if _looks_like_login(doc):
        raise RuntimeError("Masiro login expired while reading a chapter")
    page_text = _text(doc.text_content())
    if any(marker in page_text for marker in ("购买", "金币不足", "权限不足", "等级不足", "无法阅读")):
        raise RuntimeError("Masiro chapter is not accessible to the current account")
    raise RuntimeError("Masiro chapter content was not found")
