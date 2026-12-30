import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

import lxml.etree as etree

from .constants import NS_OPF, NS_SVG, NS_XHTML
from .html_fix import repair_common_markup_damage
from .language_analysis import LanguageAnalysis, LanguageDecision
from .text_io import read_text_file
from .writing_mode import StyleScanner, VerticalStyles


_VIEWPORT_SIZE = re.compile(r"(width|height)\s*=\s*([0-9]{1,6})(?:px)?", re.I)


def viewport_info(root: etree._Element) -> tuple[bool, tuple[int, int] | None]:
    """Report viewport presence separately from a concrete two-dimensional canvas."""
    present = False
    for meta in root.iter("{*}meta"):
        if meta.get("name", "").strip().lower() != "viewport":
            continue
        present = True
        sizes = {}
        for part in re.split(r"[,;]|\s+(?=(?:width|height)\s*=)", meta.get("content", ""), flags=re.I):
            if match := _VIEWPORT_SIZE.fullmatch(part.strip()):
                sizes[match[1].lower()] = int(match[2])
        if sizes.get("width") and sizes.get("height"):
            return True, (sizes["width"], sizes["height"])
    return present, None


@dataclass(frozen=True)
class PageAnalysis:
    text_len: int
    p_count: int
    img_count: int
    object_count: int
    has_svg_image: bool
    has_viewport_meta: bool
    has_javascript_markup: bool
    has_vertical_writing: bool
    has_kobo_marker_text: bool

    @property
    def is_image_like(self) -> bool:
        return self.text_len < 80 and (self.img_count or self.object_count or self.has_svg_image)


@dataclass(frozen=True)
class ContentAnalysis:
    page_count: int
    viewport_pages: int
    svg_pages: int
    comic_like_svg_pages: int
    image_like_pages: int
    total_text_len: int
    total_p_count: int
    has_javascript_markup: bool
    has_vertical_writing: bool
    has_kobo_marker_text: bool
    js_manifest_refs: int
    fixed_viewport_pages: int = 0
    vertical_styles: VerticalStyles = VerticalStyles()
    language: LanguageDecision = LanguageDecision()

    @property
    def fixed_viewport_page_ratio(self) -> float:
        return self.fixed_viewport_pages / self.page_count if self.page_count else 0.0

    @property
    def viewport_page_ratio(self) -> float:
        return self.viewport_pages / self.page_count if self.page_count else 0.0

    @property
    def svg_page_ratio(self) -> float:
        return self.svg_pages / self.page_count if self.page_count else 0.0

    @property
    def comic_like_svg_page_ratio(self) -> float:
        return self.comic_like_svg_pages / self.page_count if self.page_count else 0.0

    @property
    def image_like_page_ratio(self) -> float:
        return self.image_like_pages / self.page_count if self.page_count else 0.0


