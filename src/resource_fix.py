"""Resolve broken local image, stylesheet and font references without guessing."""

import posixpath
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote

import lxml.etree as etree

from .constants import NS_EPUB, NS_OPF, NS_SVG, NS_XHTML, NS_XLINK
from .epub_io import opf_dir
from .text_io import read_text_file, write_text_file
from .utils import write_xhtml_doc


_ASSET_SUFFIXES = {".css", ".gif", ".jpeg", ".jpg", ".otc", ".otf", ".png", ".svg",
                   ".ttc", ".ttf", ".webp", ".woff", ".woff2"}
CSS_URL_OR_LITERAL = re.compile(
    r"""/\*.*?(?:\*/|$)|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|"""
    r"""(?<![\w-])url\(\s*(?P<quote>["']?)(?P<url>[^"'()\\]+?)(?P=quote)\s*\)""",
    re.IGNORECASE | re.DOTALL,
)
_IMAGE_ATTRIBUTES = {
    f"{{{NS_XHTML}}}img": ("src",),
    f"{{{NS_XHTML}}}video": ("poster",),
    f"{{{NS_SVG}}}image": ("href", f"{{{NS_XLINK}}}href"),
}
_RASTER = {
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".gif": ("image/gif", (b"GIF87a", b"GIF89a")),
}
_SIMPLE_RULE = re.compile(r"(?:^|(?<=\}))\s*(?:[a-zA-Z]+)?\.([\w-]+)\s*\{([^{}]*)\}")
_BACKGROUND = re.compile(r"(?:^|(?<=;))\s*background(?:-image)?\s*:\s*(@+)\s*(?=;|$)", re.I)


def _local_target(owner: str, reference: str) -> str | None:
    raw = re.split(r"[?#]", reference, maxsplit=1)[0]
    decoded = unquote(raw)
    if (not decoded or decoded.startswith("/") or ":" in decoded or "\\" in decoded
            or "\0" in decoded or Path(decoded).suffix.lower() not in _ASSET_SUFFIXES):
        return None
    normalized = posixpath.normpath(posixpath.join(posixpath.dirname(owner), decoded))
    return None if normalized.startswith("../") else normalized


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
        normalized = _local_target(owner, reference)
        if normalized is None or normalized in self.exact:
            return None
        raw = re.split(r"[?#]", reference, maxsplit=1)[0]
        folder = posixpath.dirname(owner)
        names = self.by_name.get(posixpath.basename(normalized).casefold(), [])
        matches = [name for name in names if name.casefold() == normalized.casefold()]
        if not matches and len(names) == 1:
            requested = posixpath.basename(posixpath.dirname(unquote(raw)))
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

        return CSS_URL_OR_LITERAL.sub(replace, content)

    def absent(self, owner: str, url: str, suffixes) -> bool:
        target = _local_target(owner, url)
        return (target is not None and Path(target).suffix.lower() in suffixes
                and Path(target).name.casefold() not in self.by_name)

    def prune_backgrounds(self, owner: str, css: str, classes: set[str]) -> tuple[str, int]:
        """Only drop a standalone, broken background on a demonstrably unused class."""
        urls = {}

        def mask(token):
            if token["url"]:
                urls[token.start()] = token["url"]
                return "@" * len(token[0])
            return (" " if token[0].startswith("/*") else "_") * len(token[0])

        masked = CSS_URL_OR_LITERAL.sub(mask, css)
        pieces = []
        last = 0
        for rule in _SIMPLE_RULE.finditer(masked):
            if rule[1] in classes:
                continue
            for match in _BACKGROUND.finditer(rule[2]):
                url = urls.get(rule.start(2) + match.start(1))
                if url and self.absent(owner, url, _RASTER):
                    start = rule.start(2) + match.start()
                    end = rule.start(2) + match.end()
                    if "/*" in css[start:end]:
                        continue
                    pieces.append(css[last:start])
                    last = end + int(css[end:end + 1] == ";")
        return "".join(pieces) + css[last:], len(pieces)


def _image_only_cover(doc) -> bool:
    body = doc.find(f"{{{NS_XHTML}}}body")
    return (body is not None and "cover" in body.get(f"{{{NS_EPUB}}}type", "").split()
            and not "".join(body.itertext()).strip()
            and len(body.xpath(".//*[local-name()='img' or local-name()='image']")) == 1)


