"""Locate real writing-mode declarations in the styles used by an EPUB."""

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

import lxml.etree as etree

from .constants import NS_OPF
from .text_io import read_text_file


# Mask comments and strings without moving declaration offsets. In particular, neither
# a generated content string nor the condition of an @supports rule sets writing-mode.
_CSS_TOKEN = re.compile(
    r"""/\*.*?(?:\*/|$)|"""
    r"""@import\s+(?:url\(\s*)?(?:"([^"]+)"|'([^']+)'|([^'"\s);]+))|"""
    r'''"(?:\\.|[^"\\])*"''' + r"""|'(?:\\.|[^'\\])*'""", re.I | re.S,
)
_VERTICAL = re.compile(
    r"(?:^|[;{])\s*(?:-(?:epub|webkit|moz|ms)-)?writing-mode\s*:\s*"
    r"(?P<mode>vertical-(?:lr|rl))(?=\s*(?:!\s*important\s*)?(?:[;}]|$))", re.I,
)


def vertical_meta(meta: etree._Element) -> bool:
    key = (meta.get("property") or meta.get("name") or "").strip().lower().split(":")[-1]
    if key not in {"primary-writing-mode", "writing-mode"}:
        return False
    return any(value.strip().lower() in {"vertical", "vertical-rl", "vertical-lr"}
               for value in (meta.text or "", meta.get("content", "")))


def is_css(node: etree._Element) -> bool:
    media_type = node.get("type", "").partition(";")[0].strip().lower()
    return "disabled" not in node.attrib and media_type in ("", "text/css")


def _declarations(css: str, imports: list[str] | None = None) -> Iterator[tuple[int, int]]:
    lowered = css.lower()
    if "writing-mode" not in lowered and (imports is None or "@import" not in lowered):
        return

    def mask(token):
        if imports is not None and token.lastindex:
            imports.append(token[token.lastindex])
        return (" " if token[0].startswith("/*") else "_") * len(token[0])

    masked = _CSS_TOKEN.sub(mask, css)
    for match in _VERTICAL.finditer(masked):
        yield match.span("mode")


def horizontal_css(css: str) -> str:
    pieces = []
    offset = 0
    for start, end in _declarations(css):
        pieces.extend((css[offset:start], "horizontal-tb"))
        offset = end
    if not pieces:
        return css
    pieces.append(css[offset:])
    return "".join(pieces)


@dataclass(frozen=True)
class VerticalStyles:
    pages: tuple[str, ...] = ()
    stylesheets: tuple[str, ...] = ()


class StyleScanner:
    """Follow links and local imports once, without retaining page DOMs or CSS bodies."""

    def __init__(self, manifest: etree._Element):
        self._available = {
            posixpath.normpath(unquote(item.get("href")))
            for item in manifest.findall(f"{{{NS_OPF}}}item")
            if item.get("href") and (item.get("media-type") == "text/css" or item.get("href").lower().endswith(".css"))
        }
        self._pending: set[str] = set()
        self._pages: list[str] = []

    def _link(self, owner: str, reference: str) -> None:
        ref = unquote(reference.strip().split("#", 1)[0].split("?", 1)[0])
        if not ref or ":" in ref or ref.startswith(("/", "\\")):
            return
        target = posixpath.normpath(posixpath.join(posixpath.dirname(owner), ref))
        # Only read files from the book's already validated manifest.
        if target in self._available:
            self._pending.add(target)

    def _scan_css(self, owner: str, css: str) -> bool:
        imports = []
        found = next(_declarations(css, imports), None) is not None
        for ref in imports:
            self._link(owner, ref)
        return found

    def add_page(self, href: str, root: etree._Element) -> None:
        vertical = any(next(_declarations(css), None) for css in root.xpath("//@style"))
        for node in root.iter("{*}style", "{*}link"):
            if not is_css(node):
                continue
            if node.tag.endswith("link"):
                rel = node.get("rel", "").lower().split()
                if "stylesheet" in rel and "alternate" not in rel:
                    self._link(href, node.get("href", ""))
            elif self._scan_css(href, node.text or ""):
                vertical = True
        if vertical:
            self._pages.append(href)

    def finish(self, base_dir: Path) -> VerticalStyles:
        sheets = []
        while self._pending:
            href = self._pending.pop()
            self._available.remove(href)
            try:
                css = read_text_file(base_dir / href)
            except OSError:
                continue
            if self._scan_css(href, css):
                sheets.append(href)
        return VerticalStyles(tuple(self._pages), tuple(sorted(sheets)))
