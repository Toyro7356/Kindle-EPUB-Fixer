"""Read a bounded, passive preview from a local EPUB without extracting files."""

import base64
from io import BytesIO
import json
import posixpath
from urllib.parse import unquote
from zipfile import ZipFile

from lxml import etree
from PIL import Image

MIB = 1024**2
MAX_BLOCKS = 5000


def _path(owner, href):
    ref = unquote((href or "").split("#")[0].split("?")[0])
    if not ref or ref.startswith("/") or ":" in ref or "\\" in ref or "\0" in ref:
        return ""
    path = posixpath.normpath(posixpath.join(posixpath.dirname(owner), ref))
    return "" if path == ".." or path.startswith("../") else path


def _xml(book, name, limit=2 * MIB):
    if book.getinfo(name).file_size > limit:
        raise ValueError("文档过大，无法预览。")
    return etree.fromstring(book.read(name), etree.XMLParser(
        resolve_entities=False, load_dtd=False, no_network=True, recover=True))


def _text(node):
    return "" if node is None else " ".join("".join(node.itertext()).split())[:200]


def _package(book):
    container = _xml(book, "META-INF/container.xml")
    package = container.find(".//{*}rootfile").get("full-path")
    opf = _xml(book, package)
    manifest = {item.get("id"): _path(package, item.get("href"))
                for item in opf.findall("{*}manifest/{*}item") if item.get("id")}
    return opf, manifest


def _image(book, name, thumbnail=False):
    try:
        if not name or book.getinfo(name).file_size > (2 if thumbnail else 8) * MIB:
            return None
        with Image.open(BytesIO(book.read(name)), formats=("PNG", "JPEG", "GIF", "WEBP")) as picture:
            if picture.width * picture.height > (4 if thumbnail else 16) * 1_000_000:
                return None
            picture.thumbnail((112, 156) if thumbnail else (1080, 1440))
            data = BytesIO()
            picture.convert("RGB").save(data, "JPEG", quality=82)
            return "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode("ascii")
    except (KeyError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def describe(filename):
    with ZipFile(filename) as book:
        opf, manifest = _package(book)
        cover = next((item.get("id") for item in opf.findall("{*}manifest/{*}item")
                      if "cover-image" in item.get("properties", "").split()), None)
        if not cover:
            meta = opf.find('{*}metadata/{*}meta[@name="cover"]')
            cover = meta.get("content") if meta is not None else None
        return {
            "title": _text(opf.find("{*}metadata/{*}title")),
            "author": _text(opf.find("{*}metadata/{*}creator")),
            "thumbnail": _image(book, manifest.get(cover), True),
        }


def _headings(book, opf, manifest):
    titles = {}
    for item in opf.findall("{*}manifest/{*}item"):
        nav = "nav" in item.get("properties", "").split()
        if not nav and item.get("media-type") != "application/x-dtbncx+xml":
            continue
        owner = manifest.get(item.get("id"))
        try:
            root = _xml(book, owner)
        except (KeyError, ValueError, etree.XMLSyntaxError):
            continue
        if root is None:
            continue
        if nav:
            for link in root.findall(".//{*}a"):
                titles.setdefault(_path(owner, link.get("href")), _text(link))
        else:
            for point in root.findall(".//{*}navPoint"):
                content = point.find("{*}content")
                if content is not None:
                    titles.setdefault(_path(owner, content.get("src")), _text(point.find("{*}navLabel")))
        if titles:
            break
    return titles


def _blocks(book, page, manifest):
    """Allow only plain text and re-encoded images. Never return book markup or URLs."""
    root = _xml(book, page, 4 * MIB)
    body = root.find(".//{*}body")
    parts, lines = [], []
    image_budget = 4 * MIB
    image_count = 0

    def flush():
        text = "".join(lines).strip()
        if text:
            parts.append({"text": text})
        lines.clear()

    def visit(node):
        nonlocal image_budget, image_count
        if not isinstance(node.tag, str):
            return
        tag = etree.QName(node).localname.lower()
        if tag in {"head", "script", "style", "iframe", "object", "embed", "form", "noscript"}:
            return
        if tag in {"image", "img"}:
            flush()
            ref = node.get("src") or node.get("href") or node.get("{http://www.w3.org/1999/xlink}href")
            name = _path(page, ref)
            image = None
            if name and name in manifest and image_budget > 0 and image_count < 12:
                image_count += 1
                image = _image(book, name)
            if image and len(image) <= image_budget:
                parts.append({"image": image})
                image_budget -= len(image)
            else:
                parts.append({"text": "〔图片未预览〕"})
            return
        block = tag in {"p", "div", "br", "li", "section", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}
        if block:
            flush()
        if node.text:
            lines.append(node.text)
        for child in node:
            if len(parts) >= MAX_BLOCKS:
                return
            visit(child)
            if child.tail:
                lines.append(child.tail)
        if block:
            flush()

    visit(body if body is not None else root)
    flush()
    if len(parts) >= MAX_BLOCKS:
        parts.append({"text": "〔章节较长，请下载后查看完整内容〕"})
    return parts


def read_page(filename, index):
    with ZipFile(filename) as book:
        opf, manifest = _package(book)
        pages = [manifest.get(item.get("idref")) for item in opf.findall("{*}spine/{*}itemref")]
        if not pages or len(pages) > 4096 or not 0 <= index < len(pages):
            raise ValueError("没有可预览的章节。")
        result = {"index": index}
        if index == 0:
            labels = _headings(book, opf, manifest)
            result["titles"] = [labels.get(page) or ("封面" if "cover" in (page or "").lower()
                                else f"第 {i} 节") for i, page in enumerate(pages, 1)]
        try:
            result["blocks"] = _blocks(book, pages[index], set(manifest.values()))
        except (KeyError, ValueError, AttributeError, OSError, etree.XMLSyntaxError):
            result["blocks"] = [{"text": "此章节无法预览，请下载后用阅读器查看。"}]
        return result


def metadata():
    # A missing thumbnail or unusual package must never discard a repaired book.
    try:
        return json.dumps(describe("/book/output.epub"), ensure_ascii=False)
    except Exception:
        return "{}"


def preview(index):
    return json.dumps(read_page("/input/input.epub", index), ensure_ascii=False)
