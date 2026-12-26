"""Direct Kindle-friendly EPUB conversion for normalized web novel data."""

from __future__ import annotations

import html as html_lib
import io
import ntpath
import os
import posixpath
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from typing import Optional

import lxml.etree as etree
from .image_codec import first_frame_jpeg, is_animated_gif

from .epub_io import resource_compression
from .task_context import work_root
from .epub_validator import ValidationIssue, report_validation, validate_epub
from .novel_html import fragment
from .novel_source import NovelAsset, NovelBook, NovelChapter
from .utils import LogCallback, _default_log


@dataclass(frozen=True)
class EpubConversionOptions:
    output_path: Optional[str] = None
    output_dir: Optional[str] = None
    validate_output: bool = True


@dataclass
class _NavEntry:
    title: str
    href: str
    chapters: list[_NavEntry] = field(default_factory=list)


def _filename_text(value: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]+', "_", value).strip(" .")


def _safe_filename(value: str, default: str = "book", *, tail: str = "") -> str:
    sanitized = _filename_text(value)
    if len(sanitized) > 120 and tail and sanitized.endswith(tail) and len(tail) < 120:
        sanitized = sanitized[:120 - len(tail)].rstrip(" .") + tail
    # Android and browser storage use a 255-byte component limit, including .epub.
    if len(sanitized.encode()) > 250:
        suffix = tail if tail and sanitized.endswith(tail) and len(tail.encode()) < 246 else ""
        prefix = sanitized.encode()[:250 - len(suffix.encode())].decode(errors="ignore")
        sanitized = prefix.rstrip(" .") + suffix
    name = sanitized[:120].rstrip(" .") or default
    return f"_{name}" if ntpath.isreserved(name) else name


def _fit_stem(stem: str, tail: str, room: int, encoding: str) -> str:
    encoded = stem.encode(encoding)
    if len(encoded) <= room:
        return stem
    if not stem.endswith(tail) or len(tail.encode(encoding)) >= room:
        tail = ""
    head = encoded[:max(0, room - len(tail.encode(encoding)))].decode(encoding, errors="ignore").rstrip(" .")
    if not head:
        raise ValueError("输出目录过长，请选择更短的路径")
    return head + tail


def _numbered_epub(path: Path, number: int, tail: str = "", *, portable: bool = False) -> Path:
    suffix = ".epub" if number == 1 else f" ({number}).epub"
    stem = _fit_stem(path.stem, tail, 255 - len(suffix), "utf-8")
    if os.name == "nt" and not portable:
        prefix = str(path.absolute().parent / suffix)
        stem = _fit_stem(stem, tail, 518 - len(prefix.encode("utf-16-le")), "utf-16-le")
    if ntpath.isreserved(stem):
        stem = "_" + stem[1:]
    return path.with_name(stem + suffix)


def _volume_tail(book: NovelBook) -> str:
    label = _filename_text(book.volume_label)
    return f" {label}" if label else ""


def book_filename(book: NovelBook, used: set[str] | None = None) -> str:
    """Reserve browser download names using the same suffix and byte limits as files on disk."""
    tail = _volume_tail(book)
    path = Path(_safe_filename(book.title, tail=tail) + ".epub")
    if used is None:
        return path.name
    for number in count(1):
        name = _numbered_epub(path, number, tail, portable=True).name
        if name.casefold() not in used:
            used.add(name.casefold())
            return name


def _slug(value: str, default: str = "item") -> str:
    sanitized = re.sub(r"[^0-9A-Za-z._-]+", "-", value).strip("-._")
    return sanitized[:80] or default


def _book_uuid(url: str) -> str:
    seed = url or f"urn:kindle-epub-fixer:{uuid.uuid4()}"
    return "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def _media_type_for_path(path: str) -> str:
    suffix = Path(path).suffix.lower()
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".otf": "font/otf",
        ".ttf": "font/ttf",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
    }.get(suffix, "application/octet-stream")


def _asset_href(asset: NovelAsset) -> str:
    filename = _safe_filename(asset.filename, asset.id)
    if asset.kind == "font":
        return f"Fonts/{filename}"
    return f"Images/{filename}"