def analyze_content(opf_path: str) -> ContentAnalysis:
    tree = etree.parse(opf_path)
    root = tree.getroot()
    manifest = root.find(f"{{{NS_OPF}}}manifest")
    if manifest is None:
        return ContentAnalysis(
            page_count=0,
            viewport_pages=0,
            svg_pages=0,
            comic_like_svg_pages=0,
            image_like_pages=0,
            total_text_len=0,
            total_p_count=0,
            has_javascript_markup=False,
            has_vertical_writing=False,
            has_kobo_marker_text=False,
            js_manifest_refs=0,
        )

    ns = {"opf": NS_OPF}
    items = manifest.xpath(
        "//opf:manifest/opf:item[@media-type='application/xhtml+xml']",
        namespaces=ns,
    )
    base_dir = Path(opf_path).parent

    page_count = 0
    viewport_pages = 0
    fixed_viewport_pages = 0
    svg_pages = 0
    comic_like_svg_pages = 0
    image_like_pages = 0
    total_text_len = 0
    total_p_count = 0
    has_javascript_markup = False
    has_kobo_marker_text = False
    styles = StyleScanner(manifest)
    languages = LanguageAnalysis(root)
    reading_order = {
        item.get("idref") for item in root.findall(f"{{{NS_OPF}}}spine/{{{NS_OPF}}}itemref")
        if item.get("linear", "").lower() != "no"
    }
    spine = root.find(f"{{{NS_OPF}}}spine")
    rtl = spine is not None and spine.get("page-progression-direction") == "rtl"
    fixed_items = {
        ref.get("idref") for ref in root.findall(f"{{{NS_OPF}}}spine/{{{NS_OPF}}}itemref")
        if "rendition:layout-pre-paginated" in ref.get("properties", "").lower().split()
    }

    for item in items:
        href = unquote(item.get("href", ""))
        if not href:
            continue
        file_path = base_dir / href
        try:
            root_elem = etree.parse(str(file_path)).getroot()
        except etree.XMLSyntaxError:
            # Analyze the same common entity and tag fixes applied before rewriting styles.
            try:
                raw = repair_common_markup_damage(read_text_file(file_path))
                root_elem = etree.fromstring(raw.encode("utf-8"), parser=etree.XMLParser(encoding="utf-8"))
            except (OSError, etree.XMLSyntaxError):
                continue
        except OSError:
            continue

        has_javascript_markup = has_javascript_markup or next(root_elem.iter("{*}script"), None) is not None or any(
            re.fullmatch(r"on[a-z]+", key, re.I) for node in root_elem.iter() for key in node.attrib
        )
        has_kobo_marker_text = has_kobo_marker_text or any(
            meta.get("name", "").strip().lower() == "adept.expected.resource" for meta in root_elem.iter("{*}meta")
        )
        if "nav" in item.get("properties", "").split() or (spine is not None and item.get("id") not in reading_order):
            styles.add_page(href, root_elem)
            continue
        page_count += 1
        has_viewport_meta, resolution = viewport_info(root_elem)
        viewport_pages += int(has_viewport_meta)
        fixed_viewport_pages += int(resolution is not None)
        body = root_elem.find(f".//{{{NS_XHTML}}}body")
        p_count = len(body.findall(f".//{{{NS_XHTML}}}p")) if body is not None else 0
        text = "".join(body.itertext()).strip() if body is not None else ""
        text_len = len(text)
        prose_chars = 0
        if rtl and body is not None and resolution is None and item.get("id") not in fixed_items:
            prose = body.xpath('.//text()[not(ancestor::*[local-name()="script" or local-name()="style"])]')
            prose_chars = sum(len(part) for node in prose for part in node.split())
        styles.add_page(href, root_elem, prose_chars)
        if body is not None:
            languages.add(href, root_elem, body, text)
        img_count = len(root_elem.findall(f".//{{{NS_XHTML}}}img"))
        object_count = len(root_elem.findall(f".//{{{NS_XHTML}}}object"))
        has_svg_image = False
        for svg in root_elem.iter(f"{{{NS_SVG}}}svg"):
            if list(svg.iter(f"{{{NS_SVG}}}image")):
                has_svg_image = True
                break

        total_p_count += p_count
        total_text_len += text_len
        if has_svg_image:
            svg_pages += 1
            if p_count <= 2 and text_len <= 300:
                comic_like_svg_pages += 1
        if text_len < 80 and (img_count or object_count or has_svg_image):
            image_like_pages += 1

    js_manifest_refs = 0
    for item in manifest.findall(f"{{{NS_OPF}}}item"):
        href = (item.get("href") or "").lower()
        media_type = (item.get("media-type") or "").lower()
        if "javascript" in media_type or href.endswith(".js"):
            js_manifest_refs += 1

    vertical_styles = styles.finish(base_dir)
    return ContentAnalysis(
        page_count=page_count,
        viewport_pages=viewport_pages,
        fixed_viewport_pages=fixed_viewport_pages,
        svg_pages=svg_pages,
        comic_like_svg_pages=comic_like_svg_pages,
        image_like_pages=image_like_pages,
        total_text_len=total_text_len,
        total_p_count=total_p_count,
        has_javascript_markup=has_javascript_markup,
        has_vertical_writing=bool(vertical_styles.pages or vertical_styles.stylesheets),
        vertical_styles=vertical_styles,
        language=languages.decide(),
        has_kobo_marker_text=has_kobo_marker_text,
        js_manifest_refs=js_manifest_refs,
    )