def _declare_images(tree, base_dir: Path, references: set[str]) -> int:
    manifest = tree.find(f"{{{NS_OPF}}}manifest")
    if manifest is None or not references:
        return 0
    ids = set(tree.xpath("//@id"))
    number = added = 0
    for target in sorted(references):
        media, signatures = _RASTER[Path(target).suffix.lower()]
        with (base_dir / target).open("rb") as stream:
            if not stream.read(8).startswith(signatures):
                continue
        number += 1
        while f"recovered-image-{number}" in ids:
            number += 1
        etree.SubElement(manifest, f"{{{NS_OPF}}}item", {
            "id": f"recovered-image-{number}", "href": quote(target), "media-type": media,
        })
        added += 1
    return added


def repair_local_asset_references(opf_path: str, *, reflow: bool = False, log=None) -> int:
    base_dir = Path(opf_dir(opf_path))
    tree = etree.parse(opf_path)
    if tree.xpath("//*[@xml:base]"):
        return 0
    assets = _Assets(base_dir)
    changed = 0
    manifest_changed = False
    items = tree.findall(f"{{{NS_OPF}}}manifest/{{{NS_OPF}}}item")
    declared = {posixpath.normpath(unquote(item.get("href", ""))) for item in items}
    for item in items:
        href = item.get("href", "")
        replacement = assets.repair(Path(opf_path).name, href)
        if replacement and unquote(replacement) not in declared:
            item.set("href", replacement)
            declared.add(unquote(replacement))
            manifest_changed = True
            changed += 1

    classes = set()
    referenced = set()
    stylesheets = []
    prune = reflow and not any(item.get("media-type") in {"image/svg+xml", "text/html"}
                               or "scripted" in item.get("properties", "").split() for item in items)
    covers = backgrounds = 0
    for item in items:
        media_type = item.get("media-type")
        if media_type not in {"application/xhtml+xml", "text/css"}:
            continue
        owner = unquote(item.get("href", ""))
        path = base_dir / owner
        if not path.is_file():
            prune = False
            continue
        if media_type == "text/css":
            stylesheets.append((owner, path))
            continue
        try:
            doc = etree.parse(str(path))
        except etree.XMLSyntaxError:
            prune = False
            continue
        if doc.xpath("//*[@xml:base] | //*[local-name()='base' and @href]"):
            prune = False
            continue
        if prune and doc.xpath("//*[local-name()='script']"):
            prune = False
        modified = False
        for element in doc.getroot().iter():
            if prune and element.get("class"):
                classes.update(element.get("class").split())
            attrs = _IMAGE_ATTRIBUTES.get(element.tag, ())
            if element.tag == f"{{{NS_XHTML}}}link" and "stylesheet" in element.get("rel", "").split():
                attrs = ("href",)
            for attribute in attrs:
                value = element.get(attribute)
                if value and (replacement := assets.repair(owner, value)):
                    element.set(attribute, replacement)
                    value = replacement
                    modified = True
                if not reflow or not value:
                    continue
                if element.tag in _IMAGE_ATTRIBUTES:
                    target = _local_target(owner, value)
                    if target in assets.exact and target not in declared and Path(target).suffix.lower() in _RASTER:
                        referenced.add(target)
                elif (assets.absent(owner, value, {".css"}) and _image_only_cover(doc)
                      and element.getparent().tag == f"{{{NS_XHTML}}}head"):
                    element.getparent().remove(element)
                    covers += 1
                    modified = True
        if modified:
            write_xhtml_doc(doc, path)
            changed += 1

    for owner, path in stylesheets:
        content = read_text_file(path)
        updated = assets.repair_css(owner, content)
        if prune and "background" in updated.lower():
            updated, count = assets.prune_backgrounds(owner, updated, classes)
            backgrounds += count
        if updated != content:
            write_text_file(path, updated)
            changed += 1
    added = _declare_images(tree, base_dir, referenced)
    if log and (added or covers or backgrounds):
        log(f"补登记已有图片 {added} 张，清理未使用的失效背景 {backgrounds} 处、纯图封面失效样式链接 {covers} 处")
    if manifest_changed or added:
        tree.write(opf_path, encoding="utf-8", xml_declaration=True)
    return changed + added