def _relative_href(owner_href: str, target_href: str) -> str:
    owner_dir = posixpath.dirname(owner_href) or "."
    return posixpath.relpath(target_href, owner_dir)


_XML_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_XML_TEXT_RE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ufffe\uffff]"
)


def _clean_xml_text(value: str | None) -> str | None:
    if value is None:
        return None
    return _XML_TEXT_RE.sub("", value)


def _xml_escape(value: object) -> str:
    cleaned = _clean_xml_text(str(value or "")) or ""
    return html_lib.escape(cleaned)


def _is_safe_xml_name(name: str) -> bool:
    return bool(name and ":" not in name and _XML_NAME_RE.match(name))


def _sanitize_xhtml_fragment(wrapper: etree._Element) -> None:
    for element in wrapper.iter():
        if not isinstance(element.tag, str):
            continue

        if not _is_safe_xml_name(element.tag):
            element.tag = "span"

        element.text = _clean_xml_text(element.text)
        element.tail = _clean_xml_text(element.tail)

        for attr, value in list(element.attrib.items()):
            if not _is_safe_xml_name(attr):
                element.attrib.pop(attr, None)
                continue
            cleaned = _clean_xml_text(value)
            if cleaned is None:
                element.attrib.pop(attr, None)
            else:
                element.set(attr, cleaned)


def _inner_xml(element: etree._Element) -> str:
    chunks: list[str] = []
    if element.text:
        chunks.append(html_lib.escape(element.text))
    for child in element:
        chunks.append(etree.tostring(child, encoding="unicode", method="xml"))
    return "".join(chunks).strip()


def _normalise_image_asset(asset: NovelAsset) -> NovelAsset:
    suffix = Path(asset.filename).suffix.lower()
    needs_conversion = asset.media_type == "image/webp" or suffix == ".webp"
    if not needs_conversion and (asset.media_type == "image/gif" or suffix == ".gif"):
        try:
            needs_conversion = is_animated_gif(asset.data)
        except Exception:
            needs_conversion = False
    if not needs_conversion:
        return asset

    stem = Path(asset.filename).stem or asset.id
    return NovelAsset(
        id=asset.id,
        filename=f"{stem}.jpg",
        data=first_frame_jpeg(asset.data),
        media_type="image/jpeg",
    )


@contextmanager
def _temporary_work_dir():
    temp_root = work_root()
    temp_root.mkdir(parents=True, exist_ok=True)
    temp_dir = temp_root / f"novel-epub-{uuid.uuid4().hex}"
    temp_dir.mkdir()
    try:
        yield temp_dir
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


