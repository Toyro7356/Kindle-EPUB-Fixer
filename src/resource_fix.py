"""Resolve broken local image, stylesheet and font references without guessing."""

import posixpath
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote

import lxml.etree as etree

from .constants import NS_OPF, NS_SVG, NS_XHTML, NS_XLINK
from .epub_io import opf_dir
from .text_io import read_text_file, write_text_file
from .utils import write_xhtml_doc


_ASSET_SUFFIXES = {".css", ".gif", ".jpeg", ".jpg", ".otc", ".otf", ".png", ".svg",
                   ".ttc", ".ttf", ".webp", ".woff", ".woff2"}
_CSS_TOKEN = re.compile(
    r"""(?s)/\*.*?(?:\*/|$)|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|"""
    r"""(?<![\w-])url\(\s*(?P<quote>["']?)(?P<url>[^"'()\\]+?)(?P=quote)\s*\)""",
    re.IGNORECASE,
)
_IMAGE_ATTRIBUTES = {
    f"{{{NS_XHTML}}}img": ("src",),
    f"{{{NS_XHTML}}}video": ("poster",),
    f"{{{NS_SVG}}}image": ("href", f"{{{NS_XLINK}}}href"),
}


class _Assets:
    def __init__(self, base_dir: Path) -> None:
        self.exact: set[str] = set()
        self.by_name: dict[str, list[str]] = defaultdict(list)
        for path in base_dir.rglob("*"):
            if path.suffix.lower() in _ASSET_SUFFIXES and path.is_file():
                relative = path.relative_to(base_dir).as_posix()
                self.exact.add(relative)
                self.by_name[path.name.casefold()].append(relative)

    def repair(self, owner: str, reference: str) -> str | None:
        raw = re.split(r"[?#]", reference, maxsplit=1)[0]
        decoded = unquote(raw)
        if (not decoded or decoded.startswith("/") or ":" in decoded or "\\" in decoded
                or "\0" in decoded or Path(decoded).suffix.lower() not in _ASSET_SUFFIXES):
            return None
        folder = posixpath.dirname(owner)
        normalized = posixpath.normpath(posixpath.join(folder, decoded))
        if normalized in self.exact or normalized.startswith("../"):
            return None
        names = self.by_name.get(posixpath.basename(normalized).casefold(), [])
        matches = [name for name in names if name.casefold() == normalized.casefold()]
        if not matches and len(names) == 1:
            requested = posixpath.basename(posixpath.dirname(decoded))
            available = posixpath.basename(posixpath.dirname(names[0]))
            if requested and requested.casefold() == available.casefold():
                matches = names
        if len(matches) != 1:
            return None
        relative = posixpath.relpath(matches[0], folder or ".")
        return quote(relative) + reference[len(raw):]

    def repair_css(self, owner: str, content: str) -> str:
        def replace(match: re.Match[str]) -> str:
            value = match.group("url")
            if not value:
                return match.group()
            replacement = self.repair(owner, value)
            if replacement is None:
                return match.group()
            start, end = match.span("url")
            return content[match.start():start] + replacement + content[end:match.end()]

        return _CSS_TOKEN.sub(replace, content)


def repair_local_asset_references(opf_path: str) -> int:
    base_dir = Path(opf_dir(opf_path))
    tree = etree.parse(opf_path)
    if tree.xpath("//*[@xml:base]"):
        return 0
    assets = _Assets(base_dir)
    changed = 0
    manifest_changed = False
    items = tree.findall(f"{{{NS_OPF}}}manifest/{{{NS_OPF}}}item")
    declared = {unquote(item.get("href", "")) for item in items}
    for item in items:
        href = item.get("href", "")
        replacement = assets.repair(Path(opf_path).name, href)
        if replacement and unquote(replacement) not in declared:
            item.set("href", replacement)
            declared.add(unquote(replacement))
            manifest_changed = True
            changed += 1

    for item in items:
        media_type = item.get("media-type")
        if media_type not in {"application/xhtml+xml", "text/css"}:
            continue
        owner = unquote(item.get("href", ""))
        path = base_dir / owner
        if not path.is_file():
            continue
        if media_type == "text/css":
            content = read_text_file(path)
            updated = assets.repair_css(owner, content)
            if updated != content:
                write_text_file(path, updated)
                changed += 1
            continue
        try:
            doc = etree.parse(str(path))
        except etree.XMLSyntaxError:
            continue
        if doc.xpath("//*[@xml:base] | //*[local-name()='base' and @href]"):
            continue
        modified = False
        for element in doc.getroot().iter():
            attrs = _IMAGE_ATTRIBUTES.get(element.tag, ())
            if element.tag == f"{{{NS_XHTML}}}link" and "stylesheet" in element.get("rel", "").split():
                attrs = ("href",)
            for attribute in attrs:
                value = element.get(attribute)
                if value and (replacement := assets.repair(owner, value)):
                    element.set(attribute, replacement)
                    modified = True
        if modified:
            write_xhtml_doc(doc, path)
            changed += 1

    if manifest_changed:
        tree.write(opf_path, encoding="utf-8", xml_declaration=True)
    return changed
