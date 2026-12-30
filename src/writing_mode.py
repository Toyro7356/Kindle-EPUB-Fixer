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


def writing_meta(meta: etree._Element) -> bool:
    key = (meta.get("property") or meta.get("name") or "").strip().lower().split(":")[-1]
    return key in {"primary-writing-mode", "writing-mode"}


def vertical_meta(meta: etree._Element) -> bool:
    if not writing_meta(meta):
        return False
    return any(value.strip().lower() in {"vertical", "vertical-rl", "vertical-lr"}
               for value in (meta.text or "", meta.get("content", "")))


def is_css(node: etree._Element) -> bool:
    media_type = node.get("type", "").partition(";")[0].strip().lower()
    return "disabled" not in node.attrib and media_type in ("", "text/css")


_SCREEN_IMPORT = re.compile(r"\s*\)?\s*(?:all|screen)?\s*(?:;|$)", re.I)


def _declarations(css: str, imports: list[tuple[str, bool]] | None = None) -> Iterator[tuple[int, int]]:
    lowered = css.lower()
    if "writing-mode" not in lowered and (imports is None or "@import" not in lowered):
        return

    def mask(token):
        if imports is not None and token.lastindex:
            active = _SCREEN_IMPORT.match(css, token.end()) is not None
            imports.append((token[token.lastindex], active))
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
    prose_chars: int = 0
    vertical_rl_chars: int = 0

    @property
    def predominantly_vertical_rl(self) -> bool:
        return self.vertical_rl_chars >= 120 and self.vertical_rl_chars * 2 > self.prose_chars


# Evidence for a book-level hint is stricter than finding a vertical declaration.
# Only consider unconditional rules on the actual html/body, never a descendant,
# a utility class on another page, or the condition of an @supports block.
_MODE = re.compile(r"(?:^|;)\s*(?:-(?:epub|webkit|moz|ms)-)?writing-mode\s*:\s*([^;]+)", re.I)
_SELECTOR = re.compile(r"(html|body)?(?:\.([\w-]+))?$", re.I)
_Rule = tuple[str, str, str, int]


def _mask_css(css: str) -> str:
    return _CSS_TOKEN.sub(lambda m: " " if m[0].startswith("/*") else "_", css)


def _rules(css: str) -> Iterator[_Rule]:
    if "writing-mode" not in css.lower():
        return
    masked = _mask_css(css)
    depth = start = 0
    for delim in re.finditer("[{};]", masked):
        if delim[0] == "{":
            if not depth:
                selectors = masked[start:delim.start()]
                start = delim.end()
            depth += 1
        elif delim[0] == "}" and depth:
            depth -= 1
            if not depth:
                block = masked[start:delim.start()]
                start = delim.end()
                if "{" in block:
                    continue
                for selector in selectors.split(","):
                    match = _SELECTOR.fullmatch(selector.strip())
                    if match and match[0]:
                        for mode in _MODE.findall(block):
                            yield (match[1] or "").lower(), match[2] or "", mode, 0
        elif not depth:
            start = delim.end()


@dataclass
class _Prose:
    chars: int
    classes: dict[str, set[str]]
    rules: list[_Rule]
    links: set[str]

    def is_vertical(self, rules: Iterator[_Rule]) -> bool:
        # A declaration on body overrides inherited html. Ignore uncertain ties.
        best = (-1, -1, -1, -1)
        values = set()
        for tag, cls, value, inline in rules:
            for element, classes in self.classes.items():
                if (tag and tag != element) or (cls and cls not in classes):
                    continue
                mode, _, priority = value.lower().partition("!")
                rank = (int(element == "body"), int(priority.strip() == "important"), inline,
                        10 * bool(cls) + bool(tag))
                if rank > best:
                    best = rank
                    values.clear()
                if rank == best:
                    values.add(mode.strip())
        return values == {"vertical-rl"}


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
        self._prose: list[_Prose] = []
        self._links: dict[str, set[str]] = {}
        self._rules: dict[str, list[_Rule]] = {}

    def _link(self, owner: str, reference: str, links: set[str] | None) -> None:
        ref = unquote(reference.strip().split("#", 1)[0].split("?", 1)[0])
        if not ref or ":" in ref or ref.startswith(("/", "\\")):
            return
        target = posixpath.normpath(posixpath.join(posixpath.dirname(owner), ref))
        # Only read files from the book's already validated manifest.
        if target in self._available:
            self._pending.add(target)
            if links is not None:
                links.add(target)

    def _scan_css(self, owner: str, css: str, links: set[str] | None) -> bool:
        imports = []
        found = next(_declarations(css, imports), None) is not None
        for ref, active in imports:
            self._link(owner, ref, links if active else None)
        return found

    def add_page(self, href: str, root: etree._Element, prose_chars: int = 0) -> None:
        page = None
        if prose_chars:
            page = _Prose(prose_chars, {}, [], set())
            for tag, node in (("html", root), ("body", root.find("{*}body"))):
                if node is not None:
                    page.classes[tag] = set(node.get("class", "").split())
                    for value in _MODE.findall(_mask_css(node.get("style", ""))):
                        page.rules.append((tag, "", value, 1))
            self._prose.append(page)
        vertical = any(next(_declarations(css), None) for css in root.xpath("//@style"))
        for node in root.iter("{*}style", "{*}link"):
            if not is_css(node):
                continue
            active = page if node.get("media", "").strip().lower() in ("", "all", "screen") else None
            links = active.links if active else None
            if node.tag.endswith("link"):
                rel = node.get("rel", "").lower().split()
                if "stylesheet" in rel and "alternate" not in rel:
                    self._link(href, node.get("href", ""), links)
            else:
                if self._scan_css(href, node.text or "", links):
                    vertical = True
                if active:
                    active.rules.extend(_rules(node.text or ""))
        if vertical:
            self._pages.append(href)

    def _page_rules(self, page: _Prose) -> Iterator[_Rule]:
        yield from page.rules
        pending = page.links.copy()
        seen = set()
        while pending:
            ref = pending.pop()
            seen.add(ref)
            yield from self._rules.get(ref, ())
            pending.update(self._links.get(ref, set()) - seen)

    def finish(self, base_dir: Path) -> VerticalStyles:
        sheets = []
        while self._pending:
            href = self._pending.pop()
            if href in self._links:
                continue
            self._links[href] = set()
            try:
                css = read_text_file(base_dir / href)
            except OSError:
                continue
            if self._prose:
                self._rules[href] = list(_rules(css))
            if self._scan_css(href, css, self._links[href]):
                sheets.append(href)
        total = sum(page.chars for page in self._prose)
        vertical = sum(page.chars for page in self._prose if page.is_vertical(self._page_rules(page)))
        return VerticalStyles(tuple(self._pages), tuple(sorted(sheets)), total, vertical)