class KindleNovelEpubConverter:
    def __init__(self, log: LogCallback = _default_log, *, on_validation=None, check_active=None) -> None:
        self.log = log
        self.on_validation = on_validation
        self.check_active = check_active

    def convert(self, book: NovelBook, options: EpubConversionOptions) -> str:
        content_chapters = [chapter for chapter in book.chapters if not chapter.is_volume]
        if not content_chapters:
            raise RuntimeError("No readable chapters were provided by the source reader")
        for missing_title in book.missing_chapters:
            self.log(f"[Validation Error] Missing chapter: {missing_title}")

        output_path = self.resolve_output_path(book, options)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with _temporary_work_dir() as temp_dir:
            root = temp_dir / "epub"
            self._write_epub_tree(book, root)
            explicit = options.output_path and Path(options.output_path) == output_path
            if explicit:
                with tempfile.NamedTemporaryFile(dir=output_path.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                try:
                    self._zip_epub(root, temporary)
                    temporary.replace(output_path)
                finally:
                    temporary.unlink(missing_ok=True)
            else:
                # Reserve the actual destination atomically, including other batches.
                for number in count(1):
                    candidate = _numbered_epub(output_path, number, _volume_tail(book))
                    try:
                        stream = candidate.open("xb")
                    except FileExistsError:
                        continue
                    try:
                        with stream:
                            self._zip_epub(root, stream)
                    except BaseException:
                        candidate.unlink(missing_ok=True)
                        raise
                    output_path = candidate
                    break

        if options.validate_output:
            try:
                issues = validate_epub(str(output_path), "novel", expected_chapters=[entry.title for entry in content_chapters])
            except Exception as exc:
                if not self.on_validation:
                    raise
                issues = [ValidationIssue(f"Validation raised an exception: {exc}")]
            if self.on_validation:
                self.on_validation(issues)
            report_validation(issues, self.log)

        return str(output_path)

    def resolve_output_path(self, book: NovelBook, options: EpubConversionOptions) -> Path:
        filename = book_filename(book)
        if options.output_path:
            path = Path(options.output_path)
            if path.is_dir() or path.suffix.lower() != ".epub":
                return path / filename
            return path
        if options.output_dir:
            return Path(options.output_dir) / filename
        return Path.cwd() / "转换后" / filename

    def _write_epub_tree(self, book: NovelBook, root: Path) -> None:
        oebps = root / "OEBPS"
        text_dir = oebps / "Text"
        style_dir = oebps / "Styles"
        image_dir = oebps / "Images"
        font_dir = oebps / "Fonts"
        meta_dir = root / "META-INF"
        for directory in (text_dir, style_dir, image_dir, font_dir, meta_dir):
            directory.mkdir(parents=True, exist_ok=True)

        (root / "mimetype").write_text("application/epub+zip", encoding="ascii")
        (meta_dir / "container.xml").write_text(CONTAINER_XML, encoding="utf-8")
        (style_dir / "style.css").write_text(STYLE_CSS, encoding="utf-8")

        assets = self._write_assets(book, image_dir, font_dir)
        manifest_items: list[tuple[str, str, str, str]] = [
            ("nav", "nav.xhtml", "application/xhtml+xml", "nav"),
            ("ncx", "toc.ncx", "application/x-dtbncx+xml", ""),
            ("style", "Styles/style.css", "text/css", ""),
        ]
        for asset_id, href in assets.items():
            asset_properties = "cover-image" if book.cover and asset_id == book.cover.id else ""
            manifest_items.append((f"asset-{_slug(asset_id)}", href, _media_type_for_path(href), asset_properties))

        spine_ids: list[str] = []
        nav_items: list[_NavEntry] = []

        if book.cover is not None:
            cover_href = "Text/cover.xhtml"
            (oebps / cover_href).write_text(
                self._cover_document(book, cover_href, assets),
                encoding="utf-8",
            )
            manifest_items.append(("cover-page", cover_href, "application/xhtml+xml", ""))
            spine_ids.append("cover-page")

        intro_href = "Text/intro.xhtml"
        intro_body = self._book_intro_html(book)
        (oebps / intro_href).write_text(
            self._chapter_document("书籍信息", intro_body, intro_href, book.language, assets, show_heading=False),
            encoding="utf-8",
        )
        manifest_items.append(("intro", intro_href, "application/xhtml+xml", ""))
        spine_ids.append("intro")
        nav_items.append(_NavEntry("书籍信息", intro_href))

        chapter_index = 0
        volume_index = 0
        nav_stack = [nav_items]
        for entry in book.chapters:
            if self.check_active:
                self.check_active()
            depth = entry.nav_depth
            if depth is None:
                depth = 0 if entry.is_volume else len(nav_stack) - 1
            if depth < 0 or depth >= len(nav_stack):
                raise ValueError("章节目录缺少上级卷标题。")
            del nav_stack[depth + 1:]
            current_nav = nav_stack[-1]
            if entry.is_volume:
                volume_index += 1
                item_id = f"volume-{volume_index:04d}"
                href = f"Text/{item_id}.xhtml"
                volume_nav = _NavEntry(entry.title, href)
                current_nav.append(volume_nav)
                nav_stack.append(volume_nav.chapters)
            else:
                chapter_index += 1
                item_id = f"chapter-{chapter_index:04d}"
                href = f"Text/{item_id}-{_slug(entry.title, 'chapter')}.xhtml"
                current_nav.append(_NavEntry(entry.title, href))
            (oebps / href).write_text(
                self._chapter_document(entry.title, entry.content_html, href, book.language, assets, entry.head_css),
                encoding="utf-8",
            )
            manifest_items.append((item_id, href, "application/xhtml+xml", ""))
            spine_ids.append(item_id)

        self._write_nav(oebps / "nav.xhtml", book, nav_items)
        self._write_ncx(oebps / "toc.ncx", book, nav_items)
        self._write_opf(oebps / "content.opf", book, manifest_items, spine_ids)

    def _write_assets(self, book: NovelBook, image_dir: Path, font_dir: Path) -> dict[str, str]:
        hrefs: dict[str, str] = {}
        seen_filenames: set[str] = set()

        all_assets = list(book.assets)
        if book.cover is not None and all(asset.id != book.cover.id for asset in all_assets):
            all_assets.insert(0, book.cover)

        for asset in all_assets:
            normalised = asset if asset.kind == "font" else _normalise_image_asset(asset)
            filename = _safe_filename(normalised.filename, normalised.id)
            stem = Path(filename).stem
            suffix = Path(filename).suffix or ".bin"
            candidate = filename
            counter = 2
            while candidate.lower() in seen_filenames:
                candidate = f"{stem}-{counter}{suffix}"
                counter += 1
            seen_filenames.add(candidate.lower())

            path = (font_dir if normalised.kind == "font" else image_dir) / candidate
            path.write_bytes(normalised.data)
            hrefs[normalised.id] = f"{'Fonts' if normalised.kind == 'font' else 'Images'}/{candidate}"

        return hrefs

    def _book_intro_html(self, book: NovelBook) -> str:
        parts = []
        if book.intro_html:
            parts.append(book.intro_html)
        if book.translators:
            parts.append(f"<p>翻译：{_xml_escape('、'.join(book.translators))}</p>")
        if book.status:
            parts.append(f"<p>状态：{_xml_escape(book.status)}</p>")
        display_kind = book.kind
        if book.status and display_kind.startswith(book.status):
            display_kind = display_kind[len(book.status):].lstrip(" /｜|")
        if display_kind:
            parts.append(f"<p>分类：{_xml_escape(display_kind)}</p>")
        if book.word_count:
            parts.append(f"<p>字数：{_xml_escape(book.word_count)}</p>")
        if book.latest_chapter:
            parts.append(f"<p>最新章节：{_xml_escape(book.latest_chapter)}</p>")
        if book.source_url:
            parts.append(f"<p>来源：{_xml_escape(book.source_url)}</p>")
        return "\n".join(parts) or "<p></p>"

    def _cover_document(self, book: NovelBook, owner_href: str, assets: dict[str, str]) -> str:
        if book.cover is None or book.cover.id not in assets:
            raise RuntimeError("Cover asset was not written to the EPUB")
        image_href = _relative_href(owner_href, assets[book.cover.id])
        return COVER_XHTML_TEMPLATE.format(
            language=_xml_escape(book.language or "zh-CN"),
            title=_xml_escape(book.title),
            image_href=_xml_escape(image_href),
        )

    def _chapter_document(
        self,
        title: str,
        body_html: str,
        owner_href: str,
        language: str,
        assets: dict[str, str],
        head_css: tuple[str, ...] = (),
        show_heading: bool = True,
    ) -> str:
        body = self._normalise_body_html(body_html, owner_href, assets)
        return XHTML_TEMPLATE.format(
            language=_xml_escape(language or "zh-CN"),
            title=_xml_escape(title),
            extra_head=self._chapter_head_css(owner_href, assets, head_css),
            heading=f"  <h1>{_xml_escape(title)}</h1>" if show_heading else "",
            body=body,
        )

    def _chapter_head_css(self, owner_href: str, assets: dict[str, str], head_css: tuple[str, ...]) -> str:
        if not head_css:
            return ""

        css_parts: list[str] = []
        for css in head_css:
            updated = css
            for asset_id, href in assets.items():
                updated = updated.replace(f"asset:{asset_id}", _relative_href(owner_href, href))
            css_parts.append(updated)
        return "  <style type=\"text/css\">\n" + "\n".join(css_parts) + "\n  </style>"

    def _normalise_body_html(self, body_html: str, owner_href: str, assets: dict[str, str]) -> str:
        wrapper = fragment(body_html or "<p></p>")
        for bad in wrapper.xpath(".//script|.//style|.//iframe|.//form"):
            parent = bad.getparent()
            if parent is not None:
                parent.remove(bad)

        for element in wrapper.iter():
            if not isinstance(element.tag, str):
                continue
            for attr in list(element.attrib):
                if attr.lower().startswith("on"):
                    element.attrib.pop(attr, None)

        for element in wrapper.xpath(".//*[@src] | .//*[@href]"):
            for attr in ("src", "href"):
                value = element.get(attr)
                if not value or not value.startswith("asset:"):
                    continue
                asset_id = value.split(":", 1)[1]
                target_href = assets.get(asset_id)
                if target_href:
                    element.set(attr, _relative_href(owner_href, target_href))
                else:
                    element.attrib.pop(attr, None)

        for image in wrapper.xpath(".//img"):
            src = (image.get("src") or "").strip()
            if src.startswith(("../Images/", "Images/")):
                continue
            parent = image.getparent()
            if parent is not None:
                parent.remove(image)

        _sanitize_xhtml_fragment(wrapper)
        return _inner_xml(wrapper)

    def _write_nav(self, path: Path, book: NovelBook, nav_items: list[_NavEntry]) -> None:
        lines = [
            '<?xml version="1.0" encoding="utf-8"?>',
            "<!DOCTYPE html>",
            f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{_xml_escape(book.language)}" xml:lang="{_xml_escape(book.language)}">',
            "<head>",
            f"<title>{_xml_escape(book.title)} - 目录</title>",
            '<meta name="viewport" content="width=device-width, initial-scale=1.0"/>',
            '<link rel="stylesheet" type="text/css" href="Styles/style.css"/>',
            "</head><body>",
            '<nav epub:type="toc" id="toc"><h1>目录</h1><ol>',
        ]
        def append_entries(entries: list[_NavEntry]) -> None:
            for entry in entries:
                lines.append(f'<li><a href="{_xml_escape(entry.href)}">{_xml_escape(entry.title)}</a>')
                if entry.chapters:
                    lines.append("<ol>")
                    append_entries(entry.chapters)
                    lines.append("</ol>")
                lines.append("</li>")

        append_entries(nav_items)
        lines.extend(["</ol></nav>", "</body></html>"])
        path.write_text("\n".join(lines), encoding="utf-8")

    def _write_ncx(self, path: Path, book: NovelBook, nav_items: list[_NavEntry]) -> None:
        lines = [
            '<?xml version="1.0" encoding="utf-8"?>',
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">',
            "<head>",
            f'<meta name="dtb:uid" content="{_xml_escape(_book_uuid(book.identifier or book.source_url))}"/>',
            "</head>",
            f"<docTitle><text>{_xml_escape(book.title)}</text></docTitle>",
            "<navMap>",
        ]
        play_order = 0

        def append_entries(entries: list[_NavEntry]) -> None:
            nonlocal play_order
            for entry in entries:
                play_order += 1
                lines.extend([
                    f'<navPoint id="navPoint-{play_order}" playOrder="{play_order}">',
                    f"<navLabel><text>{_xml_escape(entry.title)}</text></navLabel>",
                    f'<content src="{_xml_escape(entry.href)}"/>',
                ])
                append_entries(entry.chapters)
                lines.append("</navPoint>")

        append_entries(nav_items)
        lines.extend(["</navMap>", "</ncx>"])
        path.write_text("\n".join(lines), encoding="utf-8")

    def _write_opf(
        self,
        path: Path,
        book: NovelBook,
        manifest_items: list[tuple[str, str, str, str]],
        spine_ids: list[str],
    ) -> None:
        metadata = [
            '<?xml version="1.0" encoding="utf-8"?>',
            '<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">',
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">',
            f'<dc:identifier id="bookid">{_xml_escape(_book_uuid(book.identifier or book.source_url))}</dc:identifier>',
            f"<dc:title>{_xml_escape(book.title)}</dc:title>",
            f'<dc:creator id="creator">{_xml_escape(book.author or "未知作者")}</dc:creator>',
            '<meta refines="#creator" property="role" scheme="marc:relators">aut</meta>',
            f"<dc:language>{_xml_escape(book.language or 'zh-CN')}</dc:language>",
            "<dc:type>Text</dc:type>",
            f'<dc:source>{_xml_escape(book.source_url)}</dc:source>',
        ]
        if book.description:
            metadata.append(f"<dc:description>{_xml_escape(book.description)}</dc:description>")
        if book.publisher:
            metadata.append(f"<dc:publisher>{_xml_escape(book.publisher)}</dc:publisher>")
        for subject in dict.fromkeys(item.strip() for item in book.subjects if item.strip()):
            metadata.append(f"<dc:subject>{_xml_escape(subject)}</dc:subject>")
        for index, translator in enumerate(
            dict.fromkeys(item.strip() for item in book.translators if item.strip()),
            start=1,
        ):
            contributor_id = f"translator-{index}"
            metadata.extend(
                [
                    f'<dc:contributor id="{contributor_id}">{_xml_escape(translator)}</dc:contributor>',
                    f'<meta refines="#{contributor_id}" property="role" scheme="marc:relators">trl</meta>',
                ]
            )
        metadata.append(
            f'<meta property="dcterms:modified">{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}</meta>'
        )
        if book.cover is not None:
            metadata.append(f'<meta name="cover" content="asset-{_xml_escape(_slug(book.cover.id))}"/>')
        metadata.append("</metadata>")

        manifest = ["<manifest>"]
        for item_id, href, media_type, properties in manifest_items:
            properties_attr = f' properties="{properties}"' if properties else ""
            manifest.append(
                f'<item id="{_xml_escape(item_id)}" href="{_xml_escape(href)}" '
                f'media-type="{_xml_escape(media_type)}"{properties_attr}/>'
            )
        manifest.append("</manifest>")

        spine = ['<spine toc="ncx">']
        for item_id in spine_ids:
            spine.append(f'<itemref idref="{_xml_escape(item_id)}"/>')
        spine.append("</spine>")
        guide = []
        if book.cover is not None:
            guide = [
                "<guide>",
                '<reference type="cover" title="Cover" href="Text/cover.xhtml"/>',
                "</guide>",
            ]
        path.write_text("\n".join(metadata + manifest + spine + guide + ["</package>"]), encoding="utf-8")

    def _zip_epub(self, root: Path, epub_path: Path | io.BufferedWriter) -> None:
        with zipfile.ZipFile(epub_path, "w") as zf:
            zf.write(root / "mimetype", "mimetype", compress_type=zipfile.ZIP_STORED)
            for path in sorted(root.rglob("*")):
                if self.check_active:
                    self.check_active()
                if path.name == "mimetype" or path.is_dir():
                    continue
                arcname = path.relative_to(root).as_posix()
                zf.write(path, arcname, compress_type=resource_compression(path))


CONTAINER_XML = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


STYLE_CSS = """@charset "utf-8";
body {
  font-family: sans-serif;
  line-height: 1.72;
  margin: 0 5%;
}
h1 {
  font-family: serif;
  font-size: 1.35em;
  line-height: 1.35;
  margin: 1.2em 0;
  text-align: center;
}
p {
  margin: 0.45em 0;
}
.scene-break {
  line-height: 1;
  margin: 1.25em 0;
  text-align: center;
}
.cover {
  text-align: center;
}
.cover-page {
  height: 100%;
  margin: 0;
  padding: 0;
  text-align: center;
}
.cover-page img {
  max-height: 100%;
  object-fit: contain;
}
img {
  max-width: 100%;
  height: auto;
}
blockquote {
  border-left: 0.25em solid #aaa;
  margin: 1em 0;
  padding-left: 1em;
}
"""


XHTML_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="{language}" xml:lang="{language}">
<head>
  <title>{title}</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <link rel="stylesheet" type="text/css" href="../Styles/style.css"/>
{extra_head}
</head>
<body>
{heading}
  {body}
</body>
</html>
"""


COVER_XHTML_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{language}" xml:lang="{language}">
<head>
  <title>{title}</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <link rel="stylesheet" type="text/css" href="../Styles/style.css"/>
</head>
<body class="cover-page" epub:type="cover">
  <img src="{image_href}" alt="{title}"/>
</body>
</html>
"""
