"""LightNovel.fun parsing."""

from __future__ import annotations

import re
from html import escape
from urllib.parse import urljoin, urlsplit

from ...novel_html import fragment
from .client import BASE_URL, HOSTS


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
    doc = fragment(markup)
    links = {}
    for link in doc.xpath(".//a[@href]"):
        url = urljoin(referer, link.get("href").strip())
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.hostname and not (parts.username or parts.password):
            links.setdefault(url, " ".join(link.text_content().split()) or parts.hostname)
    return tuple((label, url) for url, label in links.items())


def _chapter_markup(data: dict) -> str:
    body = data.get("body_snapshot") or {}
    markup = body.get("body_html") or ""
    if markup.strip():
        return markup
    return "\n".join(f"<p>{escape(line)}</p>" for line in (body.get("body_text") or "").splitlines() if line.strip())
